"""Reusable batches of five separate, narrated stream-event videos."""
import argparse,json,sys,re
from pathlib import Path
from top5_engine import ROOT,read,write,now,digest,runtime_environment,probe,lock,history,check_source_policy
from editor import render,run
import style_reference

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

def new_batch(ident,request,publish=False,target=5):
    p=RUNS/ident
    if (p/'batch.json').exists():return str(p)
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,90}',ident):raise ValueError('Invalid batch ID')
    if not request:raise ValueError('Save the current user request')
    if target not in (1,5):raise ValueError('Use one standalone best clip or a five-clip batch')
    mode='single_best' if target==1 else 'single_clip_batch'
    write(p/'batch.json',{'version':1,'id':ident,'mode':mode,'target_count':target,'request':request,'created_at':now(),'publication_authorization':{'requested_by':'user','scope':request} if publish else {},'sources':[],'clips':[]})
    write(p/'state.json',{'status':'researching','target_clips':target,'target_posts':2*target if publish else 0,'next_action':'Inspect the actual original stream/gameplay footage and select '+(('the single strongest 45–90 second moment') if target==1 else 'five distinct 45–90 second events')+'.'});return str(p)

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
    result={'batch':d['id'],'mode':d.get('mode','single_clip_batch'),'target_clips':target,'selected_clips':len(d.get('clips',[])),'published_posts':sum(x.get('status')=='published' for r in rows for x in r['platforms'].values() if isinstance(x,dict)),'target_posts':2*target,'clips':rows}
    write(p/'progress.json',result)
    state=read(p/'state.json') if (p/'state.json').exists() else {}
    state.update(completed_clips=sum(r['status'] in ('ready','publishing','published') for r in rows),published_posts=result['published_posts'],updated_at=now())
    if result['published_posts']==2*target:state.update(status='published',next_action='All requested videos published to both platforms; do not duplicate.')
    elif rows:state.update(status='in_progress',next_action='Resume unfinished video builds/reviews/publications from progress.json; keep all requested outputs visible.')
    write(p/'state.json',state);return result

