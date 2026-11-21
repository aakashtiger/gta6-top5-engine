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

import style_reference
from workspace import ROOT
RUNS = ROOT/'outputs'/'top5'
HISTORY = ROOT/'data'/'top5-history.json'
CONFIG = ROOT/'top5'/'settings.json'
PLATFORMS = ('youtube','instagram','x','reddit','twitch')
ALLOWED_PROVENANCE = ('original_stream','creator_affiliated_highlight','original_gameplay')
COMPILATION = re.compile(r'\b(compilations?|montage|best\s+moments|funny\s+moments\s*#|fails?\s*#|reposts?|re-?uploads?|tiktok\s+compilation|streamer\s+reactions?)\b',re.I)
LEGACY_GTA = re.compile(r'\b(?:grand\s+theft\s+auto|gta)\s*(?:v|5)\b(?!\s*i)',re.I)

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

def check_source_policy(source,config,at=None,window=True):
    """Reject legacy GTA, third-party compilations and unverified game identity."""
    policy=config.get('source_policy',{})
    low,high=source_window(config);age=age_hours(source.get('published_at'),at)
    if window and age is not None and not low<=age<=high:
        raise ValueError(f'Source is outside the {low:g}–{high:g} hour primary-capture window: {source["id"]}')
    title=((source.get('metadata') or {}).get('title') or '')
    description=((source.get('metadata') or {}).get('description') or '')
    if policy.get('reject_legacy_gta',True) and (LEGACY_GTA.search(title) or LEGACY_GTA.search(description)) and not re.search(r'\b(?:gta\s*(?:vi|6)|grand theft auto\s*(?:vi|6))\b',title,re.I):
        raise ValueError('Legacy GTA footage (GTA V/5) cannot stand in for GTA 6: '+source['id'])
    if policy.get('reject_third_party_compilations',True) and is_compilation(title):
        raise ValueError('Third-party compilation/repost is not primary stream footage: '+source['id'])
    provenance=source.get('provenance') or {}
    if provenance.get('type') not in ALLOWED_PROVENANCE:
        raise ValueError('Resolve primary capture provenance (original stream, creator-affiliated highlight or original gameplay): '+source['id'])
    if not provenance.get('evidence'):
        raise ValueError('Record the provenance evidence: '+source['id'])
    verification=source.get('game_verification') or {}
    if policy.get('require_game_check','gta6_only')=='gta6_only':
        if verification.get('status')!='verified' or verification.get('game')!='GTA6' or not verification.get('evidence'):
            raise ValueError('Verify actual GTA 6 footage from the frames, not the upload title: '+source['id'])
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
    active=[q for q in entries() if read(q/'state.json')['status'] not in ('published','finished')]
    if p is None and active:p=active[-1]
    lines=['GTA 6 TOP 5 — CURRENT DISK STATE','Workspace: '+str(ROOT),'Accounts: '+c['youtube']['handle']+' / '+c['instagram']['handle'],
           'Source window: '+str(c.get('min_age_hours',3))+'–'+str(c.get('max_age_hours',24))+' hours, primary stream/gameplay captures only; no third-party compilations or GTA V.',
           'Content types: '+', '.join(c.get('content_types',['top5'])),'Next recommended theme: '+theme['id']+' / '+theme['title'],'Recent themes: '+', '.join(r['theme'] for r in rows[-8:])]
    for batch in sorted((ROOT/'outputs/clips').glob('*/batch.json')):
        batch_state=read(batch.parent/'state.json') if (batch.parent/'state.json').exists() else {}
        if batch_state.get('status')!='published':
            bd=read(batch);target=int(bd.get('target_count',5))
            lines+=['Active separate-clip batch: '+str(batch),'Batch request: '+bd['request'],'Batch progress: '+str(batch_state.get('completed_clips',0))+'/'+str(target)+' videos ready; '+str(batch_state.get('published_posts',0))+'/'+str(2*target)+' posts published. Resume this current batch before the older Top5 research request.']
    if p:
        s=read(p/'state.json');d=read(p/'episode.json')
        lines+=['Active episode: '+d['id'],'Episode theme: '+d['theme']+' / '+d['title'],'Manifest: '+str(p/'episode.json'),'State: '+s['status'],'Next action: '+s['detail'],
                'Selected clips: '+str(len(d.get('moments',[])))+'/5','Research record: '+str(p/'research.json')]
        if (p/'publication-receipt.json').exists():lines+=['Publication receipt: '+json.dumps(read(p/'publication-receipt.json'),ensure_ascii=False)]
    else:lines+=['No unfinished episode. Run top5.py new to prepare the next one.']
    return '\n'.join(lines)

