"""Optional real runtime checks, isolated from episode selection and publishing."""
from pathlib import Path
import argparse
import json
import top5_engine as top5

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--network',action='store_true');a=parser.parse_args()
    top5.runtime_environment();report={'doctor':top5.doctor(),'voice':top5.voice_test(),'downloads':[],'purpose':'Technical diagnostics only, not a selected episode or approval to publish.'}
    if a.network:
        local_reddit=top5.ROOT/'outputs/published/2026-11-18-flirting/research/reddit-lucia/source-av.mp4'
        samples=[('youtube','https://www.youtube.com/watch?v=_yl5ELcmugI',None),('instagram','https://www.instagram.com/p/DfkEaKvgeLz/',None),('x','https://x.com/jahlnfps/status/2123028741693608380',None)]
        if local_reddit.exists():samples.append(('reddit','https://www.reddit.com/r/GTA6slightlymoderated/s/c5iqKQS2qL',str(local_reddit)))
        for platform,url,local in samples:
            p=top5.ROOT/'diagnostics'/'runtime'/('download-'+platform);p.mkdir(parents=True,exist_ok=True)
            if not (p/'episode.json').exists():
                top5.write(p/'episode.json',{'version':1,'id':'runtime-check-'+platform,'theme':'crazy','title':'TECHNICAL CHECK ONLY','sources':[],'moments':[]})
                top5.write(p/'state.json',{'status':'diagnostic_only','detail':'Not a production episode; no publication permitted.'})
            try:
                source=top5.fetch(p,url,platform,local=local,creator='u/PsyC70wn (crosspost)' if local else None);evidence=top5.inspect(p,source['id'],0,min(8,source['duration']))
                report['downloads'].append({'platform':platform,'passed':True,'acquisition_mode':'previously saved public browser download import' if local else 'public yt-dlp download','source':str(p/'sources'/source['id']/'source.json'),'has_audio':source['has_audio'],'resolution':[source['width'],source['height']],'inspection':str(evidence)})
            except Exception as exc:report['downloads'].append({'platform':platform,'passed':False,'error':str(exc)})
            top5.write(top5.ROOT/'diagnostics/runtime/integration-report.json',report)
    report['passed']=report['doctor']['ready'] and report['voice']['passed'] and all(r['passed'] for r in report['downloads'])
    top5.write(top5.ROOT/'diagnostics/runtime/integration-report.json',report);print(json.dumps(report,ensure_ascii=True,indent=2));return 0 if report['passed'] else 1

if __name__=='__main__':raise SystemExit(main())
