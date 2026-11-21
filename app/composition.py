"""Private Top 5 cut with independent original-audio and narration tracks."""
from pathlib import Path
import json,shutil,subprocess,wave
import numpy as np
import soundfile as sf
import imageio_ffmpeg
import storage as workflow
from audio_quality import profile
from voice_runtime import narrate
from source_audio_level import lift_quiet_ambience
from editor import run

from workspace import ROOT
def seconds(path):
 with wave.open(str(path)) as f:return f.getnframes()/f.getframerate()

def narration_enabled(mode,index):
 return mode!='source_only' and (mode!='opening_only' or index==0)

def layout_for(moment):
 """Streamer captures use the top/bottom split; gameplay-only clips stay full."""
 return moment.get('layout') or ('split' if moment.get('face_crop') else 'full')


def moment_script(moment,index,config=None):
 opening=(config or {}).get('opening_narration','').strip() if index==0 else ''
 return (opening+' '+moment.get('narration','')).strip()

def crop_filter(crop,source):
 if not crop:return ''
 if len(crop)!=4 or any(not isinstance(x,int) for x in crop):raise ValueError('Crop must contain four integer pixel values')
 x,y,w,h=crop
 if x<0 or y<0 or w<=0 or h<=0 or x+w>source['width'] or y+h>source['height']:raise ValueError('Crop is outside source')
 return f'crop={w}:{h}:{x}:{y}'

def checklist_top(moment,source,default=325):
 if layout_for(moment)=='split':return max(default,1000)
 if moment.get('framing')!='contain':return default
 crop=moment.get('crop');w,h=crop[2:] if crop else (source.get('width'),source.get('height'))
 if not w or not h:return default
 video_height=min(1920,1080*h/w)
 return max(default,round((1920-video_height)/2)+10)

def checklist(active,complete=False,moments=()):
 rows=[]
 for i,m in enumerate(moments):
  done=complete or i<active;current=(i==active and not complete)
  cls='done' if done else ('active' if current else 'pending')
  icon='✓' if done else ('▶' if current else '')
  rows.append(f'<div class="row {cls}"><span class="box">{icon}</span><span class="number">{m["rank"]}.</span><span>{m["name"]}</span></div>')
 return ''.join(rows)

def build(project,moments,sources,config=None,title='GTA 6 CRAZY MOMENTS'):
 if len(moments)!=5:raise ValueError('The shared Top 5 renderer requires exactly five moments')
 return _build(project,moments,sources,config,title)

def build_single(project,moment,source,config=None,title='STREAM MOMENT'):
 """Explicit single-event format; never weakens the Top 5 entry contract."""
 return _build(project,[moment],{moment['source']:source},config,title,single=True)