def handoff(p):
    (p/'handoff.txt').write_text(brief_text(p)+'\n\n'+(ROOT/'top5'/'AI_START_HERE.txt').read_text(encoding='utf-8'),encoding='utf-8')

def new(theme_id=None,extra=False):
    with lock('queue'):
        active=[p for p in entries() if read(p/'state.json')['status'] not in ('published','finished')]
        if active and not extra:
            if theme_id and read(active[-1]/'episode.json')['theme']!=theme_id:raise ValueError('An unfinished episode already exists. Resume it, or use --extra to start the requested different theme.')
            p=active[-1];handoff(p);return p
        c=read(CONFIG);themes={t['id']:t for t in c['themes']}
        theme=themes.get(theme_id) if theme_id else next_theme(c,used_rows())
        if not theme:raise ValueError('Unknown theme: '+str(theme_id))
        ident=datetime.now(ZoneInfo(c['timezone'])).strftime('%Y%m%d-%H%M%S-%f')+'-'+theme['id'];p=RUNS/ident;p.mkdir(parents=True)
        write(p/'episode.json',{'version':1,'id':ident,'theme':theme['id'],'content_type':theme.get('content_type','top5'),'title':theme['title'],'theme_test':theme['test'],'created_at':now(),'sources':[],'moments':[]})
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
    theme=next(t for t in c['themes'] if t['id']==d['theme'])
    queries=theme.get('queries') or terms.get(d['theme']) or [d['title'].title()+' stream moment',d['title'].title()+' gameplay']
    q=quote_plus(queries[0]);result={
        'episode':d['id'],'theme':d['theme'],'editorial_test':d['theme_test'],'queries':queries,
        'window_hours':[low,high],
        'source_policy':{'primary_capture_only':True,
            'allowed_provenance':list(ALLOWED_PROVENANCE),
            'reject':['third-party compilations','reposts/re-uploads','GTA V/5 footage','leaks/concepts/generated footage','silent sources'],
            'require':['publication timestamp inside the window','measured views/likes/score','actual GTA 6 frame verification','inspected streamer face region for split framing']},
        'youtube':{'urls':['https://www.youtube.com/results?search_query='+quote_plus(t)+'&sp=CAI%3D' for t in queries],'instructions':'Bound the window by native upload date, then rank in-window results by measured views. Keep only 3–24 hour old primary stream/gameplay uploads with real counters. Reject compilation, fails, best-moments and reaction-roundup channels that reuse someone else\'s clips.'},
        'instagram':{'urls':['https://www.instagram.com/explore/tags/gta6/','https://www.instagram.com/explore/tags/gta6gameplay/','https://www.instagram.com/gtasixhub/','https://www.instagram.com/gtacommunity/','https://www.instagram.com/gta6.only/'],'instructions':'Inspect recent actual Reels from the streamer or an affiliated account. Reject static news screenshots, compilations and repost pages. Public browsing may require a signed-in session; record the real blocker.'},
        'reddit':{'urls':['https://www.reddit.com/r/'+s+'/new/' for s in ['GTA6','GTAVI','GTA6slightlymoderated','GTA6unmoderated']],'instructions':'Check original video, native posted time, score/comments; a story in comments is not footage evidence. Prefer the original streamer upload over a clip-farm repost.'},
        'x':{'urls':['https://x.com/search?q='+q+quote_plus(' filter:videos')+'&src=typed_query&f=live'],'instructions':'Start without min_faves: a fresh high-view post can have few likes. Inspect the real video, the native timestamp and the original source. Reject compilation accounts and silent uploads.'},
        'twitch':{'urls':['https://www.twitch.tv/directory/category/grand-theft-auto-vi','https://www.twitch.tv/directory/category/grand-theft-auto-vi?filter=clips&range=24hr'],'instructions':'Use a signed-in browser to read the Clips directory sorted by views within 24 hours. Record the actual clip URL, channel, created time, view count and the source stream. Twitch clip search has no anonymous collector; a blocked result must say so.'},
        'official':{'urls':['https://www.rockstargames.com/VI','https://www.rockstargames.com/newswire','https://www.youtube.com/@RockstarGames'],'instructions':'Verify characters/world facts here. Do not infer release dates or live features from the system clock.'},
        'known_rejections':['Third-party "GTA 6 FAILS/BEST MOMENTS #" compilations','Reposts of an already used stream or event','GTA V/5 footage labelled as GTA 6','Movie memes or concept/leak footage','Music/blurred menus with no intelligible punchline','Silent uploads','Undated search results'],
        'content_outputs':['top5: five distinct ranked primary-capture moments with a 3 second native-audio cold open',
                           'single_best: one continuous 45–90 second clip with a 12-word summary inside a 3 second cold open',
                           'five_things: the reference creator format, exactly five numbered things and a real gunshot cold open'],
        'note':'Search plan only. URLs are not evidence of visited pages or working connections.'}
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
    candidates=[r for r in all_leads if r['eligible_for_inspection']]
    held=[r for r in all_leads if not r['eligible_for_inspection']]
    write(p/'candidates.json',{'generated_at':now(),'candidates':candidates,'held_leads':held,'note':'Candidates pass freshness/counter/content-type prefilters only, not visual/editorial verification. Undated/stale/low-traction results are held. Fetch metadata to resolve missing dates, then inspect actual footage.'})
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

