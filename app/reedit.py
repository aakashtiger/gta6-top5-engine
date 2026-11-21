"""User-requested edits of an existing five-scene compilation, using shared branding."""
import argparse,json,subprocess,math
from pathlib import Path
import cv2
import numpy as np
from workspace import ROOT
from editor import run,render
from composition import build
from top5_engine import read,write,digest,runtime_environment

def probe(path):
    d=json.loads(run([ROOT/'runtime-bin/ffprobe.exe','-v','error','-show_streams','-show_format','-of','json',path]));v=next(s for s in d['streams'] if s['codec_type']=='video')
    return {'width':v['width'],'height':v['height'],'duration':float(d['format']['duration']),'has_audio':any(s['codec_type']=='audio' for s in d['streams'])}

def text_mask(cap,start,end,crop,regions,rectangles=False):
    x,y,w,h=crop;votes=[]
    if rectangles:
        mask=np.zeros((h,w),np.uint8)
        for a,b,c,d in regions:mask[b:b+d,a:a+c]=255
        return mask
    for t in np.linspace(start+.1,end-.1,11):
        cap.set(cv2.CAP_PROP_POS_MSEC,float(t*1000));ok,frame=cap.read()
        if not ok:raise ValueError('Cannot inspect source frame')
        f=frame[y:y+h,x:x+w];b,g,r=cv2.split(f)
        white=(b>180)&(g>180)&(r>180)&((np.max(f,axis=2)-np.min(f,axis=2))<60)
        warm=(r>160)&(g>70)&(b<135)&(r>g)
        yellow=(r>170)&(g>170)&(b<145)
        votes.append(white|warm|yellow)
    stable=np.mean(votes,axis=0)>=.73;mask=np.zeros((h,w),np.uint8)
    for a,b,c,d in regions:
        roi=(stable[b:b+d,a:a+c].astype(np.uint8)*255)
        n,labels,stats,_=cv2.connectedComponentsWithStats(roi)
        keep=np.zeros_like(roi)
        for i in range(1,n):
            xx,yy,ww,hh,area=stats[i]
            if 8<=area<=4200 and 5<=hh<=85:keep[labels==i]=255
        keep=cv2.morphologyEx(keep,cv2.MORPH_CLOSE,np.ones((11,11),np.uint8))
        keep=cv2.dilate(keep,np.ones((19,19),np.uint8))
        mask[b:b+d,a:a+c]=keep
    return mask

