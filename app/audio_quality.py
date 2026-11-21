"""Measure audible content per short window, not just whether a track exists."""
import numpy as np
import soundfile as sf

def profile(path,start=0,end=None):
 x,sr=sf.read(str(path),always_2d=True)
 x=x[int(start*sr):int(end*sr) if end is not None else len(x)]
 if not len(x):return {'passed':False,'reason':'Empty sound window'}
 # Stereo power prevents opposite-phase channels from hiding signal.
 levels=[float(20*np.log10(np.sqrt(np.mean(a*a))+1e-10)) for a in np.array_split(x,max(1,round(len(x)/sr*2))) if len(a)]
 quiet=sum(v < -40 for v in levels)/len(levels)
 peak=float(np.max(np.abs(x)))
 stereo_rms=float(np.sqrt(np.mean(x*x)))
 mono_rms=float(np.sqrt(np.mean(np.mean(x,axis=1)**2)))
 mono_loss=float(20*np.log10((mono_rms+1e-10)/(stereo_rms+1e-10)))
 return {'passed':quiet<=.15 and np.median(levels)>-30 and peak<.9999 and mono_loss>=-12,'quiet_fraction':quiet,'mono_fold_down_loss_db':mono_loss,
         'median_half_second_rms_db':float(np.median(levels)),'quietest_half_second_rms_db':min(levels),'peak':peak,'duration':len(x)/sr,'window_db':levels}