def fetch(p,url,platform,local=None,creator=None,refresh=False):
    from media_tools import bounded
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
        else:media=bounded('download',url,dest)
        if not media['has_audio']:raise ValueError('Source has no original audio; choose another source.')
        if min(media['width'],media['height'])<360:raise ValueError('Source resolution too low')
        timestamp=info.get('timestamp') or info.get('release_timestamp')
        item={'id':key,'url':url,'platform':platform,'creator':creator or info.get('uploader') or 'UNKNOWN — resolve original creator',**media,
              'sha256':digest(media['file']),'published_at':datetime.fromtimestamp(timestamp,timezone.utc).isoformat() if timestamp else None,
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

def validate(p,at=None):
    from moment_quality import evaluate as editorial
    from traction import evaluate as traction
    c=read(CONFIG);d=read(p/'episode.json');research=read(p/'research.json');at=at or datetime.now(timezone.utc)
    listicle=d.get('content_type')=='five_things'
    if len(d['moments'])!=5:raise ValueError('Exactly FIVE moments required. Keep this episode unfinished and continue research.')
    order=[1,2,3,4,5] if listicle else [5,4,3,2,1]
    if [m.get('rank') for m in d['moments']]!=order:raise ValueError('Moments must be ordered '+','.join(map(str,order)))
    if d['theme'] not in {t['id'] for t in c['themes']}:raise ValueError('Theme is not in the catalog')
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
        if not 0<=(at-checked).total_seconds()<=c['max_age_hours']*3600:raise ValueError('Research record needs refresh: '+platform)
    sources={s['id']:s for s in d['sources']};used=used_rows(d['id']);old_urls=set();old_hashes=set();old_events=set()
    for row in used:
        for s in row.get('sources',[]):
            if s.get('url'):old_urls.add(canonical(s['url']))
            if s.get('sha256'):old_hashes.add(s['sha256'])
        old_events.update(m.get('event_key') for m in row.get('moments',[]) if m.get('event_key'))
    seen_urls=set();seen_events=set();seen_hashes=set();creators={};duration=0
    for m in d['moments']:
        s=sources[m['source']];url=canonical(s['url']);key=m.get('event_key');file=Path(s['file'])
        actual_hash=digest(file)
        if actual_hash!=s.get('sha256'):raise ValueError('Source file changed; re-inspect it: '+s['id'])
        if url in seen_urls or url in old_urls or actual_hash in seen_hashes or actual_hash in old_hashes:raise ValueError('Source already used or selected under another URL')
        if not key or key in seen_events or key in old_events:raise ValueError('Missing or repeated real-event key')
        seen_urls.add(url);seen_events.add(key);seen_hashes.add(actual_hash)
        creator=(s.get('performer') or s['creator']).strip().lower()
        creators[creator]=creators.get(creator,0)+1
        subject=style_reference.clean_topic(d.get('single_subject')).lower()
        if subject:
            if creator!=subject:
                raise ValueError('This episode is limited to its recorded single subject: '+subject)
            if not d.get('single_subject_reason'):
                raise ValueError('Single-subject episodes must record why one performer fills the list')
        elif creators[creator]>c['max_same_creator']:raise ValueError('Too many clips from one creator/performer')
        if 'UNKNOWN' in s['creator']:raise ValueError('Resolve the creator before selecting')
        if s.get('content_type') not in ('gameplay','official','fan_made','generated'):raise ValueError('Verify whether the source is actual gameplay, official material or a fan-made/generated scene')
        if not s.get('has_audio') or not probe(file)['has_audio']:raise ValueError('Missing original audio')
        pub=s.get('published_at')
        override=s.get('selection_override') or {}
        override_ok=override.get('requested_by')=='user' and bool(override.get('instruction'))
        if not override_ok and not pub:raise ValueError('Source needs fresh dated traction evidence: a real publication timestamp inside the 3–24 hour window')
        check_source_policy(s,c,at,window=not override_ok)
        activity=traction({'platform':s['platform'],'published_at':pub,'metrics':s.get('metrics',{})},s.get('metric_history',[]),read(ROOT/'top5'/'research-settings.json').get('traction'),at=at)
        if not override_ok and not activity['eligible']:raise ValueError('Source needs fresh dated traction evidence: '+s['id'])
        if s.get('reuse_basis',{}).get('type') in (None,'unknown') or not s.get('reuse_basis',{}).get('reference'):raise ValueError('Record the real reuse/editorial basis without inventing a grant')
        rating=editorial(m)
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
        if not m.get('narration') or len(m['narration'].split())>15:raise ValueError('Use a short, clear narrator line, at most 15 words')
        numeral={5:'five',4:'four',3:'three',2:'two',1:'one'}[m['rank']]
        lead=r'^(?:number\s+)?(?:'+numeral+'|'+str(m['rank'])+r')\b'
        if listicle:
            lead=r'^(?:and\s+)?(?:the\s+)?(?:number\s+)?(?:'+numeral+'|'+str(m['rank'])+r'|first|second|third|fourth|fifth)\b'
        if not re.match(lead,m['narration'],re.I):raise ValueError('Narration numeral does not match rank')
        if listicle:
            low_item,high_item=c.get('listicle_item_seconds',[8,18])
            if not low_item<=length<=high_item:raise ValueError(f'Listicle items run {low_item}–{high_item} seconds: '+m['name'])
        if not 0<=m.get('focus',50)<=100:raise ValueError('Invalid crop focus')
        if m.get('framing','cover') not in ('cover','contain'):raise ValueError('Invalid framing')
        streamer=bool(s.get('streamer'))
        if streamer:
            if not m.get('face_crop'):raise ValueError('Streamer clips need an inspected facecam region for the split layout: '+m['name'])
            face=m['face_crop']
            if len(face)!=4 or any(not isinstance(x,int) for x in face):raise ValueError('face_crop must contain four integer pixel values: '+m['name'])
            x,y,w,h=face
            if x<0 or y<0 or w<120 or h<80 or x+w>s['width'] or y+h>s['height']:raise ValueError('face_crop is invalid or outside the source frame: '+m['name'])
            if m.get('layout','split')!='split':raise ValueError('Streamer clips must use the top/bottom split layout: '+m['name'])
        else:
            if m.get('layout','full')!='full':raise ValueError('Gameplay-only clips keep full-frame framing: '+m['name'])
        if s.get('content_type') in ('fan_made','generated'):
            if d['theme']!='fan-memes' and not override_ok:raise ValueError('Fan-made footage cannot stand in for gameplay')
            if 'FAN-MADE' not in m.get('content_label','').upper():raise ValueError('Fan-made scene needs persistent visible label')
    total=duration
    if listicle:
        config=composition_config(d,'each_moment')
        cold=config['cold_open'];hook=sum(b-a for a,b in cold['cuts'])
        hook_source=sources.get(cold['source'])
        if not hook_source:raise ValueError('Listicle cold open must use an inspected source in this episode')
        if hook_source.get('content_type') not in ('gameplay','official'):raise ValueError('Listicle gunshot hook must be real gameplay, not fan-made or generated footage')
        if any(not 0<=a<b<=hook_source['duration']+.1 for a,b in cold['cuts']):raise ValueError('Listicle cold-open cut falls outside its source')
        total=duration+hook
        low,high=c.get('listicle_seconds',[58,75])
        if not low<=total<=high:raise ValueError(f'Listicle must run {low}–{high} seconds including the hook; this edit is {total:.1f}s')
    else:
        # The rendered video includes the cold open, so the ceiling applies to
        # the whole export rather than to the ranked segments alone.
        hook=sum(b-a for a,b in episode_opening(d,'each_moment')['cold_open']['cuts'])
        total=duration+hook
        if not 15<=duration:raise ValueError('Total duration must be at least 15 seconds of ranked clips')
        if total>c['max_seconds']:raise ValueError(f'Total duration including the {hook:.1f}s cold open must stay under {c["max_seconds"]} seconds; this edit is {total:.1f}s')
    return {'passed':True,'moments':5,'duration':round(total,3),'sources':len(seen_urls),'theme':d['theme'],'content_type':d.get('content_type','top5')}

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
    listicle=d.get('content_type')=='five_things'
    intro=d.get('caption_hook') or ((d.get('listicle') or {}).get('opening_line') if listicle else f'Top 5 {d["title"].title()}.')
    tags=d.get('hashtags',['#GTA6','#GTAVI','#GamingClips'])
    footer='\n\nSynthetic narration. Fan edit; not affiliated with Rockstar Games.\n'+' '.join(tags)
    yt=intro+label+'\n\nOriginal sources and credits:\n'+'\n\n'.join(credits)+footer
    insta=intro+label+'\n\nSources (original platforms):\n'+'\n\n'.join(ig)+footer
    if len(insta)>2200:raise ValueError('Instagram caption exceeds 2,200 characters; shorten the caption hook/credit labels')
    (p/'project'/'youtube-description.txt').write_text(yt,encoding='utf-8');(p/'project'/'instagram-caption.txt').write_text(insta,encoding='utf-8')
    default_title=d['title'].title() if listicle else f'Top 5 {d["title"].title()}'
    write(p/'project'/'publish-metadata.json',{'title':d.get('publish_title',default_title),'youtube':read(CONFIG)['youtube'],'instagram':read(CONFIG)['instagram'],'audience':'not_made_for_kids','ai_disclosure':'Synthetic narration; disclose generated scenes truthfully.','published':False})

def final_frames(p):
    from PIL import Image,ImageDraw
    project=p/'project';plan=read(project/'edit-plan.json');sheet=Image.new('RGB',(1080,410),'#111');draw=ImageDraw.Draw(sheet)
    moments=[m for m in plan['moments'] if not m.get('cold_open')]
    for i,m in enumerate(moments):
        a,b=m['payoff_window'];t=m['timeline_start']+(a+b)/2;frame=project/f'final-rank-{m["rank"]}.jpg'
        invoke([ROOT/'runtime-bin/ffmpeg.exe','-y','-v','error','-ss',t,'-i',project/'short.mp4','-frames:v','1','-vf','scale=216:384',frame])
        sheet.paste(Image.open(frame),(i*216,0));draw.text((i*216+5,389),f'Rank {m["rank"]} / {t:.2f}s',fill='white')
    sheet.save(project/'final-frames.jpg')

def episode_opening(d,mode='each_moment'):
    """Three-second native-audio cold open plus the creator's heading format.

    The best-ranked moment donates its real payoff as the opening banger, with
    original sound at full level, while the narrator says "Top 5 GTA 6 X
    moments." inside those three seconds. Only the topic word is red.
    """
    # A spoken alias keeps the title line inside three seconds without changing
    # the on-screen keyword, e.g. heading ISHOWSPEED but "Top 5 GTA 6 Speed moments."
    topic=style_reference.clean_topic(d.get('opening_topic') or style_reference.topic_from_title(d['title']))
    best=min(d['moments'],key=lambda m:m.get('rank',5))
    window=style_reference.cold_open_window(best,style_reference.OPENING_SECONDS)
    cold={'source':best['source'],'cuts':[window],
          'narration':style_reference.opening_line(topic.lower()),'narration_offset':.06,
          'focus':best.get('focus',50),'framing':best.get('framing','cover')}
    for key in ('layout','crop','face_crop'):
        if best.get(key) is not None:cold[key]=best[key]
    return {'cold_open':cold,'narration_mode':mode,
            'heading':{'prefix':'TOP 5 GTA 6','keyword':topic.upper(),'suffix':'MOMENTS'}}

def listicle_opening(d,mode='each_moment'):
    """Reference-creator format: gunshot hook, then five numbered things.

    The reference shows a real firearm discharge at 0.6-1.2 s in five of six
    videos and cuts away in about a second. We only reproduce that when the
    episode records the actual footage and what was observed in it; a fabricated
    muzzle flash or a stock gunshot sound is never substituted.
    """
    spec=d.get('listicle') or {}
    cold_spec=spec.get('cold_open') or {}
    narration=spec.get('opening_line') or ''
    style_reference.check_listicle_intro(narration)
    if cold_spec.get('gunshot') is not True or not str(cold_spec.get('observation') or '').strip():
        raise ValueError('Listicle cold open needs recorded evidence of a real firearm discharge; never fabricate a gunshot')
    cuts=cold_spec.get('cuts')
    if not cuts or any(len(cut)!=2 for cut in cuts):raise ValueError('Listicle cold open needs exact source cuts')
    span=sum(b-a for a,b in cuts)
    if not style_reference.OPENING_MIN_SECONDS<=span<=style_reference.OPENING_SECONDS+.2:
        raise ValueError(f'Listicle gunshot cold open must run {style_reference.OPENING_MIN_SECONDS:.0f}–3 seconds')
    cold={'source':cold_spec['source'],'cuts':cuts,'narration':narration,'narration_offset':.06,
          'focus':cold_spec.get('focus',50),'framing':cold_spec.get('framing','cover')}
    for key in ('layout','crop','face_crop'):
        if cold_spec.get(key) is not None:cold[key]=cold_spec[key]
    return {'cold_open':cold,'narration_mode':mode,'format':'listicle'}

def composition_config(d,mode='each_moment'):
    return listicle_opening(d,mode) if d.get('content_type')=='five_things' else episode_opening(d,mode)

def compose(project,d,config):
    from composition import build,build_listicle
    sources={s['id']:s for s in d['sources']}
    if d.get('content_type')=='five_things':return build_listicle(project,d['moments'],sources,config=config,title=d['title'])
    return build(project,d['moments'],sources,config=config,title=d['title'])

def build_episode(p):
    if read(p/'state.json')['status'] in ('published','publishing','finished'):raise ValueError('This episode is immutable; start a new one.')
    with lock('production'):
        try:
            saved=read(p/'state.json');video=p/'project'/'short.mp4';audio=p/'project'/'audio-review.json'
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
                a,b=m['payoff_window'];n=m['narration_offset'];end=n+m['narration_duration']
                if max(a,n)<min(b,end):raise ValueError('Narration covers the original payoff: '+m['name']+'; adjust narration_offset or shorten voice.')
            captions(p,d);render(ROOT,project)
            state(p,'checking_audio','Reviewing the final mixed soundtrack; this is machine hearing, not a direct-listening claim.')
            output=invoke([sys.executable,ROOT/'app'/'audit_audio.py',project]);(project/'audio-audit.log').write_text(output,encoding='utf-8')
            final_frames(p);sha=digest(project/'short.mp4')
            if digest(p/'episode.json')!=input_hash:raise ValueError('Episode changed during render; rebuild the updated inputs before review.')
            if any(digest(sources[m['source']]['file'])!=sources[m['source']]['sha256'] for m in d['moments']):raise ValueError('A selected source changed during rendering; re-inspect and rebuild.')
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
    if {s.get('rank') for s in scenes}!={1,2,3,4,5} or len(scenes)!=5 or any(not s.get('observation') for s in scenes):raise ValueError('Observe all five scenes; record actual observations')
    write(project/'visual-review.json',r);state(p,'ready','Checked export ready. Publish only if requested; otherwise finish the export-only episode.',export_sha256=sha)

def archive(p):
    d=read(p/'episode.json');row={**d,'status':read(p/'state.json')['status'],'archived_at':now(),'project':str(p/'project')}
    selected={m['source'] for m in d['moments']};row['sources']=[s for s in d['sources'] if s['id'] in selected]
    with lock('history'):
        h=history();h['episodes']=[x for x in h['episodes'] if x['id']!=d['id']]+[row];write(HISTORY,h)

def record_publish(p,platform,url,account,evidence,verified,verification=None,delivery=None):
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
    if s['status'] not in ('ready','publishing','published') or s.get('export_sha256')!=sha:raise ValueError('Only a reviewed, unchanged export can be marked published')
    if read(project/'visual-review.json')['export_sha256']!=sha or read(project/'audio-review.json')['export_sha256']!=sha:raise ValueError('Export reviews are stale')
    receipt=read(p/'publication-receipt.json');prior=receipt[platform]
    if prior.get('status')=='published':
        if prior['url']!=url:raise ValueError('Already published on this platform; inspect for duplicate posts')
        return receipt
    saved=p/f'{platform}-publication-confirmation{Path(evidence).suffix.lower()}'
    if Path(evidence).resolve()!=saved.resolve():shutil.copy2(evidence,saved)
    receipt[platform]={'status':'published','url':url,'account':account,'verified_at':now(),'export_sha256':sha,'evidence':str(saved),'verification':verification or 'Agent attestation with saved platform confirmation; not an automated API assertion.'}
    if delivery:receipt[platform]['delivery']=delivery
    write(p/'publication-receipt.json',receipt)
    complete=all(receipt[x]['status']=='published' for x in ('youtube','instagram'))
    state(p,'published' if complete else 'publishing','Both platforms published.' if complete else 'One platform published. Resume only the unfinished destination.',export_sha256=sha)
    archive(p);return receipt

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
    sub.add_parser('brief');sub.add_parser('doctor');sub.add_parser('voice-test')
    n=sub.add_parser('new');n.add_argument('--theme');n.add_argument('--extra',action='store_true')
    for name in ('validate','build','preview','finish','narrate'):
        q=sub.add_parser(name);q.add_argument('episode')
    f=sub.add_parser('fetch');f.add_argument('episode');f.add_argument('--url',required=True);f.add_argument('--platform',choices=PLATFORMS,required=True);f.add_argument('--file');f.add_argument('--creator');f.add_argument('--refresh',action='store_true')
    c=sub.add_parser('research');c.add_argument('episode');c.add_argument('--plan-only',action='store_true')
    batch=sub.add_parser('fetch-list');batch.add_argument('episode');batch.add_argument('--file',required=True)
    i=sub.add_parser('inspect');i.add_argument('episode');i.add_argument('--source',required=True);i.add_argument('--start',type=float,required=True);i.add_argument('--end',type=float,required=True)
    r=sub.add_parser('review');r.add_argument('episode');r.add_argument('--file',required=True)
    u=sub.add_parser('record-publish');u.add_argument('episode');u.add_argument('--platform',choices=('youtube','instagram'),required=True);u.add_argument('--url',required=True);u.add_argument('--account',required=True);u.add_argument('--evidence',required=True);u.add_argument('--verified',action='store_true')
    a=parser.parse_args()
    try:
        if a.command=='brief':print(brief_text());return
        if a.command=='doctor':print(json.dumps(doctor(),indent=2));return
        if a.command=='voice-test':print(json.dumps(voice_test(),indent=2));return
        if a.command=='new':p=new(a.theme,a.extra);print(brief_text(p));print('Handoff: '+str(p/'handoff.txt'));return
        p=folder(a.episode)
        if a.command in ('fetch','fetch-list','research','inspect','validate','build','review','narrate') and read(p/'state.json')['status'] in ('publishing','published','finished'):raise ValueError('Episode is immutable after publication starts or export is finished.')
        if a.command=='fetch':result=fetch(p,a.url,a.platform,a.file,a.creator,a.refresh)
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
        elif a.command=='finish':
            if read(p/'state.json')['status']!='ready':raise ValueError('Only ready export-only episodes can be finished')
            state(p,'finished','Export-only episode complete; no publication was claimed.');archive(p);result=read(p/'state.json')
        print(json.dumps(result,ensure_ascii=False,indent=2))
    except Exception as exc:print('TOP5 NEEDS ATTENTION: '+str(exc),file=sys.stderr);return 1

if __name__=='__main__':sys.exit(main() or 0)