def clean_frame(frame,mask,mode):
    if mode=='soft_replace':
        h,w=frame.shape[:2]
        softened=cv2.resize(cv2.resize(frame,(max(2,w//50),max(2,h//50)),interpolation=cv2.INTER_AREA),(w,h),interpolation=cv2.INTER_LINEAR)
        # Keep original glyphs fully hidden, with a soft outside edge rather
        # than visible rectangular censorship blocks around the new labels.
        expanded=cv2.dilate(mask,np.ones((41,41),np.uint8))
        alpha=cv2.GaussianBlur(expanded,(61,61),12).astype(np.float32)/255
        alpha=np.maximum(alpha,mask.astype(np.float32)/255)[:,:,None]
        return np.clip(softened*alpha+frame*(1-alpha),0,255).astype(np.uint8)
    return cv2.inpaint(frame,mask,5,cv2.INPAINT_TELEA)

def prepare(spec,p):
    source=Path(spec['source_file']);info=probe(source)
    if not info['has_audio']:raise ValueError('Original audio is required')
    crop=spec['crop'];x,y,w,h=crop
    if not 0<=x<x+w<=info['width'] or not 0<=y<y+h<=info['height']:raise ValueError('Crop is outside source')
    segments=spec['segments']
    if len(segments)!=5 or sorted(s['rank'] for s in segments)!=[1,2,3,4,5]:raise ValueError('Exactly five distinct ranked segments required')
    boundaries=sorted(segments,key=lambda s:s['start'])
    if any(not 0<=s['start']<s['end']<=info['duration']+.05 for s in segments):raise ValueError('Invalid source interval')
    if any(a['end']>b['start']+.01 for a,b in zip(boundaries,boundaries[1:])):raise ValueError('Scenes must not overlap')
    dest=p/'prepared';dest.mkdir(exist_ok=True);cap=cv2.VideoCapture(str(source));masks=[]
    for s in boundaries:
        mask=text_mask(cap,s['start'],s['end'],crop,spec['text_regions'],spec.get('mask_mode') in ('rectangles','soft_replace'));masks.append((s,mask));cv2.imwrite(str(dest/f'mask-rank-{s["rank"]}.png'),mask)
        cap.set(cv2.CAP_PROP_POS_MSEC,float((s['start']+.35)*1000));ok,f=cap.read()
        if ok:
            clean=clean_frame(f[y:y+h,x:x+w],mask,spec.get('mask_mode'));cv2.imwrite(str(dest/f'clean-rank-{s["rank"]}.jpg'),clean)
    cap.release()
    if spec.get('inspect_only'):return
    video=dest/'clean-picture.mp4';source_duration=max(s['end'] for s in segments)
    decoder=subprocess.Popen([str(ROOT/'runtime-bin/ffmpeg.exe'),'-v','error','-i',str(source),'-an','-vf',f'crop={w}:{h}:{x}:{y},fps=30','-t',str(source_duration),'-f','rawvideo','-pix_fmt','bgr24','-'],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    encoder=subprocess.Popen([str(ROOT/'runtime-bin/ffmpeg.exe'),'-y','-v','error','-f','rawvideo','-pix_fmt','bgr24','-s',f'{w}x{h}','-r','30','-i','-','-an','-c:v','libx264','-preset','fast','-crf','17','-pix_fmt','yuv420p',str(video)],stdin=subprocess.PIPE,stderr=subprocess.PIPE)
    size=w*h*3;count=0
    try:
        while True:
            raw=decoder.stdout.read(size)
            if not raw:break
            if len(raw)!=size:raise ValueError('Truncated decoded frame')
            t=count/30;mask=next((m for s,m in masks if s['start']-.02<=t<s['end']+.02),masks[-1][1]);f=np.frombuffer(raw,np.uint8).reshape(h,w,3)
            encoder.stdin.write(clean_frame(f,mask,spec.get('mask_mode')).tobytes());count+=1
            if count%150==0:print('Text cleanup:',round(t,1),'seconds',flush=True)
    finally:
        decoder.stdout.close();encoder.stdin.close()
    if decoder.wait()!=0:raise ValueError(decoder.stderr.read().decode(errors='replace'))
    if encoder.wait()!=0:raise ValueError(encoder.stderr.read().decode(errors='replace'))
    cleaned=dest/'clean-source.mp4'
    run([ROOT/'runtime-bin/ffmpeg.exe','-y','-v','error','-i',video,'-i',source,'-map','0:v:0','-map','1:a:0','-c','copy','-t',str(source_duration),cleaned])
    return cleaned

def main():
    parser=argparse.ArgumentParser();parser.add_argument('manifest');parser.add_argument('--inspect-only',action='store_true');args=parser.parse_args();runtime_environment()
    path=Path(args.manifest).resolve();p=path.parent;spec=read(path)
    if (p/'state.json').exists() and read(p/'state.json').get('published'):
        raise ValueError('This re-edit is already published. Preserve it and create a new revision folder for further edits.')
    if not spec.get('user_instruction'):raise ValueError('An explicit user re-edit request is required')
    opening=spec.get('opening_narration','').strip()
    if not opening:raise ValueError('An accurate spoken opening is required for every re-edit')
    if args.inspect_only:spec['inspect_only']=True
    cleaned=prepare(spec,p)
    if args.inspect_only:print('Cleanup masks and preview frames prepared.');return
    info=probe(cleaned);sources={'compilation':{'file':str(cleaned),'url':spec['source_url'],'creator':spec['creator'],**info,'metadata':spec.get('metadata',{})}}
    moments=[{'rank':s['rank'],'name':s['name'],'source':'compilation','start':s['start'],'end':s['end'],'focus':50,'framing':'contain','narration':opening if i==0 else '', 'narration_offset':.06 if i==0 else 0} for i,s in enumerate(spec['segments'])]
    project=p/'project';build(project,moments,sources,config={'narration_mode':'opening_only','checklist_top_px':440,'checklist_row_height_px':80},title=spec['title'])
    plan=read(project/'edit-plan.json');plan.update(edit_mode='user_requested_compilation_reedit',source_compilations=1,distinct_events=5,rank_order=[m['rank'] for m in moments],user_instruction=spec['user_instruction'],published=False,audio_design='Bright local opening narration, original compilation audio ducked beneath the opening and retained in full focus afterward.');write(project/'edit-plan.json',plan)
    write(p/'state.json',{'status':'rendering','published':False,'source_sha256':digest(spec['source_file'])})
    render(ROOT,project)
    out=run([__import__('sys').executable,ROOT/'app/audit_audio.py',project]);(project/'audio-audit.log').write_text(out,encoding='utf-8')
    caption=f'{spec["title"].title()}\nSource: {spec["creator"]}\n{spec["source_url"]}\n\nRe-edited: clip order reversed to 1–5; original ranking text replaced with our graphics. Source audio retained with a synthetic spoken opening.\nSource license reported by YouTube: {spec.get("metadata",{}).get("license","not specified")}.\nFan edit. Not affiliated with Rockstar Games.'
    (project/'youtube-description.txt').write_text(caption,encoding='utf-8');(project/'instagram-caption.txt').write_text(caption,encoding='utf-8')
    write(p/'state.json',{'status':'needs_visual_review','published':False,'export_sha256':digest(project/'short.mp4'),'source_sha256':digest(spec['source_file']),'rank_order':[m['rank'] for m in moments],'note':'One user-selected licensed compilation containing five scenes; not five newly discovered source uploads.'})
    print('Review export:',project/'short.mp4',flush=True)

if __name__=='__main__':main()