def _build(project,moments,sources,config=None,title='GTA 6 CRAZY MOMENTS',single=False):
 PROJECT=Path(project);ASSETS=PROJECT/'assets'
 style=workflow.load(ROOT/'house-style.json');voice_style=style['voice'];audio_style=style['audio']
 narration_mode=(config or {}).get('narration_mode','each_moment')
 ASSETS.mkdir(parents=True,exist_ok=True)
 shutil.copy2(ROOT/'node_modules'/'gsap'/'dist'/'gsap.min.js',ASSETS/'gsap.min.js')
 shutil.copy2(Path('C:/Windows/Fonts/impact.ttf'),ASSETS/'impact.ttf')
 if len(moments)!=(1 if single else 5):raise ValueError('Invalid moment count for selected format')
 if not sources:raise ValueError('Explicit inspected sources are required')
 ffmpeg=imageio_ffmpeg.get_ffmpeg_exe()
 html=[];timeline=[];edl=[];position=0
 for i,m in enumerate(moments):
  m={**m,'narration':moment_script(m,i,config)}
  source_only=not narration_enabled(narration_mode,i)
  if not source_only and not m.get('narration','').strip():raise ValueError('Required opening/moment narration is missing')
  s=sources[m['source']];length=round(sum(b-a for a,b in m['cuts']) if m.get('cuts') else m['end']-m['start'],3)
  if s.get('has_audio') is None:
   result=run([ROOT/'runtime-bin'/'ffprobe.exe','-v','error','-show_entries','stream=codec_type','-of','json',s['file']])
   s['has_audio']=any(x.get('codec_type')=='audio' for x in json.loads(result)['streams'])
  if not s.get('has_audio'):raise ValueError('Original audio is required: '+m['source'])
  print('Preparing moment',m['rank'],m['name'],flush=True)
  media_file=s['file'];media_start=m['start']
  if m.get('cuts'):
   joined=ASSETS/f'{m["rank"]}-source-cuts.mkv';args=[ffmpeg,'-y','-v','error'];filters=[];labels=[]
   for j,(a,b) in enumerate(m['cuts']):
    args+=['-ss',str(a),'-t',str(b-a),'-i',s['file']]
    filters.extend([f'[{j}:v]setpts=PTS-STARTPTS[v{j}]',f'[{j}:a]asetpts=PTS-STARTPTS[a{j}]']);labels.append(f'[v{j}][a{j}]')
   filters.append(''.join(labels)+f'concat=n={len(labels)}:v=1:a=1[v][a]')
   run(args+['-filter_complex',';'.join(filters),'-map','[v]','-map','[a]','-c:v','libx264','-crf','17','-preset','fast','-c:a','pcm_s16le',joined])
   media_file=str(joined);media_start=0
  video=ASSETS/f'{m["rank"]}-gameplay.mp4';raw=ASSETS/f'{m["rank"]}-original.wav'
  normalized=ASSETS/f'{m["rank"]}-original-normalized.wav';game=ASSETS/f'{m["rank"]}-game-audio.wav'
  voice_raw=ASSETS/f'{m["rank"]}-voice-raw.wav';voice=ASSETS/f'{m["rank"]}-narration.wav'
  crop=crop_filter(m.get('crop'),s)
  filters=([crop] if crop else [])
  if m.get('visibility_gamma'):
   gamma=float(m['visibility_gamma'])
   if not 1<=gamma<=1.35:raise ValueError('Visibility gamma must stay within1–1.35')
   filters.append(f'eq=gamma={gamma}')
  crop_args=['-vf',','.join(filters)] if filters else []
  run([ffmpeg,'-y','-v','error','-ss',str(media_start),'-t',str(length),'-i',media_file,'-an',*crop_args,'-c:v','libx264','-crf','17','-preset','fast','-r','30','-pix_fmt','yuv420p',video])
  still=ASSETS/f'{m["rank"]}-backdrop.jpg'
  run([ffmpeg,'-y','-v','error','-ss',str(m['start']),'-i',s['file'],'-frames:v','1','-vf',(crop+',' if crop else '')+'scale=540:-2',still])
  run([ffmpeg,'-y','-v','error','-ss',str(media_start),'-t',str(length),'-i',media_file,'-vn','-ar','48000','-ac','2',raw])
  samples,sr=sf.read(str(raw));rms=float(np.sqrt(np.mean(samples*samples)))
  if rms<.0001:raise ValueError('Original soundtrack is silent: '+m['source'])
  voice_duration=0 if source_only else narrate(m['narration'],voice,raw=voice_raw,settings=voice_style)
  run([ffmpeg,'-y','-v','error','-i',raw,'-af','acompressor=threshold=0.12:ratio=3:attack=8:release=180:makeup=1.6,loudnorm=I=-14:TP=-2:LRA=5','-ar','48000','-ac','2',normalized])
  full,sr=sf.read(str(normalized));full=lift_quiet_ambience(full,sr);t=np.arange(len(full))/sr
  # Keep game sound present under the intro, then return it to the foreground.
  voice_offset=m.get('narration_offset',.06);voice_end=voice_offset+voice_duration
  payoff_gain=audio_style.get('payoff_game_gain',.95);intro_gain=audio_style.get('intro_game_gain',.12)
  envelope=np.ones(len(t))*payoff_gain
  window=(t>=voice_offset-.06)&(t<voice_end+.26) if not source_only else np.zeros(len(t),dtype=bool)
  envelope[window]=np.clip((t[window]-(voice_end+.10))/.16,0,1)*(payoff_gain-intro_gain)+intro_gain
  fade=np.minimum(1,t/.018)*np.minimum(1,(length-t)/.025)
  # Quiet-ambience gain can lift a nearby transient above full scale. Preserve
  # it in float until a real limiter acts; PCM conversion must never clip it.
  unlimited=ASSETS/f'{m["rank"]}-game-audio-unlimited.wav'
  sf.write(str(unlimited),full*(envelope*np.maximum(0,fade))[:,None],sr,subtype='FLOAT')
  run([ffmpeg,'-y','-v','error','-i',unlimited,'-af','alimiter=limit=0.89:attack=3:release=80:level=0:latency=1','-ar','48000','-ac','2',game])
  sound_check=profile(game,voice_end+.3,length-.1)
  if not sound_check['passed']:raise ValueError(f'Clip {m["name"]} failed audible-source checks: {sound_check}')
  if voice_end+.3>=length:raise ValueError('Narration leaves no room for the original payoff')
  timing=f'data-start="{position:.3f}" data-duration="{length:.3f}"'
  framing='object-fit:contain;' if m.get('framing')=='contain' else ''
  layout=layout_for(m)
  html.append(f'<video id="gameplay-{i}" class="clip gameplay{" split" if layout=="split" else ""}" src="assets/{video.name}" {timing} data-track-index="0" muted playsinline style="{framing}object-position:{m["focus"]}% center"></video>')
  if m.get('face_crop'):
   face=ASSETS/f'{m["rank"]}-facecam.mp4';face_filter=crop_filter(m['face_crop'],s)
   if layout=='split':
    face_filter+=',scale=1080:720:force_original_aspect_ratio=increase,crop=1080:720'
   run([ffmpeg,'-y','-v','error','-ss',str(media_start),'-t',str(length),'-i',media_file,'-an','-vf',face_filter,'-c:v','libx264','-crf','18','-preset','fast','-r','30',face])
   html.append(f'<video id="facecam-{i}" class="clip facecam{" split" if layout=="split" else ""}" src="assets/{face.name}" {timing} data-track-index="4" muted playsinline></video>')
  if m.get('content_label'):
   label=__import__('html').escape(m['content_label'])
   html.append(f'<div id="content-label-{i}" class="clip content-label" {timing} data-track-index="4">{label}</div>')
  html.append(f'<audio id="original-game-audio-{i}" src="assets/{game.name}" {timing} data-track-index="1" data-volume="0.9"></audio>')
  if not source_only:html.append(f'<audio id="clear-narration-{i}" src="assets/{voice.name}" data-start="{position+voice_offset:.3f}" data-duration="{voice_duration:.3f}" data-track-index="2" data-volume="0.9"></audio>')
  panel_duration=length-0.5 if i==len(moments)-1 else length
  panel_top=checklist_top(m,s,(config or {}).get('checklist_top_px',style['checklist'].get('top_px',325)))
  if not single:html.append(f'<div id="checklist-{i}" class="clip checklist" style="top:{panel_top}px" data-start="{position:.3f}" data-duration="{panel_duration:.3f}" data-track-index="3">{checklist(i,moments=moments)}</div>')
  html.append(f'<div id="source-{i}" class="clip source" {timing} data-track-index="4">Clip: {s["creator"]}</div>')
  if not single:timeline.append(f'tl.fromTo("#checklist-{i} .active",{{x:-12}},{{x:0,duration:0.16,ease:"power2.out"}},{position:.3f});')
  edl.append({**m,'timeline_start':position,'duration':length,'narration_duration':voice_duration,'narration_offset':voice_offset,'narration_present':not source_only,'creator':s['creator'],'source_url':s['url'],
              'original_audio_rms':rms,'original_audio_file':str(raw),'game_track':str(game),'narration_track':str(voice) if not source_only else None,'source_metadata':s.get('metadata',{}),'sound_check':sound_check})
  position+=length
 if not single:html.append(f'<div id="checklist-complete" class="clip checklist" style="top:{panel_top}px" data-start="{position-.5:.3f}" data-duration="0.5" data-track-index="3">{checklist(len(moments)-1,True,moments)}</div>')
 document='''<!doctype html><html lang="en"><head><meta charset="utf-8"><script src="assets/gsap.min.js"></script><style>
@font-face{font-family:TigerDisplay;src:url('assets/impact.ttf') format('truetype');font-weight:100 900;font-style:normal;font-display:block}
*{box-sizing:border-box;margin:0}html,body,#root{width:1080px;height:1920px;overflow:hidden;background:#090b0e;font-family:Arial,sans-serif;color:#fff}#root{position:relative}
.backdrop{position:absolute;inset:0;width:1080px;height:1920px;object-fit:cover;filter:blur(26px);opacity:.28;z-index:0}
.gameplay{position:absolute;inset:0;width:1080px;height:1920px;object-fit:cover;z-index:2}
.facecam{position:absolute;right:30px;top:315px;width:330px;height:255px;object-fit:cover;z-index:4;border:3px solid #ff202f;border-radius:12px}
.facecam.split{left:0;right:auto;top:260px;bottom:auto;width:1080px;height:720px;border:0;border-radius:0;object-fit:cover}
.gameplay.split{top:980px;height:940px}
.scrim{position:absolute;inset:0;z-index:3;background:linear-gradient(#0006 0%,#0000 35%,#0000 88%,#0005 100%);pointer-events:none}
.heading{position:absolute;left:60px;right:60px;top:38px;z-index:5;text-align:center;font-family:TigerDisplay,Arial,sans-serif;font-size:72px;line-height:1.05;font-weight:900;letter-spacing:0;color:#ff202f;-webkit-text-stroke:9px #050505;paint-order:stroke fill;border:4px solid #ff202f;border-radius:18px;padding:12px 8px 17px;background:transparent;box-shadow:0 0 0 4px #050505}
.heading .kicker{display:block;color:#050505;font-size:116px;-webkit-text-stroke:8px #ff202f;paint-order:stroke fill;letter-spacing:1px;margin-bottom:8px}
.checklist{position:absolute;left:36px;top:325px;width:470px;padding:10px 13px;border:0;border-radius:0;background:transparent;z-index:5}
.row{display:flex;align-items:center;gap:9px;height:47px;font-size:32px;white-space:nowrap;color:#fff;font-weight:700;text-shadow:0 2px 4px #000;-webkit-text-stroke:4px #000;paint-order:stroke fill}
.box{display:inline-flex;align-items:center;justify-content:center;width:28px;height:28px;flex-shrink:0;border:2px solid #79818e;border-radius:5px;font-size:19px}.number{width:28px;color:#c2cbd8}
.row.active{color:#ffd447;font-weight:900}.active .box{border-color:#ffd447;background:#ffd447;color:#111}.active .number{color:#ffd447}.done{color:#c6e9d9}.done .box{border-color:#68d69e;color:#68d69e}
.source{position:absolute;left:44px;bottom:42px;padding:7px 11px;border-radius:5px;background:#080b10cb;z-index:4;font-size:28px;color:#fff}
.content-label{position:absolute;left:44px;top:620px;z-index:5;font-size:36px;font-weight:900;color:#fff;-webkit-text-stroke:5px #000;paint-order:stroke fill}
</style></head><body><div id="root" data-composition-id="main" data-start="0" data-duration="DURATION" data-width="1080" data-height="1920" data-fps="30">
CONTENTS<div class="scrim"></div><div id="compilation-title" class="heading"><span class="kicker">TOP COUNT</span>TITLE</div></div>
<script>window.__timelines=window.__timelines||{};const tl=gsap.timeline({paused:true});ANIMATIONS window.__timelines.main=tl;tl.seek(0);</script></body></html>'''
 if config and 'checklist_top_px' in config:document=document.replace('left:36px;top:325px','left:36px;top:'+str(config['checklist_top_px'])+'px')
 if config and 'checklist_row_height_px' in config:document=document.replace('height:47px;font-size:32px','height:'+str(config['checklist_row_height_px'])+'px;font-size:32px')
 if single:document=document.replace('TOP COUNT',__import__('html').escape((config or {}).get('brand_kicker','GTA 6')))
 if single and layout_for(moments[0])!='split':
  document=document.replace('.gameplay{position:absolute;inset:0;width:1080px;height:1920px;', '.gameplay{position:absolute;left:0;top:300px;width:1080px;height:1620px;')
  document=document.replace('right:30px;top:315px;width:330px;height:255px','right:30px;top:auto;bottom:180px;width:330px;height:255px')
 (PROJECT/'index.html').write_text(document.replace('DURATION',f'{position:.3f}').replace('CONTENTS','\n'.join(html)).replace('ANIMATIONS','\n'.join(timeline)).replace('COUNT',str(len(moments))).replace('TITLE',__import__('html').escape(title)),encoding='utf-8')
 display_title=title.title() if single else f'Top {len(moments)} {title.title()}'
 workflow.save(PROJECT/'meta.json',{'id':PROJECT.parent.name,'name':display_title+' — Local Review','width':1080,'height':1920,'fps':30,'duration':position})
 workflow.save(PROJECT/'hyperframes.json',{'media':{'autoProxy':True}})
 workflow.save(PROJECT/'edit-plan.json',{'title':display_title,'format':'single_clip' if single else 'top5','duration':position,'moments':edl,'private_review_only':True,'published':False,
                                      'audio_design':'Short foreground narration, original audio retained underneath, original sound at full focus for each payoff.'})
 (PROJECT/'sources.txt').write_text('\n'.join(f'{x["rank"]}. {x["name"]}\n{x["creator"]}\n{x["source_url"]}\nSource trim: {x["start"]}–{x["end"]} seconds\n' for x in edl),encoding='utf-8')
 print('Project ready:',PROJECT,'duration',position,flush=True)
 workflow.save(PROJECT/'house-style.json',style)
 return PROJECT

if __name__=='__main__':raise SystemExit('Use the workspace entry point: top5.py build EPISODE')
