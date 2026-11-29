"""Reusable batches of five separate, narrated stream-event videos."""
import argparse,json,sys,re
from pathlib import Path
from top5_engine import ROOT,read,write,now,digest,runtime_environment,probe,lock,history,check_source_policy,framing_policy
from editor import render,run,preview as render_preview
import style_reference
import critic, failures, formats as format_registry

RUNS=ROOT/'outputs/clips'

def historical_events(rows,batch_id):
    return {m.get('event_key') for row in rows if row.get('clip_batch')!=batch_id for m in row.get('moments',[])}

def folder(ident):
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,90}',ident):raise ValueError('Invalid batch ID')
    p=RUNS/ident
    if not (p/'batch.json').is_file():raise ValueError('Batch does not exist')
    return p

def clip_folder(p,clip):
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,70}',clip):raise ValueError('Invalid clip ID')
    return p/'videos'/clip

def _discovered(url):
    """When the findings ledger first saw this URL; freshness is anchored there."""
    import discovery
    try:return discovery.discovered_at(url) or now()
    except Exception:return now()

def new_batch(ident,request,publish=False,target=5,park_reason=None):
    p=RUNS/ident
    if (p/'batch.json').exists():return str(p)
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,90}',ident):raise ValueError('Invalid batch ID')
    if not request:raise ValueError('Save the current user request')
    if target not in (1,5):raise ValueError('Use one standalone best clip or a five-clip batch')
    import lanes
    report=lanes.audit(ROOT)
    stale=[row for row in report['violations'] if row.startswith('Lane parked')]
    if stale:raise ValueError('; '.join(stale)+'. Resume it, retire it, or finish it before opening another lane.')
    if report['open']:
        if not park_reason:
            raise ValueError('A lane is already open: '+', '.join(row['id'] for row in report['open'])+'. Finish it, or pass --park-reason "why this lane waits" to park it visibly first.')
        for row in report['open']:lanes.park(row['path'],park_reason)
    mode='single_best' if target==1 else 'single_clip_batch'
    write(p/'batch.json',{'version':1,'id':ident,'mode':mode,'target_count':target,'request':request,'created_at':now(),'publication_authorization':{'requested_by':'user','scope':request} if publish else {},'sources':[],'clips':[]})
    write(p/'state.json',{'status':'researching','target_clips':target,'target_posts':2*target if publish else 0,'next_action':'Inspect the actual original stream/gameplay footage and select '+(('the single strongest 30–60 second complete event') if target==1 else 'five distinct 30–60 second events')+'.'});return str(p)

def add_source(p,url,platform,creator=None,start=None,end=None):
    """Download one primary capture at up to the 1080p house ceiling.

    A source longer than 30 minutes is refused whole; pass start/end to bring in
    only the bounded window that will actually be inspected.
    """
    from media_tools import bounded,guard_window
    import hashlib
    from top5_engine import canonical, PLATFORMS
    if platform not in PLATFORMS:raise ValueError('Unknown platform')
    d=read(p/'batch.json');key=hashlib.sha256(canonical(url).encode()).hexdigest()[:16]
    dest=p/'sources'/key;dest.mkdir(parents=True,exist_ok=True);receipt=dest/'source.json'
    item=read(receipt) if receipt.exists() else None
    if item and (not Path(item['file']).is_file() or digest(item['file'])!=item.get('sha256')):item=None
    if item is None:
        info=bounded('metadata',url)
        guard_window(info.get('duration'),start,end)
        media=bounded('download',url,dest,start,end)
        if not media['has_audio']:raise ValueError('Source has no original audio; choose another source.')
        if min(media['width'],media['height'])<360:raise ValueError('Source resolution too low')
        import datetime as _dt
        stamp=info.get('timestamp') or info.get('release_timestamp')
        item={'id':key,'url':url,'platform':platform,
              'creator':creator or info.get('uploader') or 'UNKNOWN — resolve original creator',**media,
              'sha256':digest(media['file']),
              'published_at':_dt.datetime.fromtimestamp(stamp,_dt.timezone.utc).isoformat() if stamp else None,
              'section':({'start':float(start),'end':float(end)} if start is not None and end is not None else None),
              'discovered_at':_discovered(url),
              'metadata':info,
              'metrics':{'views':info.get('view_count'),'likes':info.get('like_count'),
                         'comments':info.get('comment_count'),'observed_at':now(),'source':'yt-dlp'},
              'provenance':{'type':'unknown','evidence':''},
              'game_verification':{'status':'unverified','game':'','evidence':''},
              'reuse_basis':{'type':'unknown','reference':''},'content_type':'unverified'}
        write(receipt,item)
    d['sources']=[s for s in d.get('sources',[]) if s['id']!=key]+[item]
    write(p/'batch.json',d)
    return item

