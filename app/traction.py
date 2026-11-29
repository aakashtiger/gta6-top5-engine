"""Evidence-based reach and growth filters. Missing counters stay unknown."""
import math
import re
from datetime import datetime, timezone

DEFAULTS={
    'enabled':True,'gate_reach':False,'min_sample_minutes':30,'max_sample_hours':48,'max_metric_age_hours':6,
    'video':{'high_reach':25000,'early_reach':1000,'min_average_per_hour':500,'min_growth_per_hour':100},
    'likes':{'high_reach':5000,'early_reach':300,'min_average_per_hour':100,'min_growth_per_hour':20},
    'reddit':{'high_score':500,'high_comments':100,'early_score':50,'min_comments':5,'min_average_per_hour':20,'min_growth_per_hour':5},
    'twitch':{'high_reach':5000,'early_reach':500,'min_average_per_hour':20,'min_growth_per_hour':5}
}

def content_hold(item):
    title=item.get('title','')
    if re.search(r'\b(leaks?|leaked|fan.?made|AI.?generated|concept gameplay)\b',title,re.I):
        return 'Leak, concept or generated-footage lead; excluded from the GTA 6 shortlist'
    if re.search(r'\b(compilations?|montage|best\s+moments|best\s+of|funny\s+moments|'
                 r'wtf\s+and\s+funny|streamer\s+clips|moments\s*!|fails?\s*#|reposts?|'
                 r're-?uploads?|tiktok\s+compilation|streamer\s+reactions?)\b',title,re.I):
        return 'Third-party compilation/repost; not primary streamer or gameplay footage'
    legacy=re.search(r'\bgta\s*(?:v|5|iv|4)\b',title,re.I)
    current=re.search(r'\b(?:gta\s*(?:vi|6)|grand theft auto\s*(?:vi|6))\b',title,re.I)
    if (legacy and not current) or re.search(r'(?:whil(?:e|st).*wait.*gta\s*6|farewell\s+gta\s*(?:v|5))',title,re.I):
        return 'Legacy GTA footage or waiting-for-GTA-6 compilation, not a GTA 6 moment source'
    return None

def number(value, signed=False):
    if value is None or isinstance(value,bool):return None
    try:
        value=float(value)
        if not math.isfinite(value) or (value<0 and not signed):return None
        return int(value)
    except (TypeError,ValueError,OverflowError):return None

def metrics(views=None,likes=None,comments=None,score=None,observed_at=None,source=None):
    return {'views':number(views),'likes':number(likes),'comments':number(comments),'score':number(score,True),
            'observed_at':observed_at or datetime.now(timezone.utc).isoformat(),'source':source}

def stamp(value):
    if not value:return None
    try:
        result=datetime.fromisoformat(value.replace('Z','+00:00'))
        if result.tzinfo is None:return None
        return result.astimezone(timezone.utc)
    except (ValueError,TypeError,AttributeError):return None

