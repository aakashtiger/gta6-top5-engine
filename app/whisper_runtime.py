"""Load existing Whisper weights locally; never download into the system drive."""
from pathlib import Path
import shutil

from workspace import ROOT

def load_local_whisper():
    import whisper
    import torch
    torch.set_num_threads(4)
    target=ROOT/'models'/'whisper'/'base.en.pt'
    if not target.exists():
        existing=Path.home()/'.cache'/'whisper'/'base.en.pt'
        if not existing.is_file():raise RuntimeError('Local Whisper base.en weights are missing. Restore/install them at '+str(target)+'; no automatic C: download was attempted.')
        target.parent.mkdir(parents=True,exist_ok=True);temporary=target.with_suffix('.pt.tmp');shutil.copy2(existing,temporary);temporary.replace(target)
    # Passing a real filename uses the installed local model; it does not invoke
    # Whisper's named-model downloader or its default ~/.cache directory.
    return whisper.load_model(str(target),device='cpu')
