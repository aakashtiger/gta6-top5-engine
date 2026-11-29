"""Machine hearing of the FINAL export, not an assertion of physical listening."""
from pathlib import Path
import json,re,hashlib,sys
from datetime import datetime,timezone
from difflib import SequenceMatcher
import numpy as np
import subprocess
import imageio_ffmpeg
from scipy.signal import correlate
import torch,whisper
import storage as workflow

from workspace import ROOT
PROJECT=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else None
RATE=16000

def decode(path):
    result=subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-v','error','-i',str(path),'-vn','-ac','1','-ar',str(RATE),'-f','f32le','-'],capture_output=True,check=True)
    return np.frombuffer(result.stdout,dtype=np.float32).copy()

def words(text):return re.sub('[^a-z0-9 ]','',text.lower()).split()

if __name__=='__main__':
    if PROJECT is None:raise SystemExit('Supply a project directory; normal production uses top5.py build EPISODE.')
    from audio_quality import profile
    mixed_wav=PROJECT/'finished-mix-review.wav'
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-y','-v','error','-i',str(PROJECT/'short.mp4'),'-vn','-ar','48000','-ac','2',str(mixed_wav)],check=True)
    torch.set_num_threads(4)
    plan=workflow.load(PROJECT/'edit-plan.json');audio=decode(PROJECT/'short.mp4')
    explainer=plan.get('format')=='explainer'
    listicle=plan.get('format')=='listicle' or explainer
    from whisper_runtime import load_local_whisper
    model=load_local_whisper()
    report={'method':'Local ASR and waveform comparison of final mixed soundtrack. No claim of direct human listening or speaker monitoring.',
            'export_sha256':hashlib.sha256((PROJECT/'short.mp4').read_bytes()).hexdigest(),
            'reviewed_at_utc':datetime.now(timezone.utc).isoformat(),
            'peak':float(np.max(np.abs(audio))),'rms':float(np.sqrt(np.mean(audio*audio))),'moments':[]}
    for item in plan['moments']:
        offset=item.get('narration_offset',.06)
        start=item['timeline_start']+offset
        end=item['timeline_start']+min(offset+item['narration_duration']+.20,item['duration'])
        fragment=audio[int(start*RATE):int(end*RATE)]
        narrated=item.get('narration_present',True)
        heard=model.transcribe(fragment,language='en',fp16=False,temperature=0,condition_on_previous_text=False)['text'].strip() if narrated else None
        score=SequenceMatcher(None,words(item['narration']),words(heard)).ratio() if narrated else None
        row={'rank':item['rank'],'name':item['name'],'expected_narration':item['narration'],'recognized_from_final_mix':heard,'narration_present':narrated,
             'narration_word_match':score}
        if item.get('cold_open'):
            # The 3 s hook has no post-narration window left to correlate. Check
            # that the whole hook is audible at native level instead; the mix
            # already keeps cold-open game audio un-ducked by design.
            length=min(3.0,item['duration'])
            row.update(original_sound_correlation=None,original_sound_window_sec=0,
                       cold_open_check='Whole-hook audibility; no post-narration gap for waveform correlation')
            row['finished_payoff_audibility']=profile(mixed_wav,item['timeline_start'],item['timeline_start']+length-.02)
            report['moments'].append(row);print(json.dumps(row),flush=True)
            continue
        if listicle:
            # The listicle and explainer mute the source creator by contract, so
            # there is no game-only gap to correlate: profile the narration
            # window the mix actually ships.
            muted = plan.get('source_audio') == 'muted'
            if explainer or muted:
                row.update(original_sound_correlation=None,original_sound_window_sec=0,
                           creator_voice_audible=False)
                if explainer:
                    row['explainer_check']='Narration-only mix; creator audio muted by contract; voice profiled wall to wall'
                if muted and not explainer:
                    row['listicle_check']='Narration-only mix; source creator voice muted by contract'
                row['finished_payoff_audibility']=profile(mixed_wav,item['timeline_start']+offset,
                                                          item['timeline_start']+offset+item['narration_duration']-.02)
            else:
                row.update(original_sound_correlation=None,original_sound_window_sec=0,
                           creator_voice_audible=False,
                           listicle_check='Whole-item audibility; commentary runs across the payoff')
                row['finished_payoff_audibility']=profile(mixed_wav,item['timeline_start']+.05,
                                                          item['timeline_start']+item['duration']-.02)
            report['moments'].append(row);print(json.dumps(row),flush=True)
            continue
        game=decode(item['game_track'])
        point=max(offset+item['narration_duration']+.7,item['duration']*.52)
        length=min(3,item['duration']-point-.15)
        expected=game[int(point*RATE):int((point+length)*RATE)]
        actual=audio[int((item['timeline_start']+point)*RATE):int((item['timeline_start']+point+length)*RATE)]
        match=correlate(actual,expected,mode='full',method='fft')
        center=len(expected)-1;max_lag=int(.06*RATE)
        similarity=float(np.max(match[max(0,center-max_lag):center+max_lag+1])/(np.linalg.norm(actual)*np.linalg.norm(expected)+1e-12))
        row.update(original_sound_correlation=similarity,original_sound_window_sec=length)
        row['finished_payoff_audibility']=profile(mixed_wav,item['timeline_start']+offset+item['narration_duration']+.3,item['timeline_start']+item['duration']-.1)
        report['moments'].append(row);print(json.dumps(row),flush=True)
    print('Transcribing complete finished soundtrack',flush=True)
    transcript=model.transcribe(audio,language='en',fp16=False,temperature=0,condition_on_previous_text=False)
    workflow.save(PROJECT/'finished-audio-transcript.json',{'text':transcript['text'],'segments':[{'start':s['start'],'end':s['end'],'text':s['text']} for s in transcript['segments']]})
    # A very short crop can lose a numeral or a verb ending. Retain its raw
    # score, and independently check the transcription with full audio context.
    complete=' '.join(words(transcript['text']))
    for row in report['moments']:
        row['exact_narration_in_full_transcript']=(' '.join(words(row['expected_narration'])) in complete) if row['narration_present'] else None
    report['passed']=all((not x['narration_present'] or x['narration_word_match']>=.72 or x['exact_narration_in_full_transcript'])
                         and (x['original_sound_correlation'] is None or x['original_sound_correlation']>=.75)
                         and x['finished_payoff_audibility']['passed'] for x in report['moments']) and report['peak']<.9999
    workflow.save(PROJECT/'audio-review.json',report)
    print('Final mixed-audio checks:',report['passed'],flush=True)
    if not report['passed']:raise SystemExit(1)