def inspect_source(p,source_id):
    import cv2,numpy as np
    from speech_evidence import transcribe
    d=read(p/'batch.json');s=next(s for s in d['sources'] if s['id']==source_id);dest=p/'source-evidence'/source_id;dest.mkdir(parents=True,exist_ok=True)
    if s['duration']>180:raise ValueError('Use a bounded source excerpt of at most three minutes')
    cap=cv2.VideoCapture(s['file']);sheet=np.zeros((720,1280,3),np.uint8)
    for i,t in enumerate(np.linspace(.1,s['duration']-.2,16)):
        cap.set(cv2.CAP_PROP_POS_MSEC,float(t*1000));ok,frame=cap.read()
        if not ok:raise ValueError('Cannot decode source inspection frame')
        thumb=cv2.resize(frame,(320,180));cv2.putText(thumb,f'{t:.1f}s',(8,172),cv2.FONT_HERSHEY_SIMPLEX,.5,(0,255,255),1);sheet[i//4*180:(i//4+1)*180,i%4*320:(i%4+1)*320]=thumb
    cap.release();cv2.imwrite(str(dest/'frames.jpg'),sheet)
    write(dest/'speech.json',transcribe(s['file'],180));write(dest/'inspection.json',{'source':source_id,'source_sha256':digest(s['file']),'start':0,'end':s['duration'],'generated_at':now(),'note':'Source excerpt reviewed; no claim of watching the entire day-long VOD.'});return str(dest)

def status(p):
    d=read(p/'batch.json');rows=[];target=int(d.get('target_count',5))
    for c in d.get('clips',[]):
        q=clip_folder(p,c['id']);s=read(q/'state.json') if (q/'state.json').exists() else {'status':'needs_build'}
        receipt=read(q/'publication-receipt.json') if (q/'publication-receipt.json').exists() else {}
        rows.append({'id':c['id'],'title':c['title'],'status':s['status'],'platforms':receipt})
    published=sum(x.get('status')=='published' for r in rows for x in r['platforms'].values() if isinstance(x,dict))
    delivered=sum(x.get('status') in ('published','scheduled') for r in rows for x in r['platforms'].values() if isinstance(x,dict))
    result={'batch':d['id'],'mode':d.get('mode','single_clip_batch'),'target_clips':target,'selected_clips':len(d.get('clips',[])),'published_posts':published,'delivered_posts':delivered,'target_posts':2*target,'clips':rows}
    write(p/'progress.json',result)
    state=read(p/'state.json') if (p/'state.json').exists() else {}
    state.update(completed_clips=sum(r['status'] in ('ready','publishing','published') for r in rows),published_posts=delivered,updated_at=now())
    # A scheduled upload needs no further agent action. Counting only "published"
    # left a finished schedule-only lane sitting at in_progress forever, which in
    # turn made the brief tell the controller to resume work that was already done.
    complete=bool(rows) and len(rows)==target and all(
        any(x.get('status') in ('published','scheduled') for x in r['platforms'].values() if isinstance(x,dict))
        for r in rows)
    if complete:
        all_public=all(x.get('status')=='published' for r in rows for x in r['platforms'].values() if isinstance(x,dict) and x.get('status') in ('published','scheduled'))
        state.update(status='published' if all_public else 'scheduled',
                     next_action='All requested videos published.' if all_public else 'All requested videos are uploaded and scheduled; the platform owns the release time.')
    elif rows:state.update(status='in_progress',next_action='Resume unfinished video builds/reviews/publications from progress.json; keep all requested outputs visible.')
    write(p/'state.json',state);return result

def validate(p,clip_id=None):
    d=read(p/'batch.json');config=read(ROOT/'top5'/'settings.json')
    mode=d.get('mode','single_clip_batch');expected=1 if mode=='single_best' else 5
    if mode not in ('single_clip_batch','single_best'):raise ValueError('Unknown clip mode')
    if int(d.get('target_count',expected))!=expected:raise ValueError('Mode and target count disagree')
    clips=d.get('clips',[])
    low,high=config.get('single_clip_seconds',[10,30])
    if len(clips)!=expected:raise ValueError((f'Select exactly one best moment of {low:g}–{high:g} seconds' if expected==1 else 'Select exactly five distinct events')+'; unfinished work remains visible')
    if len({c['id'] for c in clips})!=expected or len({c['event_key'] for c in clips})!=expected:raise ValueError('Batch IDs/events must be distinct')
    prior=historical_events(history()['episodes'],d['id'])
    sources={s['id']:s for s in d.get('sources',[])}
    payoff_reports=[]
    critic_reports=[]
    duration_notes=[]
    contract=format_registry.contract('gaming-standalone')
    for c in clips:
        s=sources[c['source']]
        if c['event_key'] in prior:raise ValueError('Event was already published: '+c['id'])
        if digest(s['file'])!=s['sha256']:raise ValueError('Source changed: '+s['id'])
        info=probe(Path(s['file']))
        if not info.get('has_audio') or not s.get('has_audio'):raise ValueError('Native audio required')
        verification=s.get('game_verification',{})
        import games
        expected_game=games.canonical(s.get('game') or d.get('game') or games.default())
        if verification.get('status')!='verified' or not games.accepts(expected_game,verification.get('game')) or not verification.get('evidence'):raise ValueError(f'Verify actual {games.label(expected_game)} footage, not the upload title')
        override=s.get('selection_override') or {}
        override_ok=override.get('requested_by')=='user' and bool(override.get('instruction'))
        if not override_ok and not s.get('published_at'):raise ValueError('Source needs a real publication timestamp inside the 3–24 hour window: '+s['id'])
        check_source_policy(s,config,window=not override_ok,game=expected_game)
        if not s.get('reuse_basis',{}).get('reference'):raise ValueError('Record actual editorial reuse basis; no invented permission')
        e=Path(c['inspection']);inspection=read(e/'inspection.json')
        if inspection.get('source_sha256')!=s['sha256'] or not (e/'frames.jpg').exists() or not (e/'speech.json').exists():raise ValueError('Inspection evidence missing/stale')
        cuts=c.get('cuts') or [[c['start'],c['end']]]
        if any(not 0<=a<b<=s['duration']+.05 for a,b in cuts):raise ValueError('Invalid source trim')
        length=sum(b-a for a,b in cuts)
        hook=style_reference.cold_open_window({**c,'rank':1},style_reference.OPENING_SECONDS)
        hook_seconds=hook[1]-hook[0]
        total=length+hook_seconds
        if not low<=total<=high:
            duration_notes.append(f'Standalone clip runs {total:.1f}s; the guide is {low}–{high}s including its cold open')
        native=bool(c.get('native_only'))
        if native:
            from audio_quality import profile
            window=profile(s['file'],cuts[0][0],cuts[-1][1])
            if not window.get('passed'):raise ValueError('Native-only clip needs an audible source: '+s['id'])
        elif not c.get('narration','').strip() or len(c['narration'].split())>12:
            raise ValueError('Opening summary must be 12 words or fewer so it lands inside the 3 second hook; the voice usually needs 6–8')
        a,b=c['payoff_window']
        if not 0<=a<b<=length:raise ValueError('Define payoff relative to edited clip')
        if not c.get('visual_observation') or not c.get('setup') or not c.get('payoff'):raise ValueError('Record actual observed setup and consequence')
        framing_policy(c,s)
        from payoff_audit import audit_moment
        payoff_reports.append(audit_moment(c,s,single=expected==1))
        verdict=critic.review_clip(c,s,contract=contract,total=total,stage='preflight',taken_events=prior)
        critic_reports.append(verdict)
        critic.require(verdict,gate='validate',subject=c.get('id'))
    for i,a in enumerate(clips):
        for b in clips[i+1:]:
            if a['source']==b['source'] and max(a['start'],b['start'])<min(a['end'],b['end']):raise ValueError('Separate videos cannot reuse the same source event/window')
    return {'passed':True,'mode':mode,'clips':expected,'selected':clip_id or 'all','duration_notes':duration_notes,'payoff_audit':payoff_reports,'critic':critic_reports}

def manifest_hash(p,c):
    import hashlib
    d=read(p/'batch.json');s=next(s for s in d['sources'] if s['id']==c['source'])
    return hashlib.sha256(json.dumps({'clip':c,'source':s,'style':read(ROOT/'house-style.json')},sort_keys=True).encode()).hexdigest()

def standalone_config(c):
    """Hook-first config shared by the CLI build and the style preview."""
    hook=style_reference.cold_open_window({**c,'rank':1},style_reference.OPENING_SECONDS)
    cold={'source':c['source'],'cuts':[hook],'narration':c.get('narration',''),'narration_offset':c.get('cold_open_offset',.06),
          'focus':c.get('focus',50),'framing':c.get('framing','cover')}
    for key in ('layout','crop','face_crop','focus_override','auto_center'):
        if c.get(key) is not None:cold[key]=c[key]
    mode='source_only' if c.get('native_only') else 'opening_only'
    return {'brand_kicker':'GTA 6','narration_mode':mode,'cold_open':cold}

def build(p,clip_id,preview=False):
    validate(p,clip_id);d=read(p/'batch.json');c=next(c for c in d['clips'] if c['id']==clip_id);s=next(s for s in d['sources'] if s['id']==c['source']);q=clip_folder(p,clip_id);project=q/'project';q.mkdir(parents=True,exist_ok=True)
    prior=read(q/'state.json') if (q/'state.json').exists() else {}
    if prior.get('status') in ('published','publishing'):raise ValueError('Published video is immutable')
    inputs=manifest_hash(p,c)
    if prior.get('status')=='needs_attention':
        prior=failures.reset_for_inputs(prior,'clip',inputs);write(q/'state.json',prior)
        if not failures.allow_retry(prior,'clip',subject=clip_id):
            raise ValueError('Clip retry budget is spent; change the source window, crop or script instead of retrying the same edit')
        prior=failures.record_retry(prior,'clip');write(q/'state.json',prior)
    write(q/'state.json',{'status':'building','updated_at':now(),'input_sha256':inputs})
    if not (q/'publication-receipt.json').exists():write(q/'publication-receipt.json',{x:{'status':'not_published'} for x in ('youtube','instagram')})
    try:
        from composition import build_single
        m={**c,'rank':1,'name':c['title'],'focus':c.get('focus',50),'framing':c.get('framing','cover'),'narration_offset':.06}
        build_single(project,m,s,config=standalone_config(c),title=c['title'])
        plan=read(project/'edit-plan.json')
        opener=plan['moments'][0]
        if opener.get('cold_open') and opener['narration_offset']+opener['narration_duration']>opener['duration']+.05:
            raise ValueError('Opening summary does not land inside the cold open; shorten it')
        voice=plan['moments'][-1];a,b=c['payoff_window'];start=voice['narration_offset'];end=start+voice['narration_duration']
        if voice.get('narration_present') and max(a,start)<min(b,end):raise ValueError('Narration overlaps native payoff; shorten words or retain setup')
        low,high=read(ROOT/'top5'/'settings.json').get('single_clip_seconds',[10,30])
        if not low<=plan['duration']<=high:
            write(project/'duration-note.json',{'seconds':plan['duration'],'guide':[low,high],
                  'note':'Standalone duration is a guide; the clip was kept whole because the full event is the content.'})
        tags='#GTA6 #GamingClips'
        performer=re.sub(r'[^A-Za-z0-9]','',(s.get('performer') or s['creator']).split('/')[0])
        if performer:tags='#GTA6 #'+performer+' #GamingClips'
        text=c['caption']+'\n\nSource: '+s['creator']+'\n'+s['url']+'\nSource window: '+', '.join(f'{a:.1f}–{b:.1f}s' for a,b in (c.get('cuts') or [[c['start'],c['end']]]))
        if s.get('original_stream_url'):text+='\nOriginal stream: '+s['original_stream_url']
        if c.get('native_only'):
            text+='\n\nUnedited stream highlight with original stream audio. Fan edit; not affiliated with Rockstar Games.\n'+tags
        else:
            text+='\n\nEdited stream highlight with synthetic narration and original stream audio. Fan edit; not affiliated with Rockstar Games.\n'+tags
        (project/'youtube-description.txt').write_text(text+' #Shorts',encoding='utf-8');(project/'instagram-caption.txt').write_text(text+' #GamingReels',encoding='utf-8')
        write(project/'publish-metadata.json',{'title':c['publish_title'],'youtube_account':'@AAKASHTIGER','instagram_account':'aakashtiger10','audience':'not_made_for_kids'})
        if inputs!=manifest_hash(p,c):raise ValueError('Inputs changed during rendering')
        if preview:
            render_preview(ROOT,project)
            write(q/'state.json',{'status':'needs_preview_review','updated_at':now(),'input_sha256':inputs,'preview_sha256':digest(project/'preview.mp4')})
            status(p);return str(project/'preview.mp4')
        render(ROOT,project)
        (project/'audio-audit.log').write_text(run([sys.executable,ROOT/'app/audit_audio.py',project]),encoding='utf-8')
        if inputs!=manifest_hash(p,c):raise ValueError('Inputs changed during rendering')
        verdict=critic.review_clip(c,s,contract=format_registry.contract('gaming-standalone'),
                                   total=plan.get('duration'),project=project,stage='build')
        write(project/'critic-report.json',verdict)
        critic.require(verdict,gate='build',subject=clip_id)
        write(q/'state.json',{'status':'needs_visual_review','updated_at':now(),'input_sha256':inputs,'export_sha256':digest(project/'short.mp4')})
    except Exception as e:
        write(q/'state.json',{'status':'needs_attention','updated_at':now(),'detail':str(e),'input_sha256':inputs});raise
    status(p);return str(project/'short.mp4')

def finalize(p,clip_id):
    """Render the final export from an approved draft preview."""
    validate(p,clip_id);d=read(p/'batch.json');c=next(c for c in d['clips'] if c['id']==clip_id);q=clip_folder(p,clip_id);project=q/'project';state=read(q/'state.json')
    if state.get('status')!='needs_preview_review':raise ValueError('Build a draft preview first: clips build BATCH --clip ID --preview')
    if state.get('input_sha256')!=manifest_hash(p,c):raise ValueError('Inputs changed since the preview; rebuild the preview')
    if not (project/'preview.mp4').exists() or state.get('preview_sha256')!=digest(project/'preview.mp4'):raise ValueError('Draft preview is missing or stale')
    write(q/'state.json',{**state,'status':'building','updated_at':now()})
    try:
        render(ROOT,project)
        (project/'audio-audit.log').write_text(run([sys.executable,ROOT/'app/audit_audio.py',project]),encoding='utf-8')
        if state.get('input_sha256')!=manifest_hash(p,c):raise ValueError('Inputs changed during rendering')
        write(q/'state.json',{'status':'needs_visual_review','updated_at':now(),'input_sha256':state['input_sha256'],'export_sha256':digest(project/'short.mp4')})
    except Exception as e:
        write(q/'state.json',{**state,'status':'needs_attention','detail':str(e)});raise
    status(p);return str(project/'short.mp4')

def review(p,clip_id,file):
    d=read(p/'batch.json');c=next(c for c in d['clips'] if c['id']==clip_id);q=clip_folder(p,clip_id);project=q/'project';sha=digest(project/'short.mp4');r=read(file);audio=read(project/'audio-review.json');state=read(q/'state.json')
    if state.get('input_sha256')!=manifest_hash(p,c):raise ValueError('Inputs changed since render')
    if not audio.get('passed') or audio.get('export_sha256')!=sha:raise ValueError('Passing current audio report required')
    if r.get('export_sha256')!=sha or r.get('passed') is not True or not r.get('observation') or not r.get('payoff_observation'):raise ValueError('Observe the actual final export and its payoff strip')
    source=next(s for s in d['sources'] if s['id']==c['source'])
    verdict=critic.review_clip(c,source,contract=format_registry.contract('gaming-standalone'),
                               project=project,total=read(project/'edit-plan.json').get('duration'),stage='review')
    write(project/'critic-report.json',verdict)
    critic.require(verdict,gate='review',subject=clip_id)
    write(project/'visual-review.json',r);state.update(status='ready',export_sha256=sha,updated_at=now());write(q/'state.json',state);return status(p)

def record(p,clip_id,platform,url,account,evidence,verification=None,delivery=None,scheduled_for=None):
    d=read(p/'batch.json');auth=d.get('publication_authorization',{})
    if auth.get('requested_by')!='user' or not auth.get('scope'):raise ValueError('Current batch publication request required')
    c=next(c for c in d['clips'] if c['id']==clip_id);q=clip_folder(p,clip_id);project=q/'project';state=read(q/'state.json');sha=digest(project/'short.mp4')
    if account.lstrip('@').lower()!=('aakashtiger' if platform=='youtube' else 'aakashtiger10'):raise ValueError('Wrong publishing account')
    pattern=r'https://(?:www\.)?(?:youtube\.com/shorts/|youtu\.be/)[A-Za-z0-9_-]+' if platform=='youtube' else r'https://(?:www\.)?instagram\.com/(?:[^/]+/)?reel/[A-Za-z0-9_-]+/'
    if not re.fullmatch(pattern,url):raise ValueError('Use a verified real post permalink')
    if not Path(evidence).is_file():raise ValueError('Actual success proof required')
    if state.get('status') not in ('ready','publishing','published') or state.get('input_sha256')!=manifest_hash(p,c) or state.get('export_sha256')!=sha:raise ValueError('Only current reviewed export can publish')
    for f in ('audio-review.json','visual-review.json'):
        r=read(project/f)
        if not r.get('passed') or r.get('export_sha256')!=sha:raise ValueError('Stale export review')
    receipt=read(q/'publication-receipt.json');prior=receipt[platform]
    if prior.get('status')=='published' and prior.get('url')!=url:raise ValueError('Already published; do not duplicate')
    if scheduled_for and prior.get('status')=='scheduled':
        if prior.get('url')==url and prior.get('scheduled_for')==scheduled_for:return receipt
        raise ValueError('Already scheduled; cancel or wait for the slot instead of uploading twice')
    if scheduled_for:
        receipt[platform]={'status':'scheduled','url':url,'account':account,
                           'scheduled_for':scheduled_for,'evidence':str(Path(evidence).resolve()),
                           'export_sha256':sha}
        if verification:receipt[platform]['verification']=verification
        if delivery:receipt[platform]['delivery']=delivery
        write(q/'publication-receipt.json',receipt)
        return receipt
    receipt[platform]={'status':'published','url':url,'account':account,'verified_at':now(),'evidence':str(Path(evidence).resolve()),'export_sha256':sha}
    if verification:receipt[platform]['verification']=verification
    if delivery:receipt[platform]['delivery']=delivery
    write(q/'publication-receipt.json',receipt)
    complete=all(receipt[x]['status']=='published' for x in ('youtube','instagram'));state.update(status='published' if complete else 'publishing',updated_at=now());write(q/'state.json',state)
    if complete:
        with lock('history'):
            h=history();ident=d['id']+'-'+c['id'];row={'id':ident,'clip_batch':d['id'],'theme':'stream-clip','title':c['title'],'status':'published','moments':[c],'sources':[next(s for s in d['sources'] if s['id']==c['source'])],'project':str(project),'receipt':str(q/'publication-receipt.json'),'archived_at':now()};h['episodes']=[r for r in h['episodes'] if r['id']!=ident]+[row];write(ROOT/'data/top5-history.json',h)
    return status(p)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('command',choices=['new','fetch','inspect','status','validate','build','render','review','record-publish']);parser.add_argument('batch');parser.add_argument('--request');parser.add_argument('--publish-authorized',action='store_true');parser.add_argument('--single',action='store_true',help='One standalone best moment instead of a five-clip batch');parser.add_argument('--park-reason',help='Why an already-open lane waits while this batch starts');parser.add_argument('--preview',action='store_true',help='Render a draft preview before the final export');parser.add_argument('--source');parser.add_argument('--clip');parser.add_argument('--file');parser.add_argument('--platform',choices=['youtube','instagram','twitch','x','reddit']);parser.add_argument('--url');parser.add_argument('--creator');parser.add_argument('--account');parser.add_argument('--evidence');parser.add_argument('--section',help='START-END seconds for a source longer than 30 minutes');a=parser.parse_args();runtime_environment()
    if a.command=='new':print(new_batch(a.batch,a.request,a.publish_authorized,1 if a.single else 5,a.park_reason));return
    p=folder(a.batch)
    if a.command=='fetch':
        from media_tools import parse_section
        start,end=parse_section(a.section)
        result=add_source(p,a.url,a.platform,a.creator,start,end)
    else:
        result=inspect_source(p,a.source) if a.command=='inspect' else status(p) if a.command=='status' else validate(p,a.clip) if a.command=='validate' else build(p,a.clip,a.preview) if a.command=='build' else finalize(p,a.clip) if a.command=='render' else review(p,a.clip,a.file) if a.command=='review' else record(p,a.clip,a.platform,a.url,a.account,a.evidence)
    print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