def validate(p,clip_id=None):
    d=read(p/'batch.json');config=read(ROOT/'top5'/'settings.json')
    mode=d.get('mode','single_clip_batch');expected=1 if mode=='single_best' else 5
    if mode not in ('single_clip_batch','single_best'):raise ValueError('Unknown clip mode')
    if int(d.get('target_count',expected))!=expected:raise ValueError('Mode and target count disagree')
    clips=d.get('clips',[])
    if len(clips)!=expected:raise ValueError(('Select exactly one 45–90 second best moment' if expected==1 else 'Select exactly five distinct events')+'; unfinished work remains visible')
    if len({c['id'] for c in clips})!=expected or len({c['event_key'] for c in clips})!=expected:raise ValueError('Batch IDs/events must be distinct')
    prior=historical_events(history()['episodes'],d['id'])
    sources={s['id']:s for s in d.get('sources',[])}
    for c in clips:
        s=sources[c['source']]
        if c['event_key'] in prior:raise ValueError('Event was already published: '+c['id'])
        if digest(s['file'])!=s['sha256']:raise ValueError('Source changed: '+s['id'])
        info=probe(Path(s['file']))
        if not info.get('has_audio') or not s.get('has_audio'):raise ValueError('Native audio required')
        verification=s.get('game_verification',{})
        if verification.get('status')!='verified' or verification.get('game')!='GTA6' or not verification.get('evidence'):raise ValueError('Verify actual GTA 6 footage, not the upload title')
        override=s.get('selection_override') or {}
        override_ok=override.get('requested_by')=='user' and bool(override.get('instruction'))
        if not override_ok and not s.get('published_at'):raise ValueError('Source needs a real publication timestamp inside the 3–24 hour window: '+s['id'])
        check_source_policy(s,config,window=not override_ok)
        if not s.get('reuse_basis',{}).get('reference'):raise ValueError('Record actual editorial reuse basis; no invented permission')
        e=Path(c['inspection']);inspection=read(e/'inspection.json')
        if inspection.get('source_sha256')!=s['sha256'] or not (e/'frames.jpg').exists() or not (e/'speech.json').exists():raise ValueError('Inspection evidence missing/stale')
        cuts=c.get('cuts') or [[c['start'],c['end']]]
        if any(not 0<=a<b<=s['duration']+.05 for a,b in cuts):raise ValueError('Invalid source trim')
        length=sum(b-a for a,b in cuts)
        low,high=config.get('single_clip_seconds',[45,90])
        hook=style_reference.cold_open_window({**c,'rank':1},style_reference.OPENING_SECONDS)
        hook_seconds=hook[1]-hook[0]
        total=length+hook_seconds
        if not low<=total<=high:raise ValueError(f'Standalone video must run {low}–{high} seconds including its cold open; this edit is {total:.1f}s')
        if not c.get('narration','').strip() or len(c['narration'].split())>12:raise ValueError('Opening summary must be 12 words or fewer so it lands inside the 3 second hook; the voice usually needs 6–8')
        a,b=c['payoff_window']
        if not 0<=a<b<=length:raise ValueError('Define payoff relative to edited clip')
        if not c.get('visual_observation') or not c.get('setup') or not c.get('payoff'):raise ValueError('Record actual observed setup and consequence')
        if s.get('streamer'):
            if not c.get('face_crop'):raise ValueError('Streamer clip needs the inspected facecam region for the split layout')
            face=c['face_crop']
            if len(face)!=4 or any(not isinstance(x,int) for x in face):raise ValueError('face_crop must contain four integer pixel values')
            x,y,w,h=face
            if x<0 or y<0 or w<120 or h<80 or x+w>s['width'] or y+h>s['height']:raise ValueError('face_crop is invalid or outside the source frame')
            if c.get('layout','split')!='split':raise ValueError('Streamer clips must use the top/bottom split layout')
        elif c.get('layout','full')!='full':raise ValueError('Gameplay-only clips keep full-frame framing')
    for i,a in enumerate(clips):
        for b in clips[i+1:]:
            if a['source']==b['source'] and max(a['start'],b['start'])<min(a['end'],b['end']):raise ValueError('Separate videos cannot reuse the same source event/window')
    return {'passed':True,'mode':mode,'clips':expected,'selected':clip_id or 'all'}

def manifest_hash(p,c):
    import hashlib
    d=read(p/'batch.json');s=next(s for s in d['sources'] if s['id']==c['source'])
    return hashlib.sha256(json.dumps({'clip':c,'source':s,'style':read(ROOT/'house-style.json')},sort_keys=True).encode()).hexdigest()

def standalone_config(c):
    """Hook-first config shared by the CLI build and the style preview."""
    hook=style_reference.cold_open_window({**c,'rank':1},style_reference.OPENING_SECONDS)
    cold={'source':c['source'],'cuts':[hook],'narration':c['narration'],'narration_offset':c.get('cold_open_offset',.06),
          'focus':c.get('focus',50),'framing':c.get('framing','cover')}
    for key in ('layout','crop','face_crop'):
        if c.get(key) is not None:cold[key]=c[key]
    return {'brand_kicker':'GTA 6','narration_mode':'opening_only','cold_open':cold}