def evaluate(item,history=(),rules=None,at=None):
    """Measure reach, but never let reach decide whether a real capture is usable.

    The user's rule: views are evidence, not a gate. A live stream airing now has
    no meaningful view velocity, and a genuine GTA 6 capture twelve hours old may
    legitimately be in the hundreds of views. Publication date and content policy
    gate a lead; reach only orders it. `gate_reach: true` restores the old hard
    filter for callers that explicitly want a reach-screened ranking.
    """
    config={**DEFAULTS,**(rules or {})}
    for group in ('video','likes','reddit','twitch'):
        config[group]={**DEFAULTS[group],**((rules or {}).get(group) or {})}
    gate=bool(config.get('gate_reach'))
    at=at or datetime.now(timezone.utc)
    current=item.get('metrics') or {}
    observed=stamp(current.get('observed_at'))
    publication=stamp(item.get('published_at'))
    base={'eligible':False,'state':'unknown','reason':'No public engagement counter available','rank':0.0,
          'metric':None,'count':None,'average_per_hour':None,'growth_per_hour':None,'sample_minutes':None}
    def advisory(state,reason,**extra):
        # Reach is recorded and ranked, never used as a veto.
        if gate:
            return {**base,'state':state,'reason':reason,**extra}
        count=extra.get('count') or 0
        rate=extra.get('growth_per_hour') or extra.get('average_per_hour')
        rank=math.log1p(max(0,count))*10+math.log1p(max(0,rate or 0))*4
        return {**base,'eligible':True,'state':state,'reason':reason,
                'rank':round(rank,3),**extra}
    if not observed or (at-observed).total_seconds()<0:
        return advisory('unmeasured','No public counter recorded; the publication date is the gate')
    if (at-observed).total_seconds()>config['max_metric_age_hours']*3600:
        return advisory('needs_refresh','Engagement measurement is stale; refresh before ranking')
    platform=item.get('platform');reddit=platform=='reddit'
    metric='score' if reddit and current.get('score') is not None else ('comments' if reddit else ('views' if current.get('views') is not None else 'likes'))
    count=number(current.get(metric),signed=metric=='score')
    if count is None:
        return advisory('unmeasured','No usable public counter; the publication date is the gate')
    age=(observed-publication).total_seconds()/3600 if publication else None
    if age is not None and age<0:
        return {**base,'reason':'Publication date is in the future'}
    average=count/max(age,.25) if age is not None else None
    base.update(metric=metric,count=count,average_per_hour=round(average,2) if average is not None else None)
    prior=[]
    for sample in history:
        when=stamp(sample.get('observed_at'))
        value=number(sample.get(metric),signed=metric=='score')
        if not when or value is None:continue
        elapsed=(observed-when).total_seconds()/3600
        if config['min_sample_minutes']/60<=elapsed<=config['max_sample_hours']:
            prior.append((when,value,elapsed,sample))
    rate=None
    if prior:
        when,previous,elapsed,sample=min(prior,key=lambda x:abs(x[2]-1))
        if count<previous and metric!='score':
            return {**advisory('counter_changed','Counter decreased; wait for a consistent new measurement'),
                    'metric':metric,'count':count}
        rate=(count-previous)/elapsed
        base.update(growth_per_hour=round(rate,2),sample_minutes=round(elapsed*60,1))
    # Twitch clip view counts are much smaller than YouTube's, so their own profile is required.
    profile='twitch' if platform=='twitch' else ('reddit' if reddit else ('video' if metric=='views' else 'likes'))
    thresholds=config[profile]
    floor=thresholds['min_growth_per_hour']
    comment_rate=0
    if reddit and prior:
        previous_comments=number(prior[0][3].get('comments'))
        current_comments=number(current.get('comments'))
        if current_comments is not None and previous_comments is not None:
            comment_rate=(current_comments-previous_comments)/prior[0][2]
    if rate is not None and rate<floor and not (reddit and comment_rate>=2):
        return advisory('stalled',f'Measured {metric} growth below {floor}/hour over {base["sample_minutes"]} minutes',
                        metric=metric,count=count,average_per_hour=base['average_per_hour'],
                        growth_per_hour=base['growth_per_hour'],sample_minutes=base['sample_minutes'])
    if reddit:
        high=(number(current.get('score'),True) or 0)>=thresholds['high_score'] or (number(current.get('comments')) or 0)>=thresholds['high_comments']
        early=(number(current.get('score'),True) or 0)>=thresholds['early_score'] and (number(current.get('comments')) or 0)>=thresholds['min_comments']
        early=early and average is not None and average>=thresholds['min_average_per_hour']
    else:
        high=count>=thresholds['high_reach']
        early=count>=thresholds['early_reach'] and average is not None and average>=thresholds['min_average_per_hour']
    growing=rate is not None and rate>=floor and (count>=(thresholds.get('early_score') if reddit else thresholds['early_reach']))
    if high or early or growing:
        state='growing' if growing else ('high_reach' if high else 'early_traction')
        reason=f'{count:,} public {metric}'
        reason+=f'; measured {rate:+,.0f}/hour' if rate is not None else '; growth unconfirmed (first or short-interval measurement)'
        rank=math.log1p(max(0,count))*10+math.log1p(max(0,rate or average or 0))*4
        return {**base,'eligible':True,'state':state,'reason':reason,'rank':round(rank,3)}
    return advisory('low_reach',f'{count:,} {metric}; below the reach floor, which is advisory only',
                    metric=metric,count=count,average_per_hour=base['average_per_hour'],
                    growth_per_hour=base['growth_per_hour'],sample_minutes=base['sample_minutes'])
