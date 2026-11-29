"""Private Top 5 cut with independent original-audio and narration tracks."""
from pathlib import Path
import json,shutil,subprocess,wave
import numpy as np
import soundfile as sf
import imageio_ffmpeg
import speech_evidence
import storage as workflow
import style_reference
import framing
from audio_quality import profile
from voice_runtime import narrate
from source_audio_level import lift_quiet_ambience
from editor import run

from workspace import ROOT

LAYOUT = workflow.load(ROOT/'top5'/'settings.json').get('layouts', {})
FACE_TOP = int(LAYOUT.get('split_facecam_top_px', 300))
FACE_HEIGHT = int(LAYOUT.get('split_facecam_height_px', 660))
GAME_TOP = int(LAYOUT.get('split_gameplay_top_px', 960))
GAME_HEIGHT = int(LAYOUT.get('split_gameplay_height_px', 960))


def seconds(path):
 with wave.open(str(path)) as f:return f.getnframes()/f.getframerate()

def narration_enabled(mode,index):
 return mode!='source_only' and (mode!='opening_only' or index==0)

def layout_for(moment,source=None):
 """Streamer captures use the top/bottom split; gameplay-only clips stay full."""
 return moment.get('layout') or ('split' if (moment.get('face_crop') or (source or {}).get('face_crop')) else 'full')


def moment_script(moment,index,config=None):
 opening=(config or {}).get('opening_narration','').strip() if index==0 else ''
 return (opening+' '+moment.get('narration','')).strip()

def mix_envelope(t,voice_offset,voice_end,source_only=False,is_cold=False,listicle=False,muted=False,audio_style=None):
 """Source-track gain for one moment: full on the hit, ducked only for a short line.

 The listicle is live-style commentary, so its source stays clearly audible for
 the whole item instead of dropping to the Top 5 intro level under the voice.
 A muted explainer keeps no creator voice at all: the bed is silence so the
 narrator is the only voice in the export.
 """
 style=audio_style or {}
 if muted:return np.zeros(len(t))
 payoff=float(style.get('payoff_game_gain',.95));intro=float(style.get('intro_game_gain',.12))
 envelope=np.ones(len(t))*payoff
 if source_only:return envelope
 if is_cold:
  # The hook still carries the event's original audio, but a loud line of game
  # dialogue must not bury the narrator inside the same three seconds. Duck the
  # source only under the spoken hook, then return to full payoff gain.
  cold_gain=float(style.get('cold_open_game_gain_under_voice',.35))
  window=(t>=voice_offset-.06)&(t<voice_end+.26)
  envelope[window]=np.clip((t[window]-(voice_end+.10))/.16,0,1)*(payoff-cold_gain)+cold_gain
  return envelope
 if listicle:return np.ones(len(t))*float(style.get('listicle_game_gain_under_voice',.55))
 window=(t>=voice_offset-.06)&(t<voice_end+.26)
 envelope[window]=np.clip((t[window]-(voice_end+.10))/.16,0,1)*(payoff-intro)+intro
 return envelope

def crop_filter(crop,source):
 if not crop:return ''
 if len(crop)!=4 or any(not isinstance(x,int) for x in crop):raise ValueError('Crop must contain four integer pixel values')
 x,y,w,h=crop
 if x<0 or y<0 or w<=0 or h<=0 or x+w>source['width'] or y+h>source['height']:raise ValueError('Crop is outside source')
 return f'crop={w}:{h}:{x}:{y}'

def checklist_top(moment,source,default=325):
 if layout_for(moment,source)=='split':return max(default,GAME_TOP+40)
 if moment.get('framing')!='contain':return default
 crop=moment.get('crop');w,h=crop[2:] if crop else (source.get('width'),source.get('height'))
 if not w or not h:return default
 video_height=min(1920,1080*h/w)
 video_top=round((1920-video_height)/2)
 # A short, wide video leaves a clean band above it; keep the list out of the action.
 if video_height<900:return max(200,video_top-265)
 return max(default,video_top+10)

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

