"""Package the reusable code and AI instructions, excluding media and credentials."""
from pathlib import Path
import hashlib
import json
import zipfile

from workspace import ROOT
FILES=['START HERE.txt','AI HANDOFF.txt','AGENTS.md','Run Top 5.cmd','top5.py','house-style.json',
       'package.json','package-lock.json','requirements-top5-lock.txt',
       'top5/AI_START_HERE.txt','top5/README.txt','top5/PUBLISHING.txt','top5/SOCIAL-AUTOMATION.txt',
       'top5/social-credentials.example.json','top5/settings.json',
       'top5/episode.schema.json','top5/runtime-lock.json','top5/research-settings.json',
       'assets/archivo-black.ttf','assets/archivo-black-OFL.txt']

def main():
    files=[ROOT/name for name in FILES]
    files.extend((ROOT/'app').glob('*.py'))
    files.extend((ROOT/'app'/'social').glob('*.py'))
    files.extend((ROOT/'tests').glob('test_*.py'))
    vendor=ROOT/'vendor/reddit-universal-scraper/scraper'
    files.extend(vendor.rglob('*.py'))
    missing=[str(p) for p in files if not p.is_file()]
    if missing:raise ValueError('Kit source files missing: '+repr(missing))
    destination=ROOT/'exports'/'Top5 AI Workflow.zip';destination.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(destination,'w',compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('READ FIRST.txt',
            'This is the provider-neutral GTA 6 Top 5 operating kit and source code.\n'
            'Use the existing Y:\\GTA6 workspace with its installed .venv, models, node_modules and runtime-bin.\n'
            'Those large runtimes, active episodes, browser logins and private state are not in this archive.\n'
            'A different AI client needs workspace execution, web/media inspection and publishing browser/connector access.\n'
            'Read START HERE.txt, then top5/AI_START_HERE.txt. Run top5.py brief against the LIVE workspace.\n'
            'Live disk state is authoritative; this archive is not a snapshot of the latest episode/publication state.\n'
            'No passwords, tokens, browser cookies or paid-service credentials are included.\n')
        for file in files:archive.write(file,file.relative_to(ROOT).as_posix())
        manifest={file.relative_to(ROOT).as_posix():hashlib.sha256(file.read_bytes()).hexdigest() for file in files}
        archive.writestr('KIT FILE HASHES.json',json.dumps(manifest,indent=2))
    with zipfile.ZipFile(destination) as archive:
        if archive.testzip() is not None:raise RuntimeError('Kit integrity check failed')
    print(json.dumps({'file':str(destination),'files':len(files),'bytes':destination.stat().st_size,'sha256':hashlib.sha256(destination.read_bytes()).hexdigest()}))

if __name__=='__main__':main()
