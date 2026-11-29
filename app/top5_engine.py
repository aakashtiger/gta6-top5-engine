"""Provider-neutral Top 5 episode lifecycle. No cloud AI or uploader dependency."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from urllib.parse import urlparse, parse_qs
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

import lanes
import style_reference
from workspace import ROOT
RUNS = ROOT/'outputs'/'top5'
HISTORY = ROOT/'data'/'top5-history.json'
CONFIG = ROOT/'top5'/'settings.json'
PLATFORMS = ('youtube','instagram','x','reddit','twitch')
ALLOWED_PROVENANCE = ('original_stream','creator_affiliated_highlight','original_gameplay')
COMPILATION = re.compile(r'\b(compilations?|montage|best\s+moments|funny\s+moments\s*#|fails?\s*#|reposts?|re-?uploads?|tiktok\s+compilation|streamer\s+reactions?)\b',re.I)
LEGACY_GTA = re.compile(r'\b(?:grand\s+theft\s+auto|gta)\s*(?:v|5)\b(?!\s*i)',re.I)

# A word budget that counts "$106,800" as one word misses seven spoken words.
# The voice says the number out loud, so the budget has to count the same way.
_ONES = ('zero one two three four five six seven eight nine ten eleven twelve '
         'thirteen fourteen fifteen sixteen seventeen eighteen nineteen').split()
_TENS = 'zero ten twenty thirty forty fifty sixty seventy eighty ninety'.split()


def _int_words(value):
    number = int(value)
    if number < 0:
        return 'minus ' + _int_words(-number)
    if number < 20:
        return _ONES[number]
    if number < 100:
        return _TENS[number // 10] + ('' if number % 10 == 0 else ' ' + _ONES[number % 10])
    if number < 1000:
        return (_ONES[number // 100] + ' hundred'
                + ('' if number % 100 == 0 else ' ' + _int_words(number % 100)))
    for scale, label in ((10 ** 9, 'billion'), (10 ** 6, 'million'), (10 ** 3, 'thousand')):
        if number >= scale:
            return (_int_words(number // scale) + ' ' + label
                    + ('' if number % scale == 0 else ' ' + _int_words(number % scale)))
    return str(number)


_MONEY = re.compile(r'\$\s?(\d[\d,]*)(?:\.(\d+))?')
_DIGITS = re.compile(r'\b(\d[\d,]*)(?:\.(\d+))?([km])?\b', re.I)


def spoken_count(text):
    """Count words the way the narrator speaks them, not the way they are typed.

    Currency and plain numbers are spelled out ("$106,800" is seven words), and
    hyphenated compounds are split, so a line's budget matches its real length.
    """
    text = str(text or '')

    def money(match):
        whole = _int_words(match.group(1).replace(',', ''))
        if match.group(2):
            whole += ' point ' + ' '.join(_ONES[int(digit)] for digit in match.group(2))
        return whole + ' dollars'

    def digits(match):
        whole = _int_words(match.group(1).replace(',', ''))
        if match.group(2):
            whole += ' point ' + ' '.join(_ONES[int(digit)] for digit in match.group(2))
        suffix = (match.group(3) or '').lower()
        if suffix == 'k':
            whole += ' thousand'
        elif suffix == 'm':
            whole += ' million'
        return whole

    text = _MONEY.sub(money, text)
    text = _DIGITS.sub(digits, text)
    text = text.replace('-', ' ')
    return len([word for word in re.split(r"[^a-z0-9']+", text.lower()) if word])

def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))

def write(path, value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix(path.suffix+'.tmp')
    temp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8');temp.replace(path)

def now(): return datetime.now(timezone.utc).isoformat()

def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()

def render_fingerprint():
    """Hash the code and style inputs that determine the exported frames.

    Without this a manifest-only freshness check resumes a stale export after a
    caption or layout change, and the review would inspect the old video.
    """
    app=Path(__file__).resolve().parent
    parts=('composition.py','editor.py','style_reference.py','voice_runtime.py',
           'audio_quality.py','source_audio_level.py','speech_evidence.py')
    h=hashlib.sha256()
    for relative in parts:
        h.update(digest(app/relative).encode())
    h.update(digest(app.parent/'house-style.json').encode())
    return h.hexdigest()

def runtime_environment():
    for key,relative in {'TEMP':'.render-temp','TMP':'.render-temp','PIP_CACHE_DIR':'.runtime-cache/pip','npm_config_cache':'.runtime-cache/npm','HF_HOME':'.runtime-cache/huggingface','TORCH_HOME':'.runtime-cache/torch','HYPERFRAMES_CACHE_DIR':'.hyperframes-cache'}.items():
        folder=ROOT/relative;folder.mkdir(parents=True,exist_ok=True);os.environ[key]=str(folder)
    os.environ.update(HYPERFRAMES_EXTRACT_CACHE_DIR='off',HYPERFRAMES_NO_UPDATE_CHECK='1',HYPERFRAMES_TELEMETRY_DISABLED='1',PYTHONIOENCODING='utf-8')

@contextmanager
def lock(name):
    folder=ROOT/'data'/'top5-locks';folder.mkdir(parents=True,exist_ok=True)
    with (folder/(name+'.lock')).open('a+b') as stream:
        stream.seek(0);stream.write(b'0');stream.flush();stream.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:raise ValueError('Another process is already doing '+name+'; resume after it finishes.') from None
        try:yield
        finally:
            stream.seek(0)
            if os.name=='nt':msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
            else:fcntl.flock(stream.fileno(),fcntl.LOCK_UN)

def canonical(url):
    p=urlparse(url);host=(p.hostname or '').lower().removeprefix('www.')
    if p.scheme!='https':raise ValueError('Source URLs must use HTTPS')
    if host in ('youtube.com','m.youtube.com','youtu.be'):
        ident=p.path.strip('/').split('/')[-1] if host=='youtu.be' or '/shorts/' in p.path else parse_qs(p.query).get('v',[''])[0]
        if ident:return 'youtube:'+ident
    if host in ('x.com','twitter.com'):
        match=re.search(r'/status/(\d+)',p.path)
        if match:return 'x:'+match[1]
    if host=='instagram.com':
        match=re.search(r'/(?:reel|p|tv)/([^/]+)',p.path)
        if match:return 'instagram:'+match[1]
    return host+p.path.rstrip('/')

def folder(episode):
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,100}',episode):raise ValueError('Invalid episode ID')
    p=RUNS/episode
    if not (p/'episode.json').exists():raise ValueError('Episode does not exist: '+episode)
    return p

def history(): return read(HISTORY) if HISTORY.exists() else {'version':1,'episodes':[]}

CONTINUOUS_TYPES = ('five_things', 'explainer')

def is_continuous(d):
    """One long commentary line per item instead of one short line per moment."""
    return d.get('content_type') in CONTINUOUS_TYPES

def creator_cap_exempt(d,contract=None):
    """True when one creator may fill the whole video by contract.

    A five-source Top 5 is a compilation, so the per-creator cap stops it
    becoming one channel's highlight reel. The explainer is the opposite: it
    must stay inside one session, so the cap would reject the format itself.
    """
    if (d or {}).get('content_type')=='explainer':return True
    return bool(((contract or {}).get('selection') or {}).get('single_source'))

def episode_game(d,contract=None):
    """The game this episode is about, or None for a non-gaming category.

    A kitchen or baby episode has no game identity; passing None makes the
    source policy skip the legacy-title and frame-verification rules instead of
    judging a blender against GTA.
    """
    category=(contract or {}).get('category') or (d or {}).get('category') or 'gaming'
    if category!='gaming':return None
    import games
    try:return games.canonical((d or {}).get('game') or games.default())
    except ValueError:return games.default()

def age_hours(published, at=None):
    """Hours since a real publication timestamp; None when undated."""
    if not published:return None
    try:
        stamp=datetime.fromisoformat(published.replace('Z','+00:00'))
        if stamp.tzinfo is None:return None
        return ((at or datetime.now(timezone.utc))-stamp.astimezone(timezone.utc)).total_seconds()/3600
    except (ValueError,TypeError,AttributeError):return None

def is_compilation(title):
    """A third-party aggregation/repost is not primary stream footage."""
    return bool(COMPILATION.search(title or ''))

def source_window(config):
    low=config.get('min_age_hours',3);high=config.get('max_age_hours',24)
    return float(low),float(high)

def window_anchor(source):
    """The moment freshness was judged: discovery, not build time.

    A lead that was inside 3–24 h when it was found is still honest evidence when
    the review finishes later. The review grace stops an old finding from being
    passed off as fresh forever.
    """
    for name in ('discovered_at','added_at'):
        value=source.get(name)
        if not value:continue
        try:stamp=datetime.fromisoformat(str(value).replace('Z','+00:00'))
        except (ValueError,TypeError):continue
        if stamp.tzinfo is not None:return stamp.astimezone(timezone.utc)
    return None

def check_source_policy(source,config,at=None,window=True,game=None):
    """Reject legacy titles, third-party compilations and unverified identity.

    `game` is the game this category claims the footage belongs to. It is None
    for non-gaming categories (a kitchen product has no game identity), which
    skips both the legacy-title and the frame-verification checks instead of
    failing them against GTA rules they never had.
    """
    policy=config.get('source_policy',{})
    low,high=source_window(config);anchor=window_anchor(source)
    age=age_hours(source.get('published_at'),anchor or at)
    if window and age is not None and not low<=age<=high:
        raise ValueError(f'Source was outside the {low:g}–{high:g} hour primary-capture window when it was found: {source["id"]}')
    grace=config.get('review_grace_hours')
    if window and anchor is not None and at is not None and grace is not None:
        waited=(at-anchor).total_seconds()/3600
        if waited>float(grace):
            raise ValueError(f'Found {waited:.1f} h ago, past the {float(grace):g} hour review grace; re-discover this source instead of treating it as fresh: {source["id"]}')
    title=((source.get('metadata') or {}).get('title') or '')
    description=((source.get('metadata') or {}).get('description') or '')
    if game:
        import games
        expected=games.canonical(game)
        legacy=games.legacy_pattern(expected)
        if policy.get('reject_legacy_gta',True) and legacy and (legacy.search(title) or legacy.search(description)) and not re.search(r'\b(?:gta\s*(?:vi|6)|grand theft auto\s*(?:vi|6))\b',title,re.I):
            raise ValueError(f'{games.label(expected)} footage cannot be replaced by an older or different title: '+source['id'])
    if policy.get('reject_third_party_compilations',True) and is_compilation(title):
        raise ValueError('Third-party compilation/repost is not primary stream footage: '+source['id'])
    provenance=source.get('provenance') or {}
    if provenance.get('type') not in ALLOWED_PROVENANCE:
        raise ValueError('Resolve primary capture provenance (original stream, creator-affiliated highlight or original gameplay): '+source['id'])
    if not provenance.get('evidence'):
        raise ValueError('Record the provenance evidence: '+source['id'])
    verification=source.get('game_verification') or {}
    if game and policy.get('require_game_check','gta6_only')!='off':
        import games
        if (verification.get('status')!='verified'
                or not games.accepts(game,verification.get('game'))
                or not verification.get('evidence')):
            raise ValueError(f'Verify actual {games.label(game)} footage from the frames, not the upload title: '+source['id'])
    if 'streamer' not in source:raise ValueError('Record whether the source is a streamer capture: '+source['id'])


def state(p,status,detail,**extra):
    prior=read(p/'state.json') if (p/'state.json').exists() else {}
    prior.update(status=status,detail=detail,updated_at=now(),**extra);write(p/'state.json',prior)
    handoff(p)

def entries():
    return sorted([p for p in RUNS.glob('*') if (p/'episode.json').is_file()],key=lambda p:p.name)

def used_rows(exclude=None):
    rows={x['id']:x for x in history()['episodes'] if x['id']!=exclude}
    for p in entries():
        d=read(p/'episode.json')
        if d['id']==exclude:continue
        selected={m['source'] for m in d.get('moments',[])}
        rows[d['id']]={'id':d['id'],'theme':d['theme'],'moments':d.get('moments',[]),'sources':[s for s in d.get('sources',[]) if s['id'] in selected]}
    return list(rows.values())

def next_theme(config,rows):
    recent=[r['theme'] for r in rows][-config['theme_cooldown_episodes']:]
    candidates=[t for t in config['themes'] if t['auto'] and t['id'] not in recent]
    if not candidates:candidates=[t for t in config['themes'] if t['auto']]
    last={r['theme']:i for i,r in enumerate(rows)}
    return min(candidates,key=lambda t:last.get(t['id'],-1))

def brief_text(p=None):
    c=read(CONFIG);rows=used_rows();theme=next_theme(c,rows)
    lane_report=lanes.audit(ROOT)
    open_episodes=[row for row in lane_report['open'] if row['kind']=='episode']
    if p is None and open_episodes:p=Path(open_episodes[-1]['path'])
    lines=['CONTENT CLIPPING STUDIO — CURRENT DISK STATE','Workspace: '+str(ROOT),'Accounts: '+c['youtube']['handle']+' / '+c['instagram']['handle'],
           'Source window: '+str(c.get('min_age_hours',3))+'–'+str(c.get('max_age_hours',24))+' hours for fresh gaming captures; evergreen and niche categories use their format window.',
           'Content types: '+', '.join(c.get('content_types',['top5'])),'Next recommended theme: '+theme['id']+' / '+theme['title'],'Recent themes: '+', '.join(r['theme'] for r in rows[-8:])]
    try:
        import formats as format_registry
        lines+=['Content categories and formats:']+['  '+line for line in format_registry.summary_lines()]
    except Exception:
        pass
    try:
        import publish_schedule
        mode='schedule only: nothing goes live on upload' if c.get('schedule_only') else 'manual publication mode'
        lines+=['Release: '+mode+'; one video every '+str(publish_schedule.gap_minutes())+' minutes; next free slot '+publish_schedule.iso(publish_schedule.next_slot()),
                'Framing: facecam-top / gameplay-bottom split wherever a streamer cam is visible; full frame only when there is none. Action centred on measured motion.']
    except Exception:
        pass
    for row in lane_report['open']:
        if row['kind']!='batch':continue
        batch=Path(row['path'])/'batch.json'
        if not batch.exists():continue
        bd=read(batch);batch_state=read(batch.parent/'state.json')
        target=int(bd.get('target_count',5))
        lines+=['Active separate-clip batch: '+str(batch),'Batch request: '+bd['request'],
                'Batch progress: '+str(batch_state.get('completed_clips',0))+'/'+str(target)+' videos ready; '+str(batch_state.get('published_posts',0))+' delivered (scheduled or published).']
    lines+=['Lanes: '+str(len(lane_report['open']))+' open, '+str(len(lane_report['parked']))+' parked']+lane_report['lines']
    try:
        import content_pool
        lines+=content_pool.brief_lines()
    except Exception:
        pass
    if p:
        s=read(p/'state.json');d=read(p/'episode.json')
        lines+=['Active episode: '+d['id'],'Episode theme: '+d['theme']+' / '+d['title'],'Manifest: '+str(p/'episode.json'),'State: '+s['status'],'Next action: '+s['detail'],
                'Selected clips: '+str(len(d.get('moments',[])))+'/5','Research record: '+str(p/'research.json')]
        if (p/'publication-receipt.json').exists():lines+=['Publication receipt: '+json.dumps(read(p/'publication-receipt.json'),ensure_ascii=False)]
    else:lines+=['No unfinished episode. Run top5.py new to prepare the next one; open lanes above must be finished or retired first.']
    return '\n'.join(lines)

def handoff(p):
    (p/'handoff.txt').write_text(brief_text(p)+'\n\n'+(ROOT/'top5'/'AI_START_HERE.txt').read_text(encoding='utf-8'),encoding='utf-8')

def category_theme(category, theme_id=None):
    """A theme row for a non-gaming category, taken from its topic registry.

    Gaming keeps its richer settings.json themes. Every other category owns a
    topic list in formats/categories.json; the listicle/top5 engine only needs
    the same four fields, so the topic becomes the theme. `random` rotates to
    the least recently used real topic instead of being a playable topic.
    """
    import formats as format_registry
    rows = format_registry.topic_rows(category)
    real = [row for row in rows if row['id'] != 'random']
    if not real:
        raise ValueError('Category ' + category + ' has no topics to create from')
    picked = None
    if theme_id:
        key = str(theme_id).strip().lower()
        picked = next((row for row in real if row['id'].lower() == key
                       or row['label'].lower() == key), None)
        if not picked:
            raise ValueError(f'{theme_id!r} is not a topic of {category}. Choose ' +
                             ', '.join(row['id'] for row in real))
    else:
        used = [row.get('theme') for row in used_rows()]
        last = {name: i for i, name in enumerate(used) if name}
        picked = min(real, key=lambda row: last.get(row['id'], -1))
    return {'id': picked['id'], 'title': picked['label'],
            'test': picked['test'], 'auto': True}


def new(theme_id=None,extra=False,format_id=None,park_reason=None,category=None,game=None):
    import formats as format_registry
    with lock('queue'):
        picked=None
        if format_id:
            picked=format_registry.get(format_id)
            category=picked['category']
        elif category:
            picked=format_registry.choose(category)
        if picked:
            if picked['status']!='active':
                raise ValueError(f'{picked["label"]} is a planned format: {picked.get("blocked_reason")}')
            if picked['engine']=='single':
                raise ValueError('Standalone moments are created through: top5.py clips new BATCH --single ...')
            if picked['engine'] not in ('top5','listicle'):
                raise ValueError(f'{picked["label"]} needs the {picked["adapter"]} source adapter before it can create episodes.')
            if picked['engine']=='listicle' and picked['content_type']=='explainer':
                theme_id='money-system'
        lane_report=lanes.audit(ROOT)
        stale=[row for row in lane_report['violations'] if row.startswith('Lane parked')]
        if stale:raise ValueError('; '.join(stale)+'. Resume it, retire it, or finish it before opening another lane.')
        if len(lane_report['open'])>1:
            raise ValueError('More than one lane is open: '+', '.join(row['id'] for row in lane_report['open'])+'. Park all but the one you are finishing: top5.py park <lane> --reason "...".')
        open_rows=lane_report['open']
        if open_rows and not extra:
            open_episodes=[row for row in open_rows if row['kind']=='episode']
            if not open_episodes:
                raise ValueError('An unfinished clip batch is open: '+open_rows[-1]['id']+'. Resume it, or start a new lane with --extra --park-reason "why this one waits".')
            p=Path(open_episodes[-1]['path'])
            current=read(p/'episode.json')
            if theme_id and current['theme']!=theme_id:raise ValueError('An unfinished episode already exists. Resume it, or use --extra --park-reason "why it waits" to start the requested different theme.')
            if picked:
                current_format=current.get('format') or ('gaming-listicle' if current.get('content_type')=='five_things' else 'gaming-top5')
                if current_format!=picked['id']:raise ValueError('An unfinished '+current_format+' episode already exists. Resume it, or use --extra --park-reason "why it waits" to start a '+picked['id']+' episode.')
            handoff(p);return p
        if open_rows:
            if not park_reason:
                raise ValueError('A lane is already open: '+', '.join(row['id'] for row in open_rows)+'. Finish it, or pass --extra --park-reason "why this lane waits" to park it visibly first.')
            for row in open_rows:lanes.park(row['path'],park_reason)
        c=read(CONFIG);themes={t['id']:t for t in c['themes']}
        resolved_category=picked['category'] if picked else 'gaming'
        if resolved_category=='gaming':
            if game:
                import games
                game=games.canonical(game)
            theme=themes.get(theme_id) if theme_id else next_theme(c,used_rows())
            if not theme:raise ValueError('Unknown theme: '+str(theme_id))
        else:
            theme=category_theme(resolved_category,theme_id)
            game=None
        content_type=picked['content_type'] if picked else theme.get('content_type','top5')
        if picked and picked['engine']=='listicle' and content_type not in CONTINUOUS_TYPES:
            raise ValueError('The listicle engine requires a five-things or explainer content type')
        if picked and picked['engine']=='top5' and theme.get('content_type') in CONTINUOUS_TYPES:
            raise ValueError('A five-things or explainer theme belongs to the listicle engine, not a ranked Top 5')
        ident=datetime.now(ZoneInfo(c['timezone'])).strftime('%Y%m%d-%H%M%S-%f')+'-'+theme['id'];p=RUNS/ident;p.mkdir(parents=True)
        fmt_id=picked['id'] if picked else ('gaming-listicle' if content_type=='five_things' else 'gaming-top5')
        manifest={'version':1,'id':ident,'theme':theme['id'],'content_type':content_type,'format':fmt_id,
              'category':resolved_category,'title':theme['title'],'theme_test':theme['test'],
              'created_at':now(),'sources':[],'moments':[]}
        if resolved_category=='gaming':
            import games
            manifest['game']=game or games.default()
        write(p/'episode.json',manifest)
        write(p/'research.json',{'platforms':{x:{'status':'pending','checked_at':None,'urls':[],'detail':''} for x in PLATFORMS},'rejected':[]})
        write(p/'publication-receipt.json',{'episode':ident,'youtube':{'status':'not_published'},'instagram':{'status':'not_published'}})
        state(p,'needs_sources','Research the selected theme across all four platforms; acquire and inspect five distinct events.')
        return p

def research_plan(p):
    d=read(p/'episode.json');c=read(CONFIG);low,high=source_window(c);terms={
        'crazy':['GTA 6 stream unexpected moment','GTA 6 gameplay crazy NPC reaction'],
        'npc-roasts':['GTA 6 NPC roast dialogue stream','GTA 6 NPC insult streamer reaction'],
        'physics':['GTA 6 physics fail stream','GTA 6 vehicle physics gameplay moment'],
        'realism':['GTA 6 realistic interaction stream','GTA 6 NPC reaction gameplay detail'],
        'escapes':['GTA 6 police escape stream','GTA 6 narrow escape gameplay'],
        'instant-karma':['GTA 6 instant karma stream','GTA 6 funny consequence gameplay'],
        'world-reactions':['GTA 6 NPC reaction stream','GTA 6 world response gameplay'],
        'vehicle-chaos':['GTA 6 vehicle moment stream','GTA 6 driving chaos gameplay'],
        'hidden-details':['GTA 6 hidden detail stream','GTA 6 discovery gameplay'],
        'animals':['GTA 6 animal encounter stream','GTA 6 alligator gameplay'],
        'flirting':['GTA 6 flirting fail stream','GTA 6 NPC dialogue gameplay'],
        'fan-memes':['GTA6 fan made parody meme','GTA 6 bowling meme']}
    import formats as format_registry
    contract=format_registry.contract_for_episode(d)
    category=(contract or {}).get('category','gaming')
    theme=next((t for t in c['themes'] if t['id']==d['theme']),None)
    if theme is None:
        theme={'id':d['theme'],'title':d['title'],'test':d.get('theme_test',''),
               'queries':[d['title']+' demonstration',d['title']+' tutorial']}
    queries=theme.get('queries') or terms.get(d['theme']) or [d['title'].title()+' demonstration',d['title'].title()+' tutorial']
    if contract:
        low,high=contract['discovery']['window_hours']
    if category!='gaming':
        # A kitchen/baby/fitness category does not inherit GTA's stream queries
        # or its Reddit/Twitch boards. The plan is generic and honest: search
        # the category's own title on each platform the contract names, and
        # collect the evidence the archetype requires.
        title=str(d.get('title') or d.get('theme') or '').strip()
        slug=re.sub(r'[^a-z0-9]+','',title.lower()) or 'clips'
        q=quote_plus(title or 'demonstration')
        platforms=list((contract or {}).get('discovery',{}).get('platforms') or ['youtube'])
        result={
            'episode':d['id'],'theme':d['theme'],'editorial_test':d.get('theme_test',''),
            'queries':queries,'window_hours':[low,high],
            'format':(contract or {}).get('id'),'category':category,
            'adapter':(contract or {}).get('adapter'),
            'discovery':(contract or {}).get('discovery'),
            'script':(contract or {}).get('script'),
            'payoff':(contract or {}).get('payoff'),
            'applicability':(contract or {}).get('applicability'),
            'source_policy':{
                'primary_capture_only':True,
                'allowed_provenance':list(ALLOWED_PROVENANCE),
                'reject':list(((contract or {}).get('discovery') or {}).get('reject') or []),
                'require':list(((contract or {}).get('discovery') or {}).get('required_evidence') or [])
                          +['a real publication timestamp or a recorded "evergreen" basis','the same cut showing the setup, the work and the result']},
            'youtube':{'urls':['https://www.youtube.com/results?search_query='+quote_plus(t) for t in queries],
                       'instructions':'Search the category title. Prefer the creator who actually performs the demonstration, not a compilation channel. Keep the original upload, not a repost.'},
            'instagram':{'urls':['https://www.instagram.com/explore/tags/'+slug+'/'],
                         'instructions':'Inspect recent Reels from the creator who performs the demonstration. Reject slideshows and product-only stills. Record the real blocker if browsing needs a session.'},
            'tiktok':{'urls':['https://www.tiktok.com/search?q='+q],
                      'instructions':'Find the original creator upload; keep the native timestamp and counters as evidence. Reject repost accounts.'},
            'x':{'urls':['https://x.com/search?q='+q+'&src=typed_query&f=live'],
                 'instructions':'Inspect the real video and its native timestamp. Reject compilation accounts and silent uploads.'},
            'reddit':{'urls':['https://www.reddit.com/search/?q='+q+'&sort=new'],
                      'instructions':'A story in comments is not footage evidence. Prefer the creator\'s own upload.'},
            'known_rejections':list(((contract or {}).get('discovery') or {}).get('reject') or []),
            'content_outputs':['five_things: five different demonstrations, each shown solving one real situation',
                               'single_best: one complete demonstration from start state to finished result'],
            'note':'Search plan only. URLs are not evidence of visited pages or working connections.','platforms':platforms}
        result['note']+=' This plan follows the '+(contract or {}).get('id','category')+' contract: '+(contract or {}).get('discovery',{}).get('mode','discovery')+'.'
        write(p/'research-plan.json',result);return result
    q=quote_plus(queries[0]);result={
        'episode':d['id'],'theme':d['theme'],'editorial_test':d['theme_test'],'queries':queries,
        'window_hours':[low,high],
        'source_policy':{'primary_capture_only':True,
            'allowed_provenance':list(ALLOWED_PROVENANCE),
            'reject':['third-party compilations','reposts/re-uploads','GTA V/5 footage','leaks/concepts/generated footage','silent sources'],
            'require':['publication timestamp inside the window','view/like/score counters recorded as evidence (never a gate)','actual GTA 6 frame verification','inspected streamer face region for split framing']},
        'youtube':{'urls':['https://www.youtube.com/results?search_query='+quote_plus(t)+'&sp=CAISBAgDEAE%3D' for t in queries],'instructions':'Enumerate in-window results on the results page itself (the sp=CAISBAgDEAE filter means sort by upload date, this week; yt-dlp search drops it). Walk each hit channel\'s uploads tab too. Record views as evidence and order by event strength, not by view count. Keep only 3–24 hour old primary stream/gameplay uploads. Reject compilation, fails, best-moments and reaction-roundup channels that reuse someone else\'s clips.'},
        'instagram':{'urls':['https://www.instagram.com/explore/tags/gta6/','https://www.instagram.com/explore/tags/gta6gameplay/','https://www.instagram.com/gtasixhub/','https://www.instagram.com/gtacommunity/','https://www.instagram.com/gta6.only/'],'instructions':'Inspect recent actual Reels from the streamer or an affiliated account. Reject static news screenshots, compilations and repost pages. Public browsing may require a signed-in session; record the real blocker.'},
        'reddit':{'urls':['https://www.reddit.com/r/'+s+'/new/' for s in ['GTA6','GTAVI','GTA6slightlymoderated','GTA6unmoderated']],'instructions':'Check original video, native posted time, score/comments; a story in comments is not footage evidence. Prefer the original streamer upload over a clip-farm repost.'},
        'x':{'urls':['https://x.com/search?q='+q+quote_plus(' filter:videos')+'&src=typed_query&f=live'],'instructions':'Start without min_faves: a fresh high-view post can have few likes. Inspect the real video, the native timestamp and the original source. Reject compilation accounts and silent uploads.'},
        'twitch':{'urls':['https://www.twitch.tv/directory/category/grand-theft-auto-vi','https://www.twitch.tv/directory/category/grand-theft-auto-vi?filter=clips&range=24hr'],'instructions':'Use a signed-in browser to read the live directory and the Clips directory within 24 hours by recency. A live stream has no meaningful view velocity, so its viewer count is recorded but never gates it. Record the actual clip URL, channel, created time, view count and the source stream. Twitch clip search has no anonymous collector; a blocked result must say so.'},
        'official':{'urls':['https://www.rockstargames.com/VI','https://www.rockstargames.com/newswire','https://www.youtube.com/@RockstarGames'],'instructions':'Verify characters/world facts here. Do not infer release dates or live features from the system clock.'},
        'known_rejections':['Third-party "GTA 6 FAILS/BEST MOMENTS #" compilations','Reposts of an already used stream or event','GTA V/5 footage labelled as GTA 6','Movie memes or concept/leak footage','Music/blurred menus with no intelligible punchline','Silent uploads','Undated search results'],
        'content_outputs':['top5: five distinct ranked primary-capture moments with a 3 second native-audio cold open',
                           'single_best: one continuous 30–60 second clip with a 12-word summary inside a 3 second cold open',
                           'five_things: the reference creator format, exactly five numbered things and a 2-3 second cold open from rank 1 with the spoken promise'],
        'note':'Search plan only. URLs are not evidence of visited pages or working connections.'}
    if contract:
        result['format']=contract['id'];result['category']=contract['category']
        result['discovery']=contract['discovery'];result['script']=contract['script']
        result['payoff']=contract['payoff'];result['applicability']=contract['applicability']
        result['note']+=' This plan follows the '+contract['id']+' contract: '+contract['discovery']['mode']+' discovery, '+(contract['script']['kind'] if contract['script'].get('narration') else 'no narration')+'.'
    write(p/'research-plan.json',result);return result

def research(p,plan_only=False):
    plan=research_plan(p)
    if plan_only:
        try:
            if read(p/'state.json').get('status')=='needs_sources':
                state(p,'needs_sources','Complete native research on every platform (YouTube, Instagram, X, Reddit, Twitch), then acquire and inspect five distinct primary-capture GTA 6 events from the 3–24 hour window.')
        except (FileNotFoundError,KeyError):pass
        return plan
    from collectors import collect
    config=read(ROOT/'top5'/'research-settings.json');specs=[]
    for i,query in enumerate(plan['queries']):specs.append({'id':'top5-query-'+str(i),'kind':'youtube_search','name':query,'query':query,'enabled':True})
    for name in ('gtasixhub','gtacommunity','gta6.only'):specs.append({'id':'ig-'+name,'kind':'instagram','name':'Instagram '+name,'username':name,'enabled':True})
    for name in ('GTA6','GTAVI','GTA6slightlymoderated','GTA6unmoderated'):specs.append({'id':'reddit-'+name,'kind':'reddit','name':'r/'+name,'subreddit':name,'enabled':True})
    specs.append({'id':'official-rockstar','kind':'youtube','name':'Rockstar Games','channel_id':'UC6VcWc1rAoWdBCM0JxrRQ3A','official':True,'enabled':True})
    rows,statuses=collect(specs,lambda line:print(line,flush=True));by_spec={s['id']:s for s in specs}
    prior=read(p/'research.json');prior.setdefault('automatic_runs',[]).append({'at':now(),'statuses':statuses})
    for platform in ('youtube','instagram','reddit'):
        group=[s for s in statuses if ('youtube' if by_spec[s['source_id']]['kind'].startswith('youtube') else by_spec[s['source_id']]['kind'])==platform]
        good=any(s['state']=='ok' for s in group)
        prior['platforms'][platform]={'status':'checked' if good else 'blocked','checked_at':now(),'urls':plan[platform]['urls'],'detail':'Automatic public collector results; native recent/theme research is still required before selection. '+json.dumps(group,ensure_ascii=False),'coverage':'Configured queries/profiles only; not the entire platform.'}
    # X and Twitch have no installed anonymous search connector. Do not mark a generated URL as checked.
    prior['platforms']['x']={'status':'pending','checked_at':None,'urls':plan['x']['urls'],'detail':'Use the active AI agent browser/search connector. No automatic X search API is connected.'}
    prior['platforms']['twitch']={'status':'blocked','checked_at':now(),'urls':plan['twitch']['urls'],'detail':'No anonymous public Twitch clip/search collector is installed. Use a legitimate signed-in browser session for the 24-hour Clips directory; record the real blocker if unavailable.'}
    all_leads=prefilter_leads(rows,config)
    from editorial.outliers import rank as outlier_rank
    outlier=outlier_rank(all_leads,min_sample=4)
    by_url={}
    for row in outlier['ranked']:
        by_url[canonical(row['url'])]=row['outlier']
    for row in outlier['unclassified']:
        by_url[canonical(row['url'])]=row['outlier']
    for row in all_leads:
        row['outlier']=by_url.get(canonical(row['url']))
    candidates=[r for r in all_leads if r['eligible_for_inspection']]
    held=[r for r in all_leads if not r['eligible_for_inspection']]
    outlier_summary={
        'min_sample':outlier['min_sample'],'note':outlier['note'],
        'over_index':outlier['over_index'],'skipped_channels':outlier['skipped_channels'],
        'ranked':[{'url':row['url'],'creator':row.get('creator'),**row['outlier']} for row in outlier['ranked']],
        'unclassified':[{'url':row['url'],'creator':row.get('creator'),'reason':row['outlier']['reason']} for row in outlier['unclassified']],
    }
    write(p/'candidates.json',{'generated_at':now(),'candidates':candidates,'held_leads':held,
          'outlier_rank':outlier_summary,
          'note':'Candidates pass freshness/counter/content-type prefilters only, not visual/editorial verification. Undated/stale/low-traction results are held. Outlier multiple is advisory: it needs four posts from the same creator before it can rank an idea above a raw view count. Fetch metadata to resolve missing dates, then inspect actual footage.'})
    write(p/'research.json',prior);state(p,'needs_sources','Read candidates.json, complete native research on every platform (including X and Twitch), then acquire and inspect five distinct primary-capture GTA 6 events from the 3–24 hour window.')
    return {'lead_count':len(all_leads),'prefiltered_candidates':len(candidates),'held_leads':len(held),'candidates':str(p/'candidates.json'),'coverage':prior['platforms'],'native_research_plan':str(p/'research-plan.json')}

def prefilter_leads(rows,config):
    from traction import evaluate as traction,content_hold
    path=ROOT/'data'/'top5-metrics.json';observed=datetime.now(timezone.utc);unique={}
    with lock('metrics'):
        ledger=read(path) if path.exists() else {}
        for row in rows:
            if row.get('platform')=='youtube' and re.fullmatch(r'[\w-]{11}',row.get('url','')):row['url']='https://www.youtube.com/watch?v='+row['url']
            try:key=canonical(row['url'])
            except ValueError:continue
            prior=ledger.get(key,[]);counts=row.get('metrics') or {}
            row['traction']=traction(row,prior,config.get('traction'));row['metric_history']=prior[-200:];row['lead_only']=True
            published=row.get('published_at');age=None
            if published:
                try:age=(observed-datetime.fromisoformat(published.replace('Z','+00:00'))).total_seconds()/3600
                except (ValueError,TypeError):pass
            low,high=source_window(read(CONFIG))
            row['fresh']=age is not None and low<=age<=high
            row['content_hold']=content_hold(row)
            row['eligible_for_inspection']=row['fresh'] and row['traction']['eligible'] and not row['content_hold'] and row.get('is_video') is not False
            if row['fresh'] and counts.get('observed_at') and any(counts.get(k) is not None for k in ('views','likes','score','comments')):
                ledger[key]=([s for s in prior if s.get('observed_at')!=counts['observed_at']]+[counts])[-200:]
            existing=unique.get(key)
            if not existing or (bool(row.get('published_at')),row['traction']['rank'])>(bool(existing.get('published_at')),existing['traction']['rank']):unique[key]=row
        write(path,ledger)
    return sorted(unique.values(),key=lambda r:(r['eligible_for_inspection'],((r.get('metrics') or {}).get('views') or 0),r['traction']['rank']),reverse=True)

def probe(path):
    result=subprocess.run([str(ROOT/'runtime-bin'/'ffprobe.exe'),'-v','error','-show_streams','-show_format','-of','json',str(path)],capture_output=True,text=True,check=True,timeout=30)
    d=json.loads(result.stdout);v=next(s for s in d['streams'] if s['codec_type']=='video')
    return {'width':v['width'],'height':v['height'],'duration':float(d['format']['duration']),'has_audio':any(s['codec_type']=='audio' for s in d['streams'])}

def discovered_url(url):
    """When the findings ledger first saw this URL, or None if it never did."""
    import discovery
    try:return discovery.discovered_at(url)
    except Exception:return None

def fetch(p,url,platform,local=None,creator=None,refresh=False,start=None,end=None):
    from media_tools import bounded,guard_window
    if platform not in PLATFORMS:raise ValueError('Unknown platform')
    key=hashlib.sha256(canonical(url).encode()).hexdigest()[:16];dest=p/'sources'/key;dest.mkdir(parents=True,exist_ok=True)
    receipt=dest/'source.json'
    item=read(receipt) if receipt.exists() else None
    if item and (not Path(item['file']).is_file() or digest(item['file'])!=item.get('sha256')):item=None
    if item is None:
        info={};error=None
        try:info=bounded('metadata',url)
        except RuntimeError as exc:
            if not local:raise
            error=str(exc)
        if local:
            source=Path(local).resolve();target=dest/('source'+source.suffix.lower())
            if not source.is_file():raise ValueError('Local source does not exist')
            if source!=target:shutil.copy2(source,target)
            media={'file':str(target),**probe(target)}
        else:
            # Same rule as the pool: a long source is fetched as a bounded window,
            # never whole, so a six-hour stream cannot become a six-gigabyte file.
            guard_window(info.get('duration'),start,end)
            media=bounded('download',url,dest,start,end)
        if not media['has_audio']:raise ValueError('Source has no original audio; choose another source.')
        if min(media['width'],media['height'])<360:raise ValueError('Source resolution too low')
        timestamp=info.get('timestamp') or info.get('release_timestamp')
        item={'id':key,'url':url,'platform':platform,'creator':creator or info.get('uploader') or 'UNKNOWN — resolve original creator',**media,
              'sha256':digest(media['file']),'published_at':datetime.fromtimestamp(timestamp,timezone.utc).isoformat() if timestamp else None,
              'section':({'start':float(start),'end':float(end)} if start is not None and end is not None else None),
              'discovered_at':discovered_url(url) or now(),
              'metadata':info,'metrics':{'views':info.get('view_count'),'likes':info.get('like_count'),'comments':info.get('comment_count'),'observed_at':now(),'source':'yt-dlp' if info else 'unknown'},
              'reuse_basis':{'type':'unknown','reference':''},'content_type':'unverified'}
        if error:item['metadata_error']=error
        write(receipt,item)
    elif refresh:
        info=bounded('metadata',url);timestamp=info.get('timestamp') or info.get('release_timestamp')
        item['metadata']=info
        if timestamp:item['published_at']=datetime.fromtimestamp(timestamp,timezone.utc).isoformat()
        item['metrics']={'views':info.get('view_count'),'likes':info.get('like_count'),'comments':info.get('comment_count'),'observed_at':now(),'source':'yt-dlp refreshed metadata'}
    metric_path=ROOT/'data'/'top5-metrics.json'
    with lock('metrics'):
        ledger=read(metric_path) if metric_path.exists() else {};key_url=canonical(url);prior=ledger.get(key_url,[])
        item['metric_history']=prior[-200:];counts=item.get('metrics') or {}
        if counts.get('observed_at') and any(counts.get(k) is not None for k in ('views','likes','score','comments')):
            ledger[key_url]=([r for r in prior if r.get('observed_at')!=counts['observed_at']]+[counts])[-200:];write(metric_path,ledger)
    write(receipt,item)
    d=read(p/'episode.json');d['sources']=[s for s in d['sources'] if s['id']!=key]+[item];write(p/'episode.json',d);handoff(p)
    return item

def inspect(p,source_id,start,end):
    from speech_evidence import transcribe
    from PIL import Image,ImageDraw
    d=read(p/'episode.json');source=next(s for s in d['sources'] if s['id']==source_id)
    if not 0<=start<end<=source['duration']+.1 or end-start>180:raise ValueError('Inspect a real source window of at most 180 seconds')
    dest=p/'source-evidence'/f'{source_id}-{start:g}-{end:g}';dest.mkdir(parents=True,exist_ok=True)
    excerpt=dest/'excerpt.mp4'
    invoke([ROOT/'runtime-bin/ffmpeg.exe','-y','-v','error','-ss',start,'-t',end-start,'-i',source['file'],'-c:v','libx264','-preset','fast','-crf','20','-c:a','aac',excerpt])
    sheet=Image.new('RGB',(960,870),'#111');draw=ImageDraw.Draw(sheet)
    for i in range(6):
        t=(end-start)*(i+.2)/6;frame=dest/f'frame-{i+1}.jpg'
        invoke([ROOT/'runtime-bin/ffmpeg.exe','-y','-v','error','-ss',t,'-i',excerpt,'-frames:v','1','-vf','scale=480:270:force_original_aspect_ratio=decrease,pad=480:270:(ow-iw)/2:(oh-ih)/2',frame])
        x=i%2*480;y=i//2*290;sheet.paste(Image.open(frame),(x,y));draw.text((x+6,y+272),f'Source {start+t:.2f}s',fill='white')
    sheet.save(dest/'frames.jpg');write(dest/'speech.json',transcribe(excerpt,180))
    write(dest/'inspection.json',{'source':source_id,'start':start,'end':end,'source_sha256':digest(source['file']),'generated_at':now(),'note':'Machine evidence only; an agent must inspect the frames and verify interpretation.'})
    return dest

def framing_policy(moment,source,content_type=None):
    """Full-frame gameplay for the listicle; split only where the format allows.

    The measured reference listicle never shows a webcam. A streamer capture can
    still supply the gameplay, but its facecam rectangle must be cropped out of
    the source before the 9:16 crop. A crop that still contains the cam is
    refused, and the renderer is forced to full-frame for this format.
    """
    observed=source.get('face_camera')
    if observed is None:raise ValueError('Record face_camera true/false from the frames before selecting: '+str(source.get('id')))
    if content_type=='five_things':
        if moment.get('face_crop') or moment.get('layout')=='split':
            raise ValueError('The five-things listicle never shows a streamer facecam; use full-frame gameplay: '+str(moment.get('name')))
        if observed:
            region=moment.get('crop')
            if not region:
                raise ValueError('This source has a streamer facecam; crop it out before selecting the item: '+str(moment.get('name')))
            if len(region)!=4 or any(not isinstance(v,int) for v in region):
                raise ValueError('crop must contain four integer pixel values: '+str(moment.get('name')))
            x,y,w,h=region
            if x<0 or y<0 or w<=0 or h<=0 or x+w>source['width'] or y+h>source['height']:
                raise ValueError('crop is outside the source frame: '+str(moment.get('name')))
            face=source.get('face_crop')
            if not face:
                raise ValueError('Record the inspected facecam rectangle before cropping it out: '+str(source.get('id')))
            fx,fy,fw,fh=face
            if not (x+w<=fx or fx+fw<=x or y+h<=fy or fy+fh<=y):
                raise ValueError('The listicle crop still contains the streamer facecam; move the crop off the cam: '+str(moment.get('name')))
        return 'full'
    crop=moment.get('face_crop') or source.get('face_crop')
    layout=moment.get('layout') or ('split' if crop else 'full')
    if observed:
        if source.get('streamer') is False:raise ValueError('face_camera is true but streamer is false: '+str(source.get('id')))
        if not crop:raise ValueError('Streamer footage needs an inspected facecam crop for the top half: '+str(moment.get('name')))
        if len(crop)!=4 or any(not isinstance(v,int) for v in crop):raise ValueError('face_crop must contain four integer pixel values: '+str(moment.get('name')))
        x,y,w,h=crop
        if x<0 or y<0 or w<120 or h<80 or x+w>source['width'] or y+h>source['height']:raise ValueError('face_crop is invalid or outside the source frame: '+str(moment.get('name')))
        if layout!='split':raise ValueError('Streamer footage must use the facecam-top / gameplay-bottom split: '+str(moment.get('name')))
    else:
        if crop:raise ValueError('No streamer facecam in this source; keep full-frame gameplay: '+str(moment.get('name')))
        if layout!='full':raise ValueError('No streamer facecam: use full-frame gameplay: '+str(moment.get('name')))
    return layout


def narration_word_limit(d, config=None):
    """One short line per moment, except the listicle which talks through each item.

    The reference creator narrates continuously; capping its items at the Top 5
    fifteen-word line is what made our earlier listicles feel like captions read
    aloud instead of commentary.
    """
    config = config or read(CONFIG)
    if is_continuous(d):
        return int(config.get('listicle_narration_max_words', 110))
    return 15


def listicle_script_words(d):
    """Spoken words across the five numbered items, excluding the hook line."""
    return sum(len(str(m.get('narration') or '').split()) for m in d.get('moments', []))


def check_narration(m, d, config, length):
    """Line budget for one moment, by format.

    Top 5 has one spoken line in the cold open and none over the ranked items:
    the item's own sound carries it. The five-things listicle and the explainer
    talk through the whole item, so the line is limited only by the clip's own
    length at our measured voice rate.
    """
    if d.get('content_type') not in CONTINUOUS_TYPES:
        if str(m.get('narration') or '').strip():
            raise ValueError('Top 5 items carry native audio only; put the single spoken line in the three-second cold open')
        return 0
    limit = narration_word_limit(d, config)
    words = str(m.get('narration') or '').split()
    if not words or len(words) > limit:
        raise ValueError(f'Use a narrator line of at most {limit} words for this format')
    if d.get('content_type') == 'explainer':
        # Budget in spoken words: the voice reads "$106,800" as seven words, so a
        # typed word count would let a beat overflow the footage. The spoken
        # promise rides the first beat, so its words count against that room.
        opening = str((d.get('explainer') or {}).get('opening_line') or '')
        text = ((opening + ' ' + m.get('narration', '')).strip()
                if m.get('rank') == 1 else m.get('narration', ''))
        spoken = spoken_count(text)
        rate = float(config.get('listicle_narration_words_per_second', 3.5))
        room = int(rate * length)
        if spoken > room:
            raise ValueError(f'This explainer beat runs {length:.1f}s; keep it to {room} spoken words so the voice fits inside the footage')
        # Wall-to-wall: the voice must explain the whole beat, not leave a gap
        # that turns the chain back into silent, unexplained cuts. The low rate
        # is the slowest measured read, so a line at this floor still fills the
        # beat even when the voice draws it out.
        rate_low = float(config.get('explainer_narration_low_words_per_second', 2.8))
        max_silence = float(config.get('explainer_max_silence_seconds', 1.2))
        floor = int((length - max_silence) * rate_low)
        if spoken < floor:
            raise ValueError(f'This explainer beat runs {length:.1f}s; write at least {floor} spoken words so the narration covers it end to end')
        return spoken
    room = int(float(config.get('listicle_narration_words_per_second', 3.5)) * length)
    if len(words) > room:
        raise ValueError(f'This continuous item runs {length:.1f}s; keep its line to {room} words so the voice fits inside the clip')
    return len(words)


def ranked_cut_rules(contract):
    return (contract.get('selection') or {}).get('cut') or {}


def check_ranked_cut(m, length, report, contract):
    """A Top 5 item is one self-contained take, not a tight montage.

    Native audio makes every cut edge audible. One continuous cut with a beat
    before the onset and a full settle after the consequence is what stops the
    countdown feeling abrupt.
    """
    rules = ranked_cut_rules(contract)
    cuts = m.get('cuts') or [[m['start'], m['end']]]
    if rules.get('single', True) and len(cuts) != 1:
        raise ValueError('Top 5 items must each be one continuous cut; join separate beats only by picking a longer take: ' + str(m.get('name')))
    low = float(rules.get('min_seconds', 6.0))
    high = float(rules.get('max_seconds', 18.0))
    note = None
    if not low <= length <= high:
        note = (f'{m.get("name")} runs {length:.1f}s; the item guide is {low:.0f}–{high:.0f}s, '
                'kept as-is because the whole beat is the content')
    onset = float((report or {}).get('onset', 0.0))
    consequence = float((report or {}).get('consequence', 0.0))
    lead = float(rules.get('min_lead_seconds', 0.5))
    tail = float(rules.get('min_tail_seconds', 1.0))
    if onset < lead:
        raise ValueError(f'Leave at least {lead:.1f}s before the onset so the cut does not start mid-action: ' + str(m.get('name')))
    if length - consequence < tail:
        raise ValueError(f'Leave at least {tail:.1f}s after the consequence so the cut does not stop on the hit: ' + str(m.get('name')))
    return note


def listicle_cut_rules(contract):
    return (contract.get('selection') or {}).get('cut') or {}


def check_listicle_cut(m, length, report, contract):
    """A listicle item is a complete take: lead-in, action, consequence, settle.

    The rejected listicle opened mid-action and stopped on the hit. The
    happening report already measures onset/action/consequence; this gate turns
    those measurements into the editorial lead and tail the format promises.

    When the contract asks for a teachable item, the cut must also contain the
    situation the lesson is about: `context.starts_at` near zero, at least
    `min_context_seconds` of setup before the action, and an `ends_at` that
    holds the result. A lesson about hooking an ATM cannot start after the ATM
    is already hooked.
    """
    rules = listicle_cut_rules(contract)
    cuts = m.get('cuts') or [[m['start'], m['end']]]
    if rules.get('single', True) and len(cuts) != 1:
        raise ValueError('Listicle items must be one continuous cut; pick a longer take instead: ' + str(m.get('name')))
    onset = float((report or {}).get('onset', 0.0))
    consequence = float((report or {}).get('consequence', 0.0))
    lead = float(rules.get('min_lead_seconds', 0.6))
    tail = float(rules.get('min_tail_seconds', 0.8))
    if onset < lead:
        raise ValueError(f'This item starts {onset:.2f}s before the action; leave at least {lead:.1f}s of lead-in so the cut does not begin mid-action: ' + str(m.get('name')))
    if length - consequence < tail:
        raise ValueError(f'This item ends {length - consequence:.2f}s after the consequence; leave at least {tail:.1f}s so the result lands instead of cutting on the hit: ' + str(m.get('name')))
    lesson_rules = (contract.get('selection') or {}).get('lesson') or {}
    if lesson_rules.get('required'):
        context = m.get('context') if isinstance(m.get('context'), dict) else {}
        if not context:
            raise ValueError('This format teaches a lesson, so the item needs a context '
                             'block (starts_at, problem, onset, consequence, ends_at, '
                             'observation): ' + str(m.get('name')))
        try:
            starts = float(context.get('starts_at', 1.0))
            ends = float(context.get('ends_at', length))
        except (TypeError, ValueError):
            raise ValueError('context.starts_at and context.ends_at must be seconds: ' + str(m.get('name')))
        opens_by = float(rules.get('opens_by_seconds', 0.6))
        min_context = float(rules.get('min_context_seconds', 2.0))
        if starts > opens_by:
            raise ValueError(f'This item opens {starts:.2f}s into the moment; start on the '
                             f'situation so the lesson has context (within {opens_by:.1f}s): ' + str(m.get('name')))
        if onset - starts < min_context:
            raise ValueError(f'This item keeps {onset - starts:.2f}s of setup before the action; '
                             f'a teachable take needs at least {min_context:.1f}s so the method is '
                             'visible: ' + str(m.get('name')))
        if ends > length + 0.05:
            raise ValueError('context.ends_at is past the end of this item: ' + str(m.get('name')))
    return {'rank': m.get('rank'), 'onset': round(onset, 3),
            'consequence': round(consequence, 3), 'lead': round(onset, 3),
            'tail': round(length - consequence, 3), 'passed': True}


def _sync_words(text):
    return re.findall(r"[a-z0-9']+", str(text or '').lower())


def _sync_phrase_in(phrase, narration):
    expected = _sync_words(phrase)
    if len(expected) < 3:
        return False
    heard = set(_sync_words(narration))
    return sum(1 for word in expected if word in heard) / len(expected) >= 0.75


def check_narration_action_sync(m, length, report, contract):
    """The words must describe the frame that is on screen at that second.

    A listicle can say the right thing somewhere in the item while the footage
    shows something else. This gate requires two declared sync points: the
    action phrase spoken while the action happens, and the result phrase spoken
    after the consequence lands. The review stage then listens to the final
    export and confirms the same mapping.
    """
    rules = (contract.get('selection') or {}).get('sync') or {}
    if not rules.get('required', True):
        return {'rank': m.get('rank'), 'required': False}
    sync = m.get('sync')
    if not isinstance(sync, dict):
        raise ValueError('Declare item.sync {action:{phrase,at}, result:{phrase,at}} so the narration is timed to the action: ' + str(m.get('name')))
    narration = str(m.get('narration') or '')
    action = sync.get('action') or {}
    result = sync.get('result') or {}
    for role, entry in (('action', action), ('result', result)):
        phrase = str((entry or {}).get('phrase') or '').strip()
        if len(_sync_words(phrase)) < 3:
            raise ValueError(f'Item sync.{role}.phrase must quote at least three words from the narration: ' + str(m.get('name')))
        if not _sync_phrase_in(phrase, narration):
            raise ValueError(f'Item sync.{role}.phrase is not in the narration: ' + str(m.get('name')))
    try:
        action_at = float(action.get('at'))
        result_at = float(result.get('at'))
    except (TypeError, ValueError):
        raise ValueError('Item sync needs numeric action.at and result.at seconds: ' + str(m.get('name'))) from None
    window = [float(x) for x in (m.get('payoff_window') or [-1, -1])]
    tolerance = float(rules.get('tolerance_seconds', 1.0))
    action_time = float((report or {}).get('action', action_at))
    consequence = float((report or {}).get('consequence', result_at))
    if not window[0] - .01 <= action_at <= window[1] + .01:
        raise ValueError(f'The action words are timed at {action_at:.2f}s outside the payoff window {window[0]:.2f}–{window[1]:.2f}s: ' + str(m.get('name')))
    if abs(action_at - action_time) > tolerance:
        raise ValueError(f'The action words are timed at {action_at:.2f}s but the measured action is at {action_time:.2f}s; say it while it happens: ' + str(m.get('name')))
    if result_at < consequence - .05:
        raise ValueError(f'The result words are timed at {result_at:.2f}s before the consequence at {consequence:.2f}s; say the result after it lands: ' + str(m.get('name')))
    if result_at > length + .01:
        raise ValueError('The result words are timed past the end of the clip: ' + str(m.get('name')))
    return {'rank': m.get('rank'), 'action_at': round(action_at, 3),
            'action_measured': round(action_time, 3),
            'result_at': round(result_at, 3),
            'consequence_measured': round(consequence, 3),
            'action_phrase': action.get('phrase'),
            'result_phrase': result.get('phrase'), 'passed': True}


_NUMBERED_STEP = re.compile(
    r'(?:\b(?:step|number)\s+(?:one|two|three|four|five|1|2|3|4|5)\b)'
    r'|(?:^\s*(?:one|two|three|four|five)\b\s*[:,])', re.I)


def check_explainer_chain(d, config, contract):
    """One session, chronological, contiguous, and explained the whole way.

    The rejected explainer stitched three creators, repeated 3.5 s of footage and
    numbered its beats. This gate makes that shape impossible: every beat comes
    from one source, follows the previous one inside a two-second gap, and the
    narration talks through the beat it covers.
    """
    moments = d['moments']
    sources = {m['source'] for m in moments}
    if len(sources) != 1:
        raise ValueError('An explainer must be cut from one session; this edit uses ' + str(len(sources)) + ' sources')
    rules = contract.get('selection') or {}
    gap_max = float(rules.get('max_gap_seconds', 2.0))
    low, high = config.get('explainer_item_seconds', (6, 20))
    notes = []
    previous_end = None
    for m in moments:
        cuts = m.get('cuts') or [[m['start'], m['end']]]
        if len(cuts) != 1:
            raise ValueError('Each explainer beat must be one continuous cut: ' + str(m.get('name')))
        start, end = cuts[0]
        if previous_end is not None:
            gap = start - previous_end
            if gap < -0.01:
                raise ValueError('Explainer beats must run in order without repeating footage: ' + str(m.get('name')))
            if gap > gap_max:
                raise ValueError(f'Explainer beats must follow each other within {gap_max:.1f}s; {m.get("name")} jumps {gap:.1f}s')
        previous_end = end
        if not low <= end - start <= high:
            notes.append(f'{m.get("name")} runs {end - start:.1f}s; the beat guide is {low}–{high}s and the passage is kept whole')
        narration = str(m.get('narration') or '')
        if _NUMBERED_STEP.search(narration):
            raise ValueError('Explainer narration must flow, not count steps: ' + str(m.get('name')))
    return notes


def _spoken_words(text):
    return re.findall(r"[a-z0-9']+", str(text or '').lower())


def explainer_script_text(d):
    opening = str((d.get('explainer') or {}).get('opening_line') or '')
    lines = [opening] + [str(m.get('narration') or '') for m in d.get('moments', [])]
    return ' '.join(line for line in lines if line.strip())


def listicle_script_text(d):
    opening = str((d.get('listicle') or {}).get('opening_line') or '')
    lines = [opening] + [str(m.get('narration') or '') for m in d.get('moments', [])]
    return ' '.join(line for line in lines if line.strip())


def continuous_script_text(d):
    return explainer_script_text(d) if d.get('content_type') == 'explainer' else listicle_script_text(d)


def script_coverage(script, heard):
    """Ordered share of the written script that the finished audio actually says."""
    from difflib import SequenceMatcher
    written = _spoken_words(script)
    spoken = _spoken_words(heard)
    if not written:
        return 0.0
    matcher = SequenceMatcher(None, written, spoken, autojunk=False)
    matched = sum(block.size for block in matcher.get_matching_blocks() if block.size)
    return matched / len(written)


def check_continuous_transcript(project, d):
    """Hear the finished continuous export before anyone looks at its frames.

    The source creator's audio is muted for both the explainer and the listicle,
    so the only voice in the export is our narration. Transcribing the export
    and matching it against the written script proves both things at once: the
    narration is audible end to end and no streamer is talking over it.
    """
    from speech_evidence import transcribe
    export = Path(project) / 'short.mp4'
    segments = transcribe(export, 300)
    heard = ' '.join(str(s.get('text') or '') for s in segments)
    script = continuous_script_text(d)
    coverage = script_coverage(script, heard)
    report = {'export_sha256': digest(export), 'coverage': round(coverage, 4),
              'script_words': len(_spoken_words(script)),
              'heard_words': len(_spoken_words(heard)),
              'segments': segments, 'transcript': heard,
              'source_audio': 'muted',
              'note': 'ASR of the finished export. The source creator audio is muted, so every heard word is the shipped narration.'}
    write(Path(project) / 'finished-transcript.json', report)
    if coverage < 0.8:
        raise ValueError(f'The finished audio does not match its own script (coverage {coverage:.2f}); the narration must be audible end to end')
    return report


def check_explainer_transcript(project, d):
    return check_continuous_transcript(project, d)


def check_listicle_transcript(project, d):
    return check_continuous_transcript(project, d)


def require_explainer_review(p, sha):
    """An explainer is reviewed on transcript and audio, not frames alone."""
    d = read(p / 'episode.json')
    if d.get('content_type') != 'explainer':
        return
    finished_path = p / 'project' / 'finished-transcript.json'
    if not finished_path.is_file():
        raise ValueError('Explainer review needs finished-transcript.json from the current build; rebuild before reviewing')
    finished = read(finished_path)
    if finished.get('export_sha256') != sha or float(finished.get('coverage') or 0) < 0.8:
        raise ValueError('finished-transcript.json is stale or the narration does not match the script; rebuild and listen again')
    review_path = p / 'project' / 'transcript-review.json'
    if not review_path.is_file():
        raise ValueError('Explainer review needs transcript-review.json: read the final transcript, listen to the mix and confirm each beat')
    report = read(review_path)
    if report.get('export_sha256') != sha or report.get('passed') is not True:
        raise ValueError('transcript-review.json is not for this exact export')
    if report.get('listened') is not True:
        raise ValueError('Confirm you listened to the full mixed audio, not only the frames')
    if report.get('creator_voice_audible') is not False:
        raise ValueError('The explainer must ship without the creator voice; confirm it is not audible')
    steps = report.get('steps') or []
    if len(steps) != 5 or {s.get('rank') for s in steps} != {1, 2, 3, 4, 5}:
        raise ValueError('Transcript review must cover all five beats')
    for step in steps:
        if not str(step.get('heard') or '').strip():
            raise ValueError('Record what the audio actually says for rank ' + str(step.get('rank')))
        if not str(step.get('visible') or '').strip():
            raise ValueError('Record what the frames show for the same words at rank ' + str(step.get('rank')))


def require_listicle_review(p, sha):
    """A listicle is reviewed on the transcript and the action timing.

    The user's complaint was specific: the narration drifted from the footage.
    A frames-only review cannot catch that. This gate requires a sync review
    that records, for every item, the second the action is on screen, what the
    audio says at that second, and what the frame shows, plus a machine check
    that the declared sync phrases survived into the finished mix.
    """
    d = read(p / 'episode.json')
    if d.get('content_type') != 'five_things':
        return
    finished_path = p / 'project' / 'finished-transcript.json'
    if not finished_path.is_file():
        raise ValueError('Listicle review needs finished-transcript.json from the current build; rebuild before reviewing')
    finished = read(finished_path)
    if finished.get('export_sha256') != sha or float(finished.get('coverage') or 0) < 0.8:
        raise ValueError('finished-transcript.json is stale or the narration does not match the script; rebuild and listen again')
    review_path = p / 'project' / 'sync-review.json'
    if not review_path.is_file():
        raise ValueError('Listicle review needs sync-review.json: confirm the words heard at each action are the words on screen')
    report = read(review_path)
    if report.get('export_sha256') != sha or report.get('passed') is not True:
        raise ValueError('sync-review.json is not for this exact export')
    if report.get('listened') is not True:
        raise ValueError('Confirm you listened to the full mixed audio, not only the frames')
    if report.get('creator_voice_audible') is not False:
        raise ValueError('The listicle must ship without the source creator voice; confirm it is not audible')
    steps = report.get('items') or report.get('steps') or []
    if len(steps) != 5 or {s.get('rank') for s in steps} != {1, 2, 3, 4, 5}:
        raise ValueError('Sync review must cover all five items')
    for step in steps:
        if not isinstance(step.get('at'), (int, float)):
            raise ValueError('Record the action timestamp for rank ' + str(step.get('rank')))
        if not str(step.get('heard') or '').strip():
            raise ValueError('Record what the audio says at the action for rank ' + str(step.get('rank')))
        if not str(step.get('visible') or '').strip():
            raise ValueError('Record what the frame shows at the same time for rank ' + str(step.get('rank')))
        if step.get('narration_follows_action') is not True:
            raise ValueError('Confirm the narration follows the action exactly for rank ' + str(step.get('rank')))
    # Machine check: the declared sync phrases must be in the recognized audio.
    audio_path = p / 'project' / 'audio-review.json'
    if audio_path.is_file():
        audio = read(audio_path)
        rows = {row.get('rank'): row for row in audio.get('moments') or []}
        for moment in d.get('moments') or []:
            sync = moment.get('sync') or {}
            heard = str((rows.get(moment.get('rank')) or {}).get('recognized_from_final_mix') or '')
            for role in ('action', 'result'):
                phrase = str((sync.get(role) or {}).get('phrase') or '')
                if phrase and script_coverage(phrase, heard) < 0.6:
                    raise ValueError(f'The final mix at rank {moment.get("rank")} does not say the {role} line: {phrase!r}')




def validate(p,at=None):
    from moment_quality import evaluate as editorial
    from traction import evaluate as traction
    import formats as format_registry
    c=read(CONFIG);d=read(p/'episode.json');research=read(p/'research.json');at=at or datetime.now(timezone.utc)
    contract=format_registry.contract_for_episode(d) or {}
    happening_rules=(contract.get('selection') or {}).get('happening') or {}
    happening_gate='visible_happening' in (contract.get('gates') or [])
    listicle=is_continuous(d)
    duration_notes=[]
    if len(d['moments'])!=5:raise ValueError('Exactly FIVE moments required. Keep this episode unfinished and continue research.')
    order=[1,2,3,4,5] if listicle else [5,4,3,2,1]
    if [m.get('rank') for m in d['moments']]!=order:raise ValueError('Moments must be ordered '+','.join(map(str,order)))
    gaming_contract=(contract or {}).get('category','gaming')=='gaming'
    if gaming_contract and d['theme'] not in {t['id'] for t in c['themes']}:raise ValueError('Theme is not in the catalog')
    if not gaming_contract:
        import formats as format_registry
        topics={row['id'] for row in format_registry.topics((contract or {}).get('category'))}
        if d['theme'] not in topics:raise ValueError('Theme is not a topic of this category')
    if not 1<=len(d.get('title',''))<=40 or re.search(r'^top\s*5',d['title'],re.I):raise ValueError('Use a short second title line; TOP 5 is added automatically')
    supplied=d.get('selection_mode')=='user_supplied'
    if supplied and (not d.get('selection_instruction') or any(s.get('selection_override',{}).get('requested_by')!='user' or not s.get('selection_override',{}).get('instruction') for s in d['sources'])):
        raise ValueError('User-supplied mode requires the actual instruction and explicit source selections')
    scope=research.get('platform_scope') or PLATFORMS
    if any(p not in PLATFORMS for p in scope):raise ValueError('Research platform_scope contains an unknown platform')
    for platform in (() if supplied else scope):
        r=research['platforms'].get(platform,{})
        if r.get('status') not in ('checked','blocked') or not r.get('checked_at') or not r.get('urls') or not r.get('detail'):raise ValueError('Missing actual research coverage/error for '+platform)
        checked=datetime.fromisoformat(r['checked_at'].replace('Z','+00:00'))
        grace=float(c.get('review_grace_hours',48))
        if not 0<=(at-checked).total_seconds()<=grace*3600:raise ValueError('Research record is past the review grace; run discovery again: '+platform)
    sources={s['id']:s for s in d['sources']};used=used_rows(d['id']);old_events=set()
    for row in used:
        old_events.update(m.get('event_key') for m in row.get('moments',[]) if m.get('event_key'))
    seen_events=set();seen_sources=set();creators={};duration=0;rank_scores={};payoff_reports=[];happening_reports=[];claim_reports=[];sync_reports=[];cut_reports=[]
    for m in d['moments']:
        s=sources[m['source']];url=canonical(s['url']);key=m.get('event_key');file=Path(s['file'])
        import rejections
        rejections.require_clear(s,m)
        actual_hash=digest(file)
        if actual_hash!=s.get('sha256'):raise ValueError('Source file changed; re-inspect it: '+s['id'])
        if not key or key in seen_events or key in old_events:raise ValueError('Missing or repeated real-event key')
        seen_events.add(key)
        single_source=creator_cap_exempt(d,contract)
        # maximum_same_source=1: one selected moment per source file. A single
        # long stream can feed several lanes, but one episode cannot cut twice
        # from the same file. The explainer is one session by contract.
        if not single_source and s['id'] in seen_sources:
            raise ValueError('Each moment must come from a different source clip; pick another capture instead of cutting twice from '+s['id'])
        seen_sources.add(s['id'])
        creator=(s.get('performer') or s['creator']).strip().lower()
        creators[creator]=creators.get(creator,0)+1
        # A continuous single-source format (the explainer) is one session by
        # contract, so it cannot trip the multi-creator cap.
        if not single_source:
            subject=style_reference.clean_topic(d.get('single_subject')).lower()
            if subject:
                if creator!=subject:
                    raise ValueError('This episode is limited to its recorded single subject: '+subject)
                if not d.get('single_subject_reason'):
                    raise ValueError('Single-subject episodes must record why one performer fills the list')
            elif creators[creator]>c['max_same_creator']:raise ValueError('Too many clips from one creator/performer')
        if 'UNKNOWN' in s['creator']:raise ValueError('Resolve the creator before selecting')
        if gaming_contract:
            if s.get('content_type') not in ('gameplay','official','fan_made','generated'):raise ValueError('Verify whether the source is actual gameplay, official material or a fan-made/generated scene')
        elif s.get('content_type') in (None,'','unverified'):
            raise ValueError('Record what the source actually is: a product demonstration, tutorial, original footage or official material')
        if not s.get('has_audio') or not probe(file)['has_audio']:raise ValueError('Missing original audio')
        pub=s.get('published_at')
        override=s.get('selection_override') or {}
        override_ok=override.get('requested_by')=='user' and bool(override.get('instruction'))
        if not override_ok and not pub:raise ValueError('Source needs fresh dated traction evidence: a real publication timestamp inside the 3–24 hour window')
        check_source_policy(s,c,at,window=not override_ok,game=episode_game(d,contract))
        # View/engagement thresholds rank UPLOADED short-form/gameplay/moment videos. A live
        # stream or VOD is primary capture with no meaningful view velocity while it airs, so
        # its provenance is exempt (configured below, never a silent threshold change).
        exempt={str(x).lower() for x in c.get('source_policy',{}).get('traction_exempt_provenance',[])}
        provenance=(s.get('provenance') or {}).get('type')
        if not override_ok and provenance not in exempt:
            activity=traction({'platform':s['platform'],'published_at':pub,'metrics':s.get('metrics',{})},s.get('metric_history',[]),read(ROOT/'top5'/'research-settings.json').get('traction'),at=at)
            if not activity['eligible']:raise ValueError('Source needs fresh dated traction evidence: '+s['id'])
        if s.get('reuse_basis',{}).get('type') in (None,'unknown') or not s.get('reuse_basis',{}).get('reference'):raise ValueError('Record the real reuse/editorial basis without inventing a grant')
        rating=editorial(m)
        rank_scores[m['rank']]=rating['score']
        if not rating['eligible'] or rating['score']<c['min_editorial_score'] or not c['min_theme_fit']<=m.get('theme_fit',0)<=5:raise ValueError('Moment does not meet the theme/standout rubric')
        if not 1<=len(m.get('name',''))<=24:raise ValueError('Use a concise checklist label, at most 24 characters')
        evidence=Path(m.get('inspection',''))
        if not evidence.is_absolute():evidence=p/evidence
        inspected=read(evidence/'inspection.json')
        if inspected['source_sha256']!=actual_hash or inspected['source']!=s['id'] or not (evidence/'frames.jpg').exists():raise ValueError('Inspection evidence does not match source')
        if not m.get('visual_observation'):raise ValueError('Record what was actually observed in the source')
        cuts=m.get('cuts') or [[m['start'],m['end']]]
        if any(not 0<=a<b<=s['duration']+.1 for a,b in cuts):raise ValueError('Invalid source trim')
        if any(a<inspected['start']-.01 or b>inspected['end']+.01 for a,b in cuts):raise ValueError('Selected cut falls outside inspected source interval')
        length=sum(b-a for a,b in cuts);duration+=length
        a,b=m.get('payoff_window',[-1,-1])
        if not 0<=a<b<=length:raise ValueError('Define the actual payoff_window relative to edited clip')
        check_narration(m,d,c,length)
        from claims import require as require_claim
        claim_reports.append(require_claim(m))
        numeral={5:'five',4:'four',3:'three',2:'two',1:'one'}[m['rank']]
        lead=r'^(?:number\s+)?(?:'+numeral+'|'+str(m['rank'])+r')\b'
        numbered=d.get('content_type')!='explainer'
        if listicle:
            lead=r'^(?:(?:and\s+)?(?:the\s+)?(?:step\s+)?(?:number\s+)?(?:'+numeral+'|'+str(m['rank'])+r'|first|second|third|fourth|fifth))\b'
        # The five-things template counts its items out loud. An explainer must
        # not: its narration flows across the chain, so it has no numeral lead.
        if listicle and numbered and not re.match(lead,m['narration'],re.I):raise ValueError('Narration numeral does not match rank')
        if listicle:
            low_item,high_item=c.get('listicle_item_seconds',[8,18])
            if d.get('content_type')=='explainer':
                low_item,high_item=c.get('explainer_item_seconds',[6,20])
            if not low_item<=length<=high_item:
                duration_notes.append(f'{m["name"]} runs {length:.1f}s; the item guide is {low_item:g}–{high_item:g}s and the beat is kept whole')
        if not 0<=m.get('focus',50)<=100:raise ValueError('Invalid crop focus')
        if m.get('framing','cover') not in ('cover','contain'):raise ValueError('Invalid framing')
        framing_policy(m,s,d.get('content_type'))
        from payoff_audit import audit_moment
        payoff_reports.append(audit_moment(m,s))
        if happening_gate:
            from happening import require as require_happening
            happening_reports.append(require_happening(m,s,happening_rules))
            if not listicle:
                note=check_ranked_cut(m,length,happening_reports[-1],contract)
                if note:duration_notes.append(note)
            elif d.get('content_type')=='five_things':
                cut_reports.append(check_listicle_cut(m,length,happening_reports[-1],contract))
                sync_reports.append(check_narration_action_sync(m,length,happening_reports[-1],contract))
        if s.get('content_type') in ('fan_made','generated'):
            if d['theme']!='fan-memes' and not override_ok:raise ValueError('Fan-made footage cannot stand in for gameplay')
            if 'FAN-MADE' not in m.get('content_label','').upper():raise ValueError('Fan-made scene needs persistent visible label')
    total=duration
    lesson_report=None
    product_report=None
    if listicle:
        config=composition_config(d,'each_moment')
        if d.get('content_type')=='explainer':
            # One continuous passage: there is no replayed cold open, so the
            # chain is exactly the five beats and nothing repeats.
            duration_notes.extend(check_explainer_chain(d,c,contract or {}))
            total=duration
            low,high=c.get('explainer_seconds',[55,80])
            # The floor scales with the passage: wall-to-wall speech at the
            # slowest measured read, with an absolute content minimum on top.
            rate_low=float(c.get('explainer_narration_low_words_per_second',2.8))
            floor=max(int(c.get('explainer_narration_min_words',0)),int(total*rate_low))
            from storytelling import check_explainer
            story=check_explainer(d['moments'])
            label='Explainer'
            if not low<=total<=high:duration_notes.append(f'{label} runs {total:.1f}s; the guide is {low}–{high}s and every required beat is present')
        else:
            cold=config['cold_open'];hook=sum(b-a for a,b in cold['cuts'])
            hook_source=sources.get(cold['source'])
            if not hook_source:raise ValueError('Continuous formats need an inspected source for the cold open')
            if hook_source.get('content_type') not in ('gameplay','official'):raise ValueError('The cold open must be real gameplay, not fan-made or generated footage')
            if any(not 0<=a<b<=hook_source['duration']+.1 for a,b in cold['cuts']):raise ValueError('Cold-open cut falls outside its source')
            total=duration+hook
            low,high=c.get('listicle_seconds',[58,75])
            floor=int(c.get('listicle_narration_min_words',150))
            from storytelling import check_claim_proof, check_lesson
            selection_rules=contract.get('selection') or {}
            lesson_rules=selection_rules.get('lesson') or {}
            product_rules=selection_rules.get('product') or {}
            product_report=None
            if product_rules.get('required'):
                # A product roundup is not a lesson listicle: the proof is the
                # product doing the job, the price actually shown, and an honest
                # verdict. See app/product.py.
                import product as product_gate
                product_report=product_gate.audit(d['moments'],contract)
                if not product_report['passed']:
                    raise ValueError('Product demonstration check failed: '+' | '.join(product_report['issues']))
                story=product_report
            else:
                story=check_claim_proof(d['moments'])
            if int(lesson_rules.get('block_version') or 0)>=2:
                # The teachable-item gate: trigger, method, correction, scope
                # and a measured context block. See app/lesson.py.
                import lesson as lesson_gate
                lesson_report=lesson_gate.audit(d['moments'],contract)
                if not lesson_report['passed']:
                    raise ValueError('Lesson/context check failed: '+' | '.join(lesson_report['issues']))
            else:
                lesson_report=None if product_rules.get('required') else check_lesson(d['moments'])
            label='Listicle'
            if not low<=total<=high:duration_notes.append(f'{label} runs {total:.1f}s; the guide is {low}–{high}s and every required beat is present')
        if d.get('content_type')=='explainer':
            words=sum(spoken_count(m.get('narration')) for m in d['moments'])
            words+=spoken_count((d.get('explainer') or {}).get('opening_line'))
        else:
            words=listicle_script_words(d)
        if words<floor:raise ValueError(f'{label} narration needs at least {floor} spoken words across the five items; this script has {words}')
        from storytelling import require_lint, check_script
        max_sentence=(contract.get('script') or {}).get('max_sentence_words')
        script_lint=require_lint(d['moments'],max_words=max_sentence)
        story['script_lint']=script_lint
        if gaming_contract and not product_rules.get('required'):
            # The full micro-story gate (turn, outcome, personal voice, one
            # honest discovery) is the gaming listicle's contract. Product and
            # news formats keep the universal lint above and their own gate.
            story['script']=check_script(d['moments'])
        write(p/'script-review.json',story['script'] if 'script' in story else script_lint)
        story['duration_notes']=duration_notes
        if lesson_report:
            story['lesson']=lesson_report
            write(p/'lesson-review.json',lesson_report)
        if product_report:
            story['product']=product_report
            write(p/'product-review.json',product_report)
        if sync_reports:
            story['sync']=sync_reports
            write(p/'sync-audit.json',{'passed':True,'version':1,'items':sync_reports,
                  'note':'Declared action/result phrases are inside the payoff window and timed to the measured action and consequence.'})
        write(p/'story-review.json',story)
    else:
        # The rendered video includes the cold open, so the ceiling applies to
        # the whole export rather than to the ranked segments alone.
        hook=sum(b-a for a,b in episode_opening(d,'each_moment')['cold_open']['cuts'])
        total=duration+hook
        if not 15<=duration:raise ValueError('Total duration must be at least 15 seconds of ranked clips')
        if total>c['max_seconds']:duration_notes.append(f'Total runs {total:.1f}s including the {hook:.1f}s cold open; the guide ceiling is {c["max_seconds"]}s and every required beat is present')
        from storytelling import check_peak
        check_peak(rank_scores)
        write(p/'story-review.json',{'format':d.get('content_type','top5'),'passed':True,
              'rank_scores':{str(rank):score for rank,score in sorted(rank_scores.items(),reverse=True)},
              'cold_open':'rank-1 payoff, replayed as the final item',
              'duration_notes':duration_notes,
              'note':'Peak-first open and peak-end close; rank 1 carries the highest editorial score.'})
    import editorial
    review=None
    if contract:
        write(p/'format-contract.json',contract)
        review=editorial.review_episode(d,contract)
        write(p/'editorial-review.json',review)
        if contract['applicability'].get('pacing_enforced'):
            from editorial.pacing import enforce
            enforce(review.get('pacing') or {},'script')
    if happening_gate:
        write(p/'happening-review.json',{'passed':True,'version':1,
              'rules':happening_rules,'moments':happening_reports,
              'note':'Machine-measured onset, action, consequence and crop containment; every moment passed.'})
    import critic
    verdict=critic.review_episode(d,contract=contract,project=None,total=total,
                                  taken_events=old_events,stage='preflight')
    write(p/'critic-report.json',verdict)
    critic.require(verdict,gate='validate',subject=d.get('id'))
    return {'passed':True,'moments':5,'duration':round(total,3),'sources':len({m['source'] for m in d['moments']}),'theme':d['theme'],
            'content_type':d.get('content_type','top5'),'format':contract['id'] if contract else None,
            'category':contract['category'] if contract else None,
            'editorial_findings':review.get('finding_count') if review else None,
            'duration_notes':duration_notes,
            'payoff_audit':payoff_reports,
            'claim_audit':claim_reports,
            'lesson_audit':lesson_report,
            'sync_audit':sync_reports if sync_reports else None,
            'cut_audit':cut_reports if cut_reports else None,
            'happening_audit':happening_reports if happening_gate else None}

def invoke(args):
    result=subprocess.run([str(a) for a in args],cwd=ROOT,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=1800)
    if result.returncode:raise RuntimeError((result.stdout+'\n'+result.stderr)[-3000:])
    return result.stdout

def captions(p,d):
    sources={s['id']:s for s in d['sources']};credits=[];ig=[]
    for m in d['moments']:
        s=sources[m['source']];line=f'{m["rank"]}. {m["name"]} — {s["platform"].upper()}: {s["creator"]}\n{s["url"]}'
        credits.append(line);ig.append(line.replace('@',''))
    label='\nFan-made scenes are labelled on screen; they are not genuine gameplay.' if any(m.get('content_label') for m in d['moments']) else ''
    listicle=is_continuous(d)
    explainer=d.get('content_type')=='explainer'
    if d.get('caption_hook'):
        intro=d['caption_hook']
    elif explainer:
        intro=(d.get('explainer') or {}).get('opening_line') or d['title']
    elif listicle:
        intro=(d.get('listicle') or {}).get('opening_line') or f'Top 5 {d["title"].title()}.'
    else:
        intro=f'Top 5 {d["title"].title()}.'
    tags=d.get('hashtags',['#GTA6','#GTAVI','#GamingClips'])
    footer='\n\nSynthetic narration. Fan edit; not affiliated with Rockstar Games.\n'+' '.join(tags)
    yt=intro+label+'\n\nOriginal sources and credits:\n'+'\n\n'.join(credits)+footer
    insta=intro+label+'\n\nSources (original platforms):\n'+'\n\n'.join(ig)+footer
    if len(insta)>2200:raise ValueError('Instagram caption exceeds 2,200 characters; shorten the caption hook/credit labels')
    (p/'project'/'youtube-description.txt').write_text(yt,encoding='utf-8');(p/'project'/'instagram-caption.txt').write_text(insta,encoding='utf-8')
    default_title=d['title'].title() if listicle else f'Top 5 {d["title"].title()}'
    if explainer:
        default_title=d['title']
    title=d.get('publish_title',default_title)
    write(p/'project'/'publish-metadata.json',{'title':title,'youtube':read(CONFIG)['youtube'],'instagram':read(CONFIG)['instagram'],'audience':'not_made_for_kids','ai_disclosure':'Synthetic narration; disclose generated scenes truthfully.','published':False})
    import formats as format_registry, editorial
    contract=format_registry.contract_for_episode(d)
    if contract:
        write(p/'project'/'packaging-review.json',editorial.review_packaging(d,insta,contract,title=title))

def final_frames(p):
    """Export review sheets: one mid-payoff frame plus the payoff sequence.

    A single midpoint frame hid a wrong payoff window. The payoff strip samples
    the window and the first second after it, so the reviewer can see whether the
    narrated consequence actually lands inside the cut.
    """
    from PIL import Image,ImageDraw
    project=p/'project';plan=read(project/'edit-plan.json');sheet=Image.new('RGB',(1080,410),'#111');draw=ImageDraw.Draw(sheet)
    moments=[m for m in plan['moments'] if not m.get('cold_open')]
    payoff_sheet=Image.new('RGB',(1080,420*len(moments)),'#111')
    for i,m in enumerate(moments):
        a,b=m['payoff_window'];t=m['timeline_start']+(a+b)/2;frame=project/f'final-rank-{m["rank"]}.jpg'
        invoke([ROOT/'runtime-bin/ffmpeg.exe','-y','-v','error','-ss',t,'-i',project/'short.mp4','-frames:v','1','-vf','scale=216:384',frame])
        sheet.paste(Image.open(frame),(i*216,0));draw.text((i*216+5,389),f'Rank {m["rank"]} / {t:.2f}s',fill='white')
        strip=Image.new('RGB',(1080,420),'#111');strip_draw=ImageDraw.Draw(strip)
        end=min(float(m['duration']),float(b)+1.0)
        samples=[a+(end-a)*k/4 for k in range(5)]
        for j,stamp in enumerate(samples):
            moment_frame=project/f'payoff-rank-{m["rank"]}-{j}.jpg'
            invoke([ROOT/'runtime-bin/ffmpeg.exe','-y','-v','error','-ss',m['timeline_start']+stamp,'-i',project/'short.mp4','-frames:v','1','-vf','scale=216:384',moment_frame])
            strip.paste(Image.open(moment_frame),(j*216,0));strip_draw.text((j*216+5,389),f'{stamp:.2f}s',fill='white')
        strip.save(project/f'payoff-rank-{m["rank"]}.jpg')
        payoff_sheet.paste(strip,(0,i*420))
        proof = m.get('proof')
        if isinstance(proof, dict):
            when = float(proof.get('time', -1))
            if not 0 <= when <= float(m['duration']):
                raise ValueError('Proof frame is outside its clip: ' + str(m.get('name')))
            invoke([ROOT/'runtime-bin/ffmpeg.exe','-y','-v','error',
                    '-ss',m['timeline_start']+when,'-i',project/'short.mp4',
                    '-frames:v','1','-vf','scale=1080:-2',project/f'proof-rank-{m["rank"]}.jpg'])
    sheet.save(project/'final-frames.jpg');payoff_sheet.save(project/'payoff-frames.jpg')

def episode_opening(d,mode='each_moment'):
    """Three-second native-audio cold open plus the creator's heading format.

    The best-ranked moment donates its real payoff as the opening banger, with
    original sound at full level, while the narrator says "Top 5 GTA 6 X
    moments." inside those three seconds. Only the topic word is red.
    """
    import games
    game=episode_game(d)
    subject=None
    if game:
        aliases=games.get(game).get('aliases') or []
        subject=aliases[0] if aliases else game
        heading_prefix='TOP 5 '+subject.upper()
    else:
        import formats as format_registry
        contract=format_registry.contract_for_episode(d) or {}
        subject=contract.get('category_label') or 'clips'
        heading_prefix='TOP 5 '+subject.upper()
    # A spoken alias keeps the title line inside three seconds without changing
    # the on-screen keyword, e.g. heading ISHOWSPEED but "Top 5 GTA 6 Speed moments."
    topic=style_reference.clean_topic(d.get('opening_topic') or style_reference.topic_from_title(d['title'],game))
    best=min(d['moments'],key=lambda m:m.get('rank',5))
    window=style_reference.cold_open_window(best,style_reference.OPENING_SECONDS)
    cold={'source':best['source'],'cuts':[window],
          'narration':style_reference.opening_line(topic.lower(),game=game,subject=subject),'narration_offset':.06,
          'focus':best.get('focus',50),'framing':best.get('framing','cover')}
    for key in ('layout','crop','face_crop','focus_override','auto_center'):
        if best.get(key) is not None:cold[key]=best[key]
    # Only the three-second hook is spoken. The five ranked items carry their
    # own native audio, so there is no per-item voice-over and no word captions.
    return {'cold_open':cold,'narration_mode':'opening_only',
            'heading':{'prefix':heading_prefix,'keyword':topic.upper(),'suffix':'MOMENTS'}}

def listicle_opening(d,mode='each_moment'):
    """Reference-creator format: the promise is spoken over the opening action.

    All eight measured JayWayy Shorts open on real gameplay with the “In GTA 6 …
    five things” line and no firearm beat. The earlier gunshot-hook house rule
    was a divergence from that template, so the hook now takes its 2–3 seconds
    from the first-ranked item’s own payoff and nothing is fabricated.
    """
    spec=d.get('listicle') or {}
    narration=spec.get('opening_line') or ''
    import games
    game=episode_game(d)
    if game:
        row=games.get(game)
        subject=[row.get('label') or row['id']]+list(row.get('aliases') or [])+[row['id']]
    else:
        import formats as format_registry
        contract=format_registry.contract_for_episode(d) or {}
        subject=contract.get('category_label') or 'clips'
    style_reference.check_listicle_intro(narration,subject)
    best=min(d['moments'],key=lambda m:m.get('rank',5))
    window=style_reference.cold_open_window(best,style_reference.OPENING_SECONDS)
    cold={'source':best['source'],'cuts':[window],'narration':narration,'narration_offset':.06,
          'focus':best.get('focus',50),'framing':best.get('framing','cover')}
    for key in ('crop','focus_override','auto_center'):
        if best.get(key) is not None:cold[key]=best[key]
    # The listicle never shows the streamer and never carries the streamer's
    # voice: the hook inherits the gameplay crop but not a facecam pane, and the
    # whole format is mixed narration-only.
    return {'cold_open':cold,'narration_mode':mode,'format':'listicle',
            'source_audio':'muted'}

def explainer_opening(d,mode='each_moment'):
    """One continuous passage: the promise opens the first beat, nothing replays.

    A cold open that replays rank 1 is exactly the jump-cut the explainer must
    not have. The spoken promise rides the first frame of the one continuous
    passage, and the voice then explains each next visible beat through to the
    end. The creator's audio is muted, so the mix carries our narration and a
    low game bed only.
    """
    spec=d.get('explainer') or {}
    narration=str(spec.get('opening_line') or '').strip()
    if not narration:
        raise ValueError('An explainer needs a spoken opening promise')
    if len(narration.split())>14:
        raise ValueError('The explainer promise must land inside the first three seconds')
    return {'narration_mode':'each_moment','format':'explainer',
            'opening_narration':narration,'source_audio':'muted'}

def composition_config(d,mode='each_moment'):
    if d.get('content_type')=='five_things':return listicle_opening(d,mode)
    if d.get('content_type')=='explainer':return explainer_opening(d,mode)
    return episode_opening(d,mode)

def compose(project,d,config):
    from composition import build,build_listicle
    sources={s['id']:s for s in d['sources']}
    if is_continuous(d):return build_listicle(project,d['moments'],sources,config=config,title=d['title'])
    return build(project,d['moments'],sources,config=config,title=d['title'])

def build_episode(p):
    if read(p/'state.json')['status'] in ('published','publishing','finished'):raise ValueError('This episode is immutable; start a new one.')
    with lock('production'):
        try:
            saved=read(p/'state.json');video=p/'project'/'short.mp4';audio=p/'project'/'audio-review.json'
            if saved.get('status')=='needs_attention':
                import failures
                saved=failures.reset_for_inputs(saved,'export',digest(p/'episode.json'))
                write(p/'state.json',saved)
                if not failures.allow_retry(saved,'export',subject=p.name):
                    raise ValueError('Export rebuild budget is spent; change the source, crop or script instead of retrying the same inputs')
                saved=failures.record_retry(saved,'export');write(p/'state.json',saved)
            fingerprint=render_fingerprint()
            if saved['status'] in ('ready','needs_visual_review') and saved.get('input_sha256')==digest(p/'episode.json') and saved.get('render_fingerprint')==fingerprint and video.exists() and audio.exists():
                sha=digest(video);report=read(audio)
                if sha==saved.get('export_sha256')==report.get('export_sha256') and report.get('passed'):
                    print('Existing checked export is unchanged; resuming its review/publication stage.',flush=True);return p/'project'
            input_hash=digest(p/'episode.json');check=validate(p)
            if digest(p/'episode.json')!=input_hash:raise ValueError('Episode changed during validation; retry with a stable manifest.')
            write(p/'validation.json',check);state(p,'building','Building the shared Hyperframes composition; see build.log.')
            from editor import render
            d=read(p/'episode.json');sources={s['id']:s for s in d['sources']};project=p/'project'
            compose(project,d,composition_config(d,'each_moment'));plan=read(project/'edit-plan.json')
            for m in plan['moments']:
                if m.get('cold_open'):continue
                if is_continuous(d):continue
                a,b=m['payoff_window'];n=m['narration_offset'];end=n+m['narration_duration']
                if max(a,n)<min(b,end):raise ValueError('Narration covers the original payoff: '+m['name']+'; adjust narration_offset or shorten voice.')
            captions(p,d);render(ROOT,project)
            state(p,'checking_audio','Reviewing the final mixed soundtrack; this is machine hearing, not a direct-listening claim.')
            output=invoke([sys.executable,ROOT/'app'/'audit_audio.py',project]);(project/'audio-audit.log').write_text(output,encoding='utf-8')
            final_frames(p);sha=digest(project/'short.mp4')
            if d.get('content_type') in ('explainer','five_things'):
                # Hear the finished mix, transcribe it and refuse it when the
                # words do not match the script the frames illustrate. Both
                # continuous formats mute the source creator.
                check_continuous_transcript(project,d)
            if digest(p/'episode.json')!=input_hash:raise ValueError('Episode changed during render; rebuild the updated inputs before review.')
            if any(digest(sources[m['source']]['file'])!=sources[m['source']]['sha256'] for m in d['moments']):raise ValueError('A selected source changed during rendering; re-inspect and rebuild.')
            import critic, formats as format_registry
            verdict=critic.review_episode(d,contract=format_registry.contract_for_episode(d),
                                          project=project,total=plan.get('duration'),stage='build')
            write(project/'critic-report.json',verdict)
            critic.require(verdict,gate='build',subject=d.get('id'))
            state(p,'needs_visual_review','Inspect all five final exported scene frames and play the final video; submit visual-review.json.',export_sha256=sha,input_sha256=input_hash,render_fingerprint=fingerprint)
            return project
        except Exception as exc:
            state(p,'needs_attention',str(exc));raise

def narrate_episode(p):
    """Prepare the same local voice + original-sound mix without an expensive render."""
    with lock('production'):
        try:
            validate(p);d=read(p/'episode.json');project=p/'project'
            state(p,'preparing','Preparing local narration and five original-audio tracks.')
            compose(project,d,composition_config(d,'each_moment'));captions(p,d)
            plan=read(project/'edit-plan.json')
            for m in plan['moments']:
                if m.get('cold_open'):continue
                if is_continuous(d):continue
                a,b=m['payoff_window'];start=m['narration_offset'];end=start+m['narration_duration']
                if max(a,start)<min(b,end):raise ValueError('Narration overlaps original payoff: '+m['name'])
            state(p,'prepared','Narration and native-sound tracks prepared; run build for the checked final export.')
            return {'project':str(project),'voice':read(ROOT/'house-style.json')['voice'],'original_audio':'Five independent native-sound tracks, ducked only during short narration.','next':'top5.py build '+d['id']}
        except Exception as exc:state(p,'needs_attention',str(exc));raise

def review(p,review_file):
    project=p/'project';sha=digest(project/'short.mp4');audio=read(project/'audio-review.json');r=read(review_file)
    if read(p/'state.json').get('input_sha256')!=digest(p/'episode.json'):raise ValueError('Episode inputs changed after render; rebuild before review')
    if not audio['passed'] or audio['export_sha256']!=sha:raise ValueError('Final export does not have a passing current audio review')
    if r.get('export_sha256')!=sha or r.get('passed') is not True:raise ValueError('Visual review is not for this exact export')
    scenes=r.get('scenes',[])
    if {s.get('rank') for s in scenes}!={1,2,3,4,5} or len(scenes)!=5 or any(not s.get('observation') or not s.get('payoff_observation') for s in scenes):raise ValueError('Observe all five scenes and their payoff strips; record observation and payoff_observation for each rank')
    d=read(p/'episode.json')
    require_explainer_review(p,sha)
    if d.get('content_type')=='five_things':
        require_listicle_review(p,sha)
    from claims import tokens
    proofs={m['rank']:m['proof'] for m in d['moments'] if isinstance(m.get('proof'),dict)}
    for scene in scenes:
        proof=proofs.get(scene.get('rank'))
        if not proof:continue
        readback=str(scene.get('proof_read') or '').strip()
        if not readback:raise ValueError('Read the exported proof frame and record proof_read for rank '+str(scene['rank']))
        shown=tokens(proof.get('shows'))
        if shown and not shown<=tokens(readback):raise ValueError('proof_read does not match what the proof frame declares for rank '+str(scene['rank'])+': expected '+proof.get('shows'))
    write(project/'visual-review.json',r);state(p,'ready','Checked export ready. Publish only if requested; otherwise finish the export-only episode.',export_sha256=sha)
    import critic, formats as format_registry
    plan_path=project/'edit-plan.json'
    total=read(plan_path).get('duration') if plan_path.exists() else None
    verdict=critic.review_episode(d,contract=format_registry.contract_for_episode(d),
                                  project=project,total=total,stage='review')
    write(project/'critic-report.json',verdict)
    critic.require(verdict,gate='review',subject=d.get('id'))

def archive(p):
    d=read(p/'episode.json');row={**d,'status':read(p/'state.json')['status'],'archived_at':now(),'project':str(p/'project')}
    selected={m['source'] for m in d['moments']};row['sources']=[s for s in d['sources'] if s['id'] in selected]
    with lock('history'):
        h=history();h['episodes']=[x for x in h['episodes'] if x['id']!=d['id']]+[row];write(HISTORY,h)


def retire(p,reason):
    """Preserve an episode that can never be built, and free the active queue.

    A selected source stays valid while it was 3–24 hours old when it was found
    and no more than `review_grace_hours` (48) have passed since discovery. When an
    episode
    sits unfinished past that window it can never pass validation again, but its
    folder still occupies the single active slot and locks its footage. Retiring
    records the reason and the real sources, then moves the folder out of the
    production queue. Nothing is published, and no score or observation is added.
    """
    reason=str(reason or '').strip()
    if not reason:raise ValueError('Record why this episode is retired')
    saved=read(p/'state.json')
    if saved['status'] in ('publishing','published','finished'):
        raise ValueError('Published or finished episodes are immutable')
    d=read(p/'episode.json');dest=ROOT/'outputs'/'retired'/p.name
    if dest.exists():raise ValueError('A retired copy already exists: '+str(dest))
    selected={m['source'] for m in d.get('moments',[])}
    row={**d,'status':'retired','retired_at':now(),'retire_reason':reason,'project':str(dest/'project'),
         'sources':[s for s in d.get('sources',[]) if s['id'] in selected]}
    with lock('history'):
        h=history();h['episodes']=[x for x in h['episodes'] if x['id']!=d['id']]+[row];write(HISTORY,h)
    state(p,'retired',reason)
    dest.parent.mkdir(parents=True,exist_ok=True)
    shutil.move(str(p),str(dest))
    return {'id':d['id'],'retired_to':str(dest),'reason':reason}

def record_publish(p,platform,url,account,evidence,verified,verification=None,delivery=None,scheduled_for=None):
    c=read(CONFIG);expected=c[platform]['handle'];expected=expected.lstrip('@').lower()
    if account.lstrip('@').lower()!=expected:raise ValueError('Wrong publishing account')
    host=(urlparse(url).hostname or '').lower()
    allowed={'youtube':{'youtube.com','www.youtube.com','youtu.be'},'instagram':{'instagram.com','www.instagram.com'}}
    if urlparse(url).scheme!='https' or host not in allowed[platform]:raise ValueError('Wrong publication URL platform')
    if platform=='youtube' and not canonical(url).startswith('youtube:'):raise ValueError('Record the video permalink, not a channel/profile URL')
    if platform=='instagram' and not re.search(r'/(?:reel|p)/[^/]+',urlparse(url).path):raise ValueError('Record the Reel permalink, not a profile URL')
    if not verified or not Path(evidence).is_file():raise ValueError('Save an actual platform confirmation and verify publication first')
    s=read(p/'state.json');project=p/'project';sha=digest(project/'short.mp4')
    if s.get('input_sha256')!=digest(p/'episode.json'):raise ValueError('Episode inputs changed after review; rebuild before publication')
    if s['status'] not in ('ready','publishing','published','finished') or s.get('export_sha256')!=sha:raise ValueError('Only a reviewed, unchanged export can be marked published')
    if read(project/'visual-review.json')['export_sha256']!=sha or read(project/'audio-review.json')['export_sha256']!=sha:raise ValueError('Export reviews are stale')
    receipt=read(p/'publication-receipt.json');prior=receipt[platform]
    if prior.get('status')=='published':
        if prior['url']!=url:raise ValueError('Already published on this platform; inspect for duplicate posts')
        return receipt
    if scheduled_for and prior.get('status')=='scheduled':
        if prior.get('url')==url and prior.get('scheduled_for')==scheduled_for:return receipt
        raise ValueError('Already scheduled on this platform; cancel or wait for the slot instead of uploading twice')
    saved=p/f'{platform}-publication-confirmation{Path(evidence).suffix.lower()}'
    if Path(evidence).resolve()!=saved.resolve():shutil.copy2(evidence,saved)
    if scheduled_for:
        # A private upload with status.publishAt exists on the platform but is not
        # public. Recording it as published would make the dashboard, the cadence
        # anchor and the duplicate guard all lie about the release.
        receipt[platform]={'status':'scheduled','url':url,'account':account,
                           'scheduled_for':scheduled_for,'export_sha256':sha,
                           'evidence':str(saved),
                           'verification':verification or 'Platform accepted a private upload with status.publishAt; it is not public yet.'}
        if delivery:receipt[platform]['delivery']=delivery
        write(p/'publication-receipt.json',receipt)
        return receipt
    receipt[platform]={'status':'published','url':url,'account':account,'verified_at':now(),'export_sha256':sha,'evidence':str(saved),'verification':verification or 'Agent attestation with saved platform confirmation; not an automated API assertion.'}
    if delivery:receipt[platform]['delivery']=delivery
    write(p/'publication-receipt.json',receipt)
    complete=all(receipt[x]['status']=='published' for x in ('youtube','instagram'))
    state(p,'published' if complete else 'publishing','Both platforms published.' if complete else 'One platform published. Resume only the unfinished destination.',export_sha256=sha)
    archive(p);return receipt

def close_episode(p):
    """Finish an episode that has no further destination left to publish.

    Schedule-only mode queues only the destinations the current request named.
    A YouTube-only release leaves the Instagram receipt 'not_published' on
    purpose, so `record_publish` can never reach 'published' and the lane would
    stay open forever. Closing keeps that decision explicit: at least one real
    platform confirmation must exist, and the detail names it.
    """
    status=read(p/'state.json')['status']
    if status not in ('ready','publishing'):
        raise ValueError('Only a ready or publishing episode can be finished (current status: '+status+')')
    if status=='publishing':
        receipt=read(p/'publication-receipt.json')
        live=[name for name in ('youtube','instagram')
              if (receipt.get(name) or {}).get('status')=='published']
        if not live:
            raise ValueError('No platform is published; record a real confirmation before closing the lane')
        state(p,'finished','Publication recorded on '+' and '.join(live)+'; no second destination is queued.')
    else:
        state(p,'finished','Export-only episode complete; no publication was claimed.')
    archive(p)
    return read(p/'state.json')

def migrate():
    original=ROOT/'outputs'/'published'/'2026-11-18-flirting'/'project';receipt=original/'publication-receipt.json'
    if not receipt.exists():return
    with lock('history'):
        h=history();ident='published-20261118-flirting'
        if any(x['id']==ident for x in h['episodes']):return
        plan=read(original/'edit-plan.json');sources=[];moments=[]
        for m in plan['moments']:
            raw=original/'assets'/f'{m["rank"]}-original.wav'
            sourcefile=ROOT/'outputs'/'published'/'2026-11-18-flirting'/'research'/m['source']/'source-av.mp4'
            sources.append({'id':m['source'],'url':m['source_url'],'creator':m['creator'],'sha256':digest(sourcefile) if sourcefile.exists() else None})
            moments.append({'rank':m['rank'],'name':m['name'],'source':m['source'],'event_key':'legacy:'+canonical(m['source_url'])})
        h['episodes'].append({'id':ident,'theme':'flirting','title':plan['title'],'status':'published','sources':sources,'moments':moments,'project':str(original),'receipt':str(receipt),'imported_at':now(),'historical_import':True,'note':'Actual published history, not a newly validated selection. No fabricated quality scores or grants.'});write(HISTORY,h)

def doctor():
    required=['models/kokoro-v1.0.onnx','models/voices-v1.0.bin','node_modules/.bin/hyperframes.cmd','node_modules/gsap/dist/gsap.min.js','runtime-bin/ffmpeg.exe','runtime-bin/ffprobe.exe']
    files={x:(ROOT/x).exists() for x in required};modules={x:importlib.util.find_spec(x) is not None for x in ('numpy','soundfile','kokoro_onnx','whisper','PIL','yt_dlp')}
    local_whisper=ROOT/'models'/'whisper'/'base.en.pt';existing=Path.home()/'.cache'/'whisper'/'base.en.pt'
    return {'ready':all(files.values()) and all(modules.values()) and (local_whisper.exists() or existing.exists()),'files':files,'modules':modules,'cached_whisper':local_whisper.exists() or existing.exists(),'free_project_GB':round(shutil.disk_usage(ROOT).free/1e9,2),'production_temp':str(ROOT/'.render-temp'),'ai_provider_required':False,'web_research_and_publishing':'Operated by the active AI agent using its own supported tools, not a background API connection.'}

def voice_test():
    from difflib import SequenceMatcher
    from voice_runtime import narrate
    from speech_evidence import transcribe
    from audio_quality import profile
    dest=ROOT/'diagnostics'/'runtime';dest.mkdir(parents=True,exist_ok=True)
    text='Number five. The unexpected moment starts now.'
    duration=narrate(text,dest/'narration.wav');heard=' '.join(s['text'] for s in transcribe(dest/'narration.wav',15))
    def words(value):
        value=value.lower()
        for a,b in {'1':'one','2':'two','3':'three','4':'four','5':'five'}.items():value=re.sub(r'\b'+a+r'\b',b,value)
        return re.sub(r'[^a-z ]','',value).split()
    score=SequenceMatcher(None,words(text),words(heard)).ratio();sound=profile(dest/'narration.wav')
    report={'passed':score>=.8 and sound['peak']<.9999,'voice':read(ROOT/'house-style.json')['voice'],'seconds':duration,'expected':text,'recognized':heard,'word_match':score,'sound':sound,'file':str(dest/'narration.wav'),'note':'Synthetic runtime diagnostic, not game footage or a publishable episode.'}
    write(dest/'voice-test.json',report)
    if not report['passed']:raise ValueError('Local narration diagnostic failed; see '+str(dest/'voice-test.json'))
    return report

def main():
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    if hasattr(sys.stderr,'reconfigure'):sys.stderr.reconfigure(encoding='utf-8')
    runtime_environment();migrate()
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='command',required=True)
    sub.add_parser('brief');sub.add_parser('doctor');sub.add_parser('voice-test');sub.add_parser('lanes');sub.add_parser('categories')
    n=sub.add_parser('new');n.add_argument('--theme');n.add_argument('--format');n.add_argument('--category');n.add_argument('--game');n.add_argument('--extra',action='store_true');n.add_argument('--park-reason')
    pk=sub.add_parser('park');pk.add_argument('lane');pk.add_argument('--reason',required=True)
    rs=sub.add_parser('resume');rs.add_argument('lane')
    fs=sub.add_parser('formats');fs.add_argument('--category');fs.add_argument('--format');fs.add_argument('--tree',action='store_true')
    for name in ('validate','build','preview','finish','narrate'):
        q=sub.add_parser(name);q.add_argument('episode')
    f=sub.add_parser('fetch');f.add_argument('episode');f.add_argument('--url',required=True);f.add_argument('--platform',choices=PLATFORMS,required=True);f.add_argument('--file');f.add_argument('--creator');f.add_argument('--section',help='START-END seconds; required for a source longer than 30 minutes');f.add_argument('--refresh',action='store_true')
    c=sub.add_parser('research');c.add_argument('episode');c.add_argument('--plan-only',action='store_true')
    batch=sub.add_parser('fetch-list');batch.add_argument('episode');batch.add_argument('--file',required=True)
    i=sub.add_parser('inspect');i.add_argument('episode');i.add_argument('--source',required=True);i.add_argument('--start',type=float,required=True);i.add_argument('--end',type=float,required=True)
    r=sub.add_parser('review');r.add_argument('episode');r.add_argument('--file',required=True)
    x=sub.add_parser('retire');x.add_argument('episode');x.add_argument('--reason',required=True)
    j=sub.add_parser('reject');j.add_argument('episode');j.add_argument('--rank',type=int,required=True,choices=(1,2,3,4,5));j.add_argument('--reason',required=True)
    u=sub.add_parser('record-publish');u.add_argument('episode');u.add_argument('--platform',choices=('youtube','instagram'),required=True);u.add_argument('--url',required=True);u.add_argument('--account',required=True);u.add_argument('--evidence',required=True);u.add_argument('--verified',action='store_true')
    a=parser.parse_args()
    try:
        if a.command=='brief':print(brief_text());return
        if a.command=='lanes':
            report=lanes.audit(ROOT);print(json.dumps(report,ensure_ascii=False,indent=2));return 1 if report['violations'] else 0
        if a.command=='doctor':print(json.dumps(doctor(),indent=2));return
        if a.command=='voice-test':print(json.dumps(voice_test(),indent=2));return
        if a.command=='formats':
            import formats as format_registry
            if a.format:
                print(json.dumps(format_registry.contract(a.format),indent=2));return
            if a.tree:
                print(json.dumps(format_registry.tree(),indent=2,ensure_ascii=False));return
            rows=format_registry.formats(category=a.category)
            print(json.dumps({'categories':format_registry.categories(),
                              'formats':[{key:value for key,value in row.items() if key!='_file'} for row in rows]},indent=2));return
        if a.command=='categories':
            import formats as format_registry
            print(json.dumps(format_registry.tree(),indent=2,ensure_ascii=False));return
        if a.command=='new':p=new(a.theme,a.extra,a.format,a.park_reason,a.category,a.game);print(brief_text(p));print('Handoff: '+str(p/'handoff.txt'));return
        if a.command=='park':
            result=lanes.park(lanes.find(ROOT,a.lane),a.reason);print(json.dumps(result,ensure_ascii=False,indent=2));return
        if a.command=='resume':
            result=lanes.resume(lanes.find(ROOT,a.lane));print(json.dumps(result,ensure_ascii=False,indent=2));return
        if a.command=='retire':
            try:p=folder(a.episode);result=retire(p,a.reason)
            except ValueError as exc:
                if 'Episode does not exist' not in str(exc):raise
                result=lanes.retire(lanes.find(ROOT,a.episode),a.reason)
            print(json.dumps(result,ensure_ascii=False,indent=2));return
        p=folder(a.episode)
        lanes.activate(p)
        if a.command in ('fetch','fetch-list','research','inspect','validate','build','review','narrate','reject') and read(p/'state.json')['status'] in ('publishing','published','finished'):raise ValueError('Episode is immutable after publication starts or export is finished.')
        if a.command=='reject':
            import rejections
            d=read(p/'episode.json');m=next((row for row in d['moments'] if row.get('rank')==a.rank),None)
            if not m:raise ValueError(f'No rank {a.rank} moment in this episode')
            s=next(row for row in d['sources'] if row['id']==m['source'])
            result=rejections.add(url=s.get('url'),sha256=s.get('sha256'),event_key=m.get('event_key'),reason=a.reason,source_id=s.get('id'),episode=d.get('id'))
            state(p,'needs_sources',f'Rank {a.rank} rejected: {a.reason}. Replace it with a different event; the episode stays unfinished until five strong visible happenings pass the gate.')
        elif a.command=='fetch':
            from media_tools import parse_section
            start,end=parse_section(getattr(a,'section',None))
            result=fetch(p,a.url,a.platform,a.file,a.creator,a.refresh,start,end)
        elif a.command=='fetch-list':
            results=[]
            for row in read(a.file):
                try:results.append({'url':row['url'],'ok':True,'source':fetch(p,row['url'],row['platform'],row.get('file'),row.get('creator'))})
                except Exception as exc:results.append({'url':row.get('url'),'ok':False,'error':str(exc)});print('Candidate acquisition failed: '+str(exc),flush=True)
                write(p/'acquisition-results.json',results)
            result=results
        elif a.command=='research':result=research(p,a.plan_only)
        elif a.command=='narrate':result=narrate_episode(p)
        elif a.command=='inspect':result=str(inspect(p,a.source,a.start,a.end))
        elif a.command=='validate':result=validate(p);write(p/'validation.json',result)
        elif a.command=='build':
            from contextlib import redirect_stdout
            class Tee:
                def __init__(self,*streams):self.streams=streams
                def write(self,text):
                    for stream in self.streams:stream.write(text);stream.flush()
                def flush(self):
                    for stream in self.streams:stream.flush()
            with (p/'build.log').open('a',encoding='utf-8') as out,redirect_stdout(Tee(sys.stdout,out)):
                result=str(build_episode(p))
        elif a.command=='review':review(p,a.file);result=read(p/'state.json')
        elif a.command=='preview':
            from editor import run
            result=run([ROOT/'node_modules/.bin/hyperframes.cmd','preview',p/'project','--background','--no-open'])
        elif a.command=='record-publish':result=record_publish(p,a.platform,a.url,a.account,a.evidence,a.verified)
        elif a.command=='finish':result=close_episode(p)
        print(json.dumps(result,ensure_ascii=False,indent=2))
    except Exception as exc:print('TOP5 NEEDS ATTENTION: '+str(exc),file=sys.stderr);return 1

if __name__=='__main__':sys.exit(main() or 0)
