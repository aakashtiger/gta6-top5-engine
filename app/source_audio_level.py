"""Lift real low-level ambience slightly; never generate replacement sound."""
import numpy as np

def lift_quiet_ambience(samples,rate):
    hop=max(1,int(rate*.5));centers=[];gains=[]
    for start in range(0,len(samples),hop):
        block=samples[start:start+hop]
        rms=float(np.sqrt(np.mean(block*block)))
        # Genuine quiet ambience only. Zero/silent blocks stay zero/silent.
        gain=min(2.0,max(1.0,10**(-34/20)/rms)) if rms>10**(-48/20) else 1.0
        centers.append(start+len(block)/2);gains.append(gain)
    envelope=np.interp(np.arange(len(samples)),centers,gains)
    return samples*envelope[:,None]