def build_listicle(project,moments,sources,config=None,title='5 THINGS I LEARNED'):
 """Reference-creator format: five items, no heading, no checklist, no credits."""
 if len(moments)!=5:raise ValueError('The listicle format requires exactly five items')
 kind=(config or {}).get('format') or 'listicle'
 return _build(project,moments,sources,{**(config or {}),'format':kind},title)

def _build(project,moments,sources,config=None,title='GTA 6 CRAZY MOMENTS',single=False):
 PROJECT=Path(project);ASSETS=PROJECT/'assets'
 style=workflow.load(ROOT/'house-style.json');voice_style=style['voice'];audio_style=style['audio']
 narration_mode=(config or {}).get('narration_mode','each_moment')
 ASSETS.mkdir(parents=True,exist_ok=True)
 shutil.copy2(ROOT/'node_modules'/'gsap'/'dist'/'gsap.min.js',ASSETS/'gsap.min.js')
 shutil.copy2(Path('C:/Windows/Fonts/impact.ttf'),ASSETS/'impact.ttf')
 shutil.copy2(ROOT/'assets'/'archivo-black.ttf',ASSETS/'archivo-black.ttf')
 if len(moments)!=(1 if single else 5):raise ValueError('Invalid moment count for selected format')
 if not sources:raise ValueError('Explicit inspected sources are required')
 ffmpeg=imageio_ffmpeg.get_ffmpeg_exe()
 html=[];timeline=[];edl=[];position=0
 cold=dict((config or {}).get('cold_open') or {})
 format_kind=(config or {}).get('format')
 five_things=format_kind=='listicle'
 explainer=format_kind=='explainer'
 listicle=five_things or explainer
 mute_source=bool((config or {}).get('source_audio')=='muted') or explainer or five_things
 opening=(config or {}).get('opening_narration','').strip()
 segments=[{**cold,'rank':0,'name':'Cold open','cold_open':True}] if cold else []
 segments+=list(moments)
 for i,m in enumerate(segments):
  is_cold=bool(m.get('cold_open'))
  extra=opening if (i==0 and not cold and not five_things) else ''
  m={**m,'narration':(extra+' '+m.get('narration','')).strip()}
  if m.get('cuts') and 'start' not in m:
   # Cold-open segments carry only explicit cuts, never a looser full-source trim.
   m={**m,'start':m['cuts'][0][0],'end':m['cuts'][-1][1]}
  source_only=not narration_enabled(narration_mode,i)
  if not source_only and not m.get('narration','').strip():raise ValueError('Required opening/moment narration is missing')
  s=sources[m['source']];length=round(sum(b-a for a,b in m['cuts']) if m.get('cuts') else m['end']-m['start'],3)
  face_crop=m.get('face_crop') or s.get('face_crop')
  if five_things:
   # Gameplay-only format: never render a streamer pane. Validation guarantees
   # the item crop excludes any observed facecam rectangle.
   face_crop=None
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
  if is_cold and not source_only and voice_end>length+.05:
   raise ValueError(f'Cold-open line runs {voice_end:.2f}s over {length:.2f}s of footage; shorten it so the line lands inside the hook')
  if five_things and not is_cold and not source_only and voice_end>length+.05:
   # A listicle item is one continuous beat: if the line runs past the clip end
   # it bleeds over the next item, which is exactly the drift the format must
   # refuse. The word budget is a guide; this is the measured line.
   raise ValueError(f'{m.get("name")} narration runs {voice_end:.2f}s over {length:.2f}s of footage; shorten it so the line stays inside the clip')
  if explainer and not source_only:
   # Wall-to-wall: the voice must cover the passage, not leave unexplained air.
   max_silence=float((config or {}).get('max_silence_seconds',1.2))
   if voice_duration>length+.05:
    raise ValueError(f'Explainer narration runs {voice_duration:.2f}s over {length:.2f}s of footage; shorten it so the chain does not drift')
   if length-voice_duration>max_silence:
    raise ValueError(f'Explainer narration leaves {length-voice_duration:.2f}s of unexplained footage; write the beat wall to wall')
  envelope=mix_envelope(t,voice_offset,voice_end,source_only=source_only,is_cold=is_cold,
                        listicle=five_things,muted=mute_source,audio_style=audio_style)
  fade=np.minimum(1,t/.018)*np.minimum(1,(length-t)/.025)
  # Quiet-ambience gain can lift a nearby transient above full scale. Preserve
  # it in float until a real limiter acts; PCM conversion must never clip it.
  unlimited=ASSETS/f'{m["rank"]}-game-audio-unlimited.wav'
  sf.write(str(unlimited),full*(envelope*np.maximum(0,fade))[:,None],sr,subtype='FLOAT')
  run([ffmpeg,'-y','-v','error','-i',unlimited,'-af','alimiter=limit=0.89:attack=3:release=80:level=0:latency=1','-ar','48000','-ac','2',game])
  if is_cold:
   sound_check={'passed':True,'cold_open':True,'native_audio':True}
  elif mute_source:
   # The creator is muted on purpose (listicle and explainer), so review the
   # voice we ship. The build later transcribes the finished export and refuses
   # a mismatch.
   sound_check=profile(voice,0,max(.2,voice_duration-.02))
   if not sound_check['passed']:raise ValueError(f'Narration failed audible checks: {sound_check}')
  elif listicle:
   # The line runs through the payoff, so check the item's whole native track
   # rather than a post-narration window that does not exist in this format.
   sound_check=profile(game,0,length-.02)
   if not sound_check['passed']:raise ValueError(f'Clip {m["name"]} failed audible-source checks: {sound_check}')
  else:
   sound_check=profile(game,voice_end+.3,length-.1)
   if not sound_check['passed']:raise ValueError(f'Clip {m["name"]} failed audible-source checks: {sound_check}')
   if voice_end+.3>=length:raise ValueError('Narration leaves no room for the original payoff')
  timing=f'data-start="{position:.3f}" data-duration="{length:.3f}"'
  fit='object-fit:contain;' if m.get('framing')=='contain' else ''
  layout=layout_for(m,s)
  if five_things:
   layout='full'
  # Centre the payoff, not the frame edge: measure the strongest motion in the
  # payoff window and turn it into the cover crop's object-position.
  focus=float(m.get('focus',50));focus_source='manifest'
  if m.get('focus_override') is not None:
   focus=float(m['focus_override']);focus_source='override'
  elif m.get('auto_center') is not False and m.get('framing')!='contain':
   window=m.get('payoff_window') or [length*.35,length*.6]
   begin=max(0.0,min(length-.5,float(window[0])))
   end=min(length,max(begin+.5,float(window[1])))
   box=(1080,GAME_HEIGHT) if layout=='split' else ((1080,1620) if single else (1080,1920))
   placed=framing.place(media_file,media_start+begin,end-begin,s['width'],s['height'],*box,face=face_crop)
   if placed:focus=placed['focus'];focus_source='auto'
  # Contained gameplay leaves top/bottom bars; a blurred still fills them.
  if m.get('framing')=='contain' and still.exists():
   html.append(f'<img class="clip backdrop" src="assets/{still.name}" {timing} data-track-index="0" aria-hidden="true">')
  html.append(f'<video id="gameplay-{i}" class="clip gameplay{" split" if layout=="split" else ""}" src="assets/{video.name}" {timing} data-track-index="0" muted playsinline style="{fit}object-position:{focus}% center"></video>')
  if face_crop:
   face=ASSETS/f'{m["rank"]}-facecam.mp4';face_filter=crop_filter(face_crop,s)
   if layout=='split':
    face_filter+=f',scale=1080:{FACE_HEIGHT}:force_original_aspect_ratio=increase,crop=1080:{FACE_HEIGHT}'
   run([ffmpeg,'-y','-v','error','-ss',str(media_start),'-t',str(length),'-i',media_file,'-an','-vf',face_filter,'-c:v','libx264','-crf','18','-preset','fast','-r','30',face])
   html.append(f'<video id="facecam-{i}" class="clip facecam{" split" if layout=="split" else ""}" src="assets/{face.name}" {timing} data-track-index="4" muted playsinline></video>')
  if m.get('content_label'):
   label=__import__('html').escape(m['content_label'])
   html.append(f'<div id="content-label-{i}" class="clip content-label" {timing} data-track-index="4">{label}</div>')
  html.append(f'<audio id="original-game-audio-{i}" src="assets/{game.name}" {timing} data-track-index="1" data-volume="0.9"></audio>')
  if not source_only:html.append(f'<audio id="clear-narration-{i}" src="assets/{voice.name}" data-start="{position+voice_offset:.3f}" data-duration="{voice_duration:.3f}" data-track-index="2" data-volume="0.9"></audio>')
  if not source_only:
   heard=speech_evidence.words(voice)
   for j,chunk in enumerate(style_reference.caption_chunks(style_reference.align_words(m['narration'],heard))):
    start=position+voice_offset+chunk['start'];duration=max(.18,chunk['end']-chunk['start'])
    cap_top=style_reference.caption_top(layout=='split')
    html.append(f'<div id="caption-{i}-{j}" class="clip wordcap" style="top:{cap_top}px" data-start="{start:.3f}" data-duration="{duration:.3f}" data-track-index="6">{__import__("html").escape(chunk["text"])}</div>')
    timeline.append(f'tl.fromTo("#caption-{i}-{j}",{{scale:.85,opacity:.45,color:"#a0a0a0"}},{{scale:1,opacity:1,color:"#ffffff",duration:.14,ease:"power2.out"}},{start:.3f});')
  panel_duration=length-0.5 if i==len(segments)-1 else length
  panel_top=checklist_top(m,s,(config or {}).get('checklist_top_px',style['checklist'].get('top_px',325)))
  if not single and not listicle and not is_cold:html.append(f'<div id="checklist-{i}" class="clip checklist" style="top:{panel_top}px" data-start="{position:.3f}" data-duration="{panel_duration:.3f}" data-track-index="3">{checklist(i-1,moments=moments)}</div>')
  if not listicle and not is_cold:html.append(f'<div id="source-{i}" class="clip source" {timing} data-track-index="4">Clip: {s["creator"]}</div>')
  if not single and not listicle and not is_cold:timeline.append(f'tl.fromTo("#checklist-{i} .active",{{x:-12}},{{x:0,duration:0.16,ease:"power2.out"}},{position:.3f});')
  edl.append({**m,'cold_open':is_cold,'timeline_start':position,'duration':length,'focus':focus,'focus_source':focus_source,'narration_duration':voice_duration,'narration_offset':voice_offset,'narration_present':not source_only,'creator':s['creator'],'source_url':s['url'],
              'original_audio_rms':rms,'original_audio_file':str(raw),'game_track':str(game),'narration_track':str(voice) if not source_only else None,'source_metadata':s.get('metadata',{}),'sound_check':sound_check})
  position+=length
 if not single and not listicle:html.append(f'<div id="checklist-complete" class="clip checklist" style="top:{panel_top}px" data-start="{position-.5:.3f}" data-duration="0.5" data-track-index="3">{checklist(len(moments)-1,True,moments)}</div>')
 document='''<!doctype html><html lang="en"><head><meta charset="utf-8"><script src="assets/gsap.min.js"></script><style>
@font-face{font-family:TigerDisplay;src:url('assets/impact.ttf') format('truetype');font-weight:100 900;font-style:normal;font-display:block}
@font-face{font-family:ArchivoBlack;src:url('assets/archivo-black.ttf') format('truetype');font-weight:400 900;font-style:normal;font-display:block}
*{box-sizing:border-box;margin:0}html,body,#root{width:1080px;height:1920px;overflow:hidden;background:#090b0e;font-family:Arial,sans-serif;color:#fff}#root{position:relative}
.backdrop{position:absolute;inset:0;width:1080px;height:1920px;object-fit:cover;filter:blur(26px);opacity:.28;z-index:0}
.gameplay{position:absolute;inset:0;width:1080px;height:1920px;object-fit:cover;z-index:2}
.facecam{position:absolute;right:30px;top:315px;width:330px;height:255px;object-fit:cover;z-index:4;border:3px solid #ff202f;border-radius:12px}
.facecam.split{left:0;right:auto;top:FACE_TOP;bottom:auto;width:1080px;height:FACE_HEIGHT;border:0;border-radius:0;object-fit:cover}
.gameplay.split{top:GAME_TOP;height:GAME_HEIGHT}
.scrim{position:absolute;inset:0;z-index:3;background:linear-gradient(#000d 0%,#0008 14%,#0000 34%,#0000 88%,#0005 100%);pointer-events:none}
.heading{position:absolute;left:30px;right:30px;top:42px;z-index:5;text-align:center;font-family:ArchivoBlack,Arial,sans-serif;font-style:italic;font-weight:900;letter-spacing:-.5px;color:#ffffff;-webkit-text-stroke:10px #050505;paint-order:stroke fill;text-shadow:0 7px 10px rgba(0,0,0,.8);line-height:1}
.heading .kicker{display:block;font-size:96px;color:#ffffff;margin-bottom:4px}
.heading .line{display:block;font-size:74px;color:#ffffff}
.heading .kw{color:#ff202f}
.checklist{position:absolute;left:36px;top:325px;width:470px;padding:10px 13px;border:0;border-radius:0;background:transparent;z-index:5}
.row{display:flex;align-items:center;gap:9px;height:47px;font-size:32px;white-space:nowrap;color:#fff;font-weight:700;text-shadow:0 2px 4px #000;-webkit-text-stroke:4px #000;paint-order:stroke fill}
.box{display:inline-flex;align-items:center;justify-content:center;width:28px;height:28px;flex-shrink:0;border:2px solid #79818e;border-radius:5px;font-size:19px}.number{width:28px;color:#c2cbd8}
.row.active{color:#ffd447;font-weight:900}.active .box{border-color:#ffd447;background:#ffd447;color:#111}.active .number{color:#ffd447}.done{color:#c6e9d9}.done .box{border-color:#68d69e;color:#68d69e}
.source{position:absolute;left:44px;bottom:42px;padding:7px 11px;border-radius:5px;background:#080b10cb;z-index:4;font-size:28px;color:#fff}
.content-label{position:absolute;left:44px;top:620px;z-index:5;font-size:36px;font-weight:900;color:#fff;-webkit-text-stroke:5px #000;paint-order:stroke fill}
.wordcap{position:absolute;left:0;right:0;top:1160px;height:86px;display:flex;align-items:center;justify-content:center;white-space:nowrap;z-index:6;font-family:ArchivoBlack,Arial,sans-serif;font-style:italic;font-weight:900;font-size:65px;line-height:1;letter-spacing:-.5px;color:#ffffff;text-transform:uppercase;-webkit-text-stroke:12px #000000;paint-order:stroke fill;text-shadow:0 7px 10px rgba(0,0,0,.8);transform-origin:center center;pointer-events:none}
</style></head><body><div id="root" data-composition-id="main" data-start="0" data-duration="DURATION" data-width="1080" data-height="1920" data-fps="30">
CONTENTS<div class="scrim"></div>HEADING</div>
<script>window.__timelines=window.__timelines||{};const tl=gsap.timeline({paused:true});ANIMATIONS window.__timelines.main=tl;tl.seek(0);</script></body></html>'''
 if config and 'checklist_top_px' in config:document=document.replace('left:36px;top:325px','left:36px;top:'+str(config['checklist_top_px'])+'px')
 if config and 'checklist_row_height_px' in config:document=document.replace('height:47px;font-size:32px','height:'+str(config['checklist_row_height_px'])+'px;font-size:32px')
 escape=__import__('html').escape
 heading=(config or {}).get('heading')
 if heading:
  line=style_reference.heading_html('',heading.get('keyword','CRAZY'),heading.get('suffix','MOMENTS')).strip()
  line_chars=len(heading.get('keyword','CRAZY'))+len(heading.get('suffix','MOMENTS'))+1
  line_size=74 if line_chars<=16 else (64 if line_chars<=21 else 54)
  head=('<div id="compilation-title" class="heading"><span class="kicker">'
        +escape(heading.get('prefix','TOP 5 GTA 6'))+f'</span><span class="line" style="font-size:{line_size}px">'
        +line+'</span></div>')
 elif listicle:
  head=''
 elif single:
  head=('<div id="compilation-title" class="heading"><span class="kicker">'
        +escape((config or {}).get('brand_kicker','GTA 6'))+'</span><span class="line">'
        +escape(title)+'</span></div>')
 else:
  head=('<div id="compilation-title" class="heading"><span class="kicker">TOP '
        +str(len(moments))+'</span><span class="line">'+escape(title)+'</span></div>')
 document=document.replace('HEADING',head)
 if single and layout_for(moments[0],sources[moments[0]['source']])!='split':
  document=document.replace('.gameplay{position:absolute;inset:0;width:1080px;height:1920px;', '.gameplay{position:absolute;left:0;top:300px;width:1080px;height:1620px;')
  document=document.replace('right:30px;top:315px;width:330px;height:255px','right:30px;top:auto;bottom:180px;width:330px;height:255px')
 for token,value in (('FACE_TOP',FACE_TOP),('FACE_HEIGHT',FACE_HEIGHT),('GAME_TOP',GAME_TOP),('GAME_HEIGHT',GAME_HEIGHT)):
  document=document.replace(token,f'{value}px')
 (PROJECT/'index.html').write_text(document.replace('DURATION',f'{position:.3f}').replace('CONTENTS','\n'.join(html)).replace('ANIMATIONS','\n'.join(timeline)),encoding='utf-8')
 display_title=title.title() if (single or five_things) else title if explainer else f'Top {len(moments)} {title.title()}'
 workflow.save(PROJECT/'meta.json',{'id':PROJECT.parent.name,'name':display_title+' — Local Review','width':1080,'height':1920,'fps':30,'duration':position})
 workflow.save(PROJECT/'hyperframes.json',{'media':{'autoProxy':True}})
 workflow.save(PROJECT/'edit-plan.json',{'title':display_title,'format':'explainer' if explainer else ('listicle' if five_things else ('single_clip' if single else 'top5')),'duration':position,'moments':edl,'private_review_only':True,'published':False,
                                      'source_audio':(config or {}).get('source_audio'),
                                       'audio_design':('Narration-only mix; the source creator voice is muted by contract.' if mute_source else 'Short foreground narration, original audio retained underneath, original sound at full focus for each payoff.')})
 (PROJECT/'sources.txt').write_text('\n'.join(f'{x["rank"]}. {x["name"]}\n{x["creator"]}\n{x["source_url"]}\nSource trim: {x["start"]}–{x["end"]} seconds\n' for x in edl),encoding='utf-8')
 print('Project ready:',PROJECT,'duration',position,flush=True)
 workflow.save(PROJECT/'house-style.json',style)
 return PROJECT

if __name__=='__main__':raise SystemExit('Use the workspace entry point: top5.py build EPISODE')
