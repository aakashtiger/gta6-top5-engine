"""Editorial gates separate interesting moments from merely popular uploads."""
VERSION=2
RUBRIC={
 'surprise':'An unexpected reversal, absurd escalation, impossible-looking recovery or distinctly bizarre NPC response; ordinary driving/crashes score at most 2.',
 'payoff':'A visible or clearly audible consequence, not a promise in the caption.',
 'clarity':'Understandable setup and payoff without external lore or a long explanation.',
 'novelty':'A distinctive event; routine traffic, generic ragdolls, pretty graphics and ordinary mission failure score at most 2.',
 'crop_readability':'The crucial subjects and consequence remain visible together in the intended vertical framing.'}

def evaluate(moment):
 q=moment.get('quality') or {}; scores=q.get('scores') or {}
 if q.get('version')!=VERSION:return {'eligible':False,'reason':'Needs current editorial review','score':0}
 try:values={k:float(scores.get(k,0)) for k in RUBRIC}
 except (ValueError,TypeError):return {'eligible':False,'reason':'Invalid scores','score':0}
 total=sum(values.values())
 eligible=(all(0<=v<=5 for v in values.values()) and total>=21 and values['surprise']>=4 and values['payoff']>=4
           and values['novelty']>=4 and values['clarity']>=4 and values['crop_readability']>=4
           and bool(q.get('setup')) and bool(q.get('payoff')) and bool(q.get('why_unexpected'))
           and q.get('audio_payoff_verified') is True)
 return {'eligible':eligible,'score':total,'reason':'Distinct surprising event with payoff and sound' if eligible else 'Below the crazy-moments standard; find another event'}

def validate_selection(moments):
 if len(moments)!=5:raise ValueError('A Top 5 needs five distinct events')
 if any(not evaluate(m)['eligible'] for m in moments):raise ValueError('A selected moment fails editorial quality')
 urls=[m.get('source_url') or m.get('source') for m in moments]
 if len(set(urls))!=len(urls):raise ValueError('Use five different source clips, not five parts of one upload')
