"""Stable workspace entry point. Production implementation lives in app/."""
from pathlib import Path
import runpy
import sys

APP=Path(__file__).resolve().parent/'app'
sys.path.insert(0,str(APP))

if __name__=='__main__':
    actions={'studio':'studio.py','runtime-check':'runtime_check.py','package':'package_kit.py','reedit':'reedit.py','clips':'clip_batches.py','pool':'content_pool.py','social':'social_cli.py','coverage':'source_coverage.py','discover':'discover.py','scan':'scan.py'}
    if len(sys.argv)>1 and sys.argv[1] in actions:
        script=APP/actions[sys.argv[1]];sys.argv=[str(script),*sys.argv[2:]]
        runpy.run_path(str(script),run_name='__main__')
    else:
        import top5_engine
        raise SystemExit(top5_engine.main() or 0)
else:
    import top5_engine
    sys.modules[__name__]=top5_engine