def build(p,clip_id):
    validate(p,clip_id);d=read(p/'batch.json');c=next(c for c in d['clips'] if c['id']==clip_id);s=next(s for s in d['sources'] if s['id']==c['source']);q=clip_folder(p,clip_id);project=q/'project';q.mkdir(parents=True,exist_ok=True)
    prior=read(q/'state.json') if (q/'state.json').exists() else {}
    if prior.get('status') in ('published','publishing'):raise ValueError('Published video is immutable')
    inputs=manifest_hash(p,c)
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
        low,high=read(ROOT/'top5'/'settings.json').get('single_clip_seconds',[45,90])
        if not low<=plan['duration']<=high:raise ValueError(f'Rendered standalone is {plan["duration"]:.1f}s; it must run {low}–{high}s including the cold open')
        tags='#GTA6 #GamingClips'
        performer=re.sub(r'[^A-Za-z0-9]','',(s.get('performer') or s['creator']).split('/')[0])
        if performer:tags='#GTA6 #'+performer+' #GamingClips'
        text=c['caption']+'\n\nSource: '+s['creator']+'\n'+s['url']+'\nSource window: '+', '.join(f'{a:.1f}–{b:.1f}s' for a,b in (c.get('cuts') or [[c['start'],c['end']]]))
        if s.get('original_stream_url'):text+='\nOriginal stream: '+s['original_stream_url']
        text+='\n\nEdited stream highlight with synthetic narration and original stream audio. Fan edit; not affiliated with Rockstar Games.\n'+tags
        (project/'youtube-description.txt').write_text(text+' #Shorts',encoding='utf-8');(project/'instagram-caption.txt').write_text(text+' #GamingReels',encoding='utf-8')
        write(project/'publish-metadata.json',{'title':c['publish_title'],'youtube_account':'@AAKASHTIGER','instagram_account':'aakashtiger10','audience':'not_made_for_kids'})
        render(ROOT,project)
        (project/'audio-audit.log').write_text(run([sys.executable,ROOT/'app/audit_audio.py',project]),encoding='utf-8')
        if inputs!=manifest_hash(p,c):raise ValueError('Inputs changed during rendering')
        write(q/'state.json',{'status':'needs_visual_review','updated_at':now(),'input_sha256':inputs,'export_sha256':digest(project/'short.mp4')})
    except Exception as e:
        write(q/'state.json',{'status':'needs_attention','updated_at':now(),'detail':str(e),'input_sha256':inputs});raise
    status(p);return str(project/'short.mp4')

def review(p,clip_id,file):
    d=read(p/'batch.json');c=next(c for c in d['clips'] if c['id']==clip_id);q=clip_folder(p,clip_id);project=q/'project';sha=digest(project/'short.mp4');r=read(file);audio=read(project/'audio-review.json');state=read(q/'state.json')
    if state.get('input_sha256')!=manifest_hash(p,c):raise ValueError('Inputs changed since render')
    if not audio.get('passed') or audio.get('export_sha256')!=sha:raise ValueError('Passing current audio report required')
    if r.get('export_sha256')!=sha or r.get('passed') is not True or not r.get('observation'):raise ValueError('Observe the actual final export')
    write(project/'visual-review.json',r);state.update(status='ready',export_sha256=sha,updated_at=now());write(q/'state.json',state);return status(p)

def record(p,clip_id,platform,url,account,evidence,verification=None,delivery=None):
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
    receipt=read(q/'publication-receipt.json')
    if receipt[platform].get('status')=='published' and receipt[platform].get('url')!=url:raise ValueError('Already published; do not duplicate')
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
    parser=argparse.ArgumentParser();parser.add_argument('command',choices=['new','inspect','status','validate','build','review','record-publish']);parser.add_argument('batch');parser.add_argument('--request');parser.add_argument('--publish-authorized',action='store_true');parser.add_argument('--single',action='store_true',help='One standalone 45–90 second best moment instead of a five-clip batch');parser.add_argument('--source');parser.add_argument('--clip');parser.add_argument('--file');parser.add_argument('--platform',choices=['youtube','instagram']);parser.add_argument('--url');parser.add_argument('--account');parser.add_argument('--evidence');a=parser.parse_args();runtime_environment()
    if a.command=='new':print(new_batch(a.batch,a.request,a.publish_authorized,1 if a.single else 5));return
    p=folder(a.batch)
    result=inspect_source(p,a.source) if a.command=='inspect' else status(p) if a.command=='status' else validate(p,a.clip) if a.command=='validate' else build(p,a.clip) if a.command=='build' else review(p,a.clip,a.file) if a.command=='review' else record(p,a.clip,a.platform,a.url,a.account,a.evidence)
    print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
