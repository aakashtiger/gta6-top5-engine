"""Studio package bootstrap.

The modules inside Studio are plain scripts that import each other by bare name
(`import paths`, `import jobs`). Putting `app/` on the path here means the same
files work both from tests and when uvicorn imports `studio.api`.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'app'
STUDIO = Path(__file__).resolve().parent
for entry in (APP, STUDIO):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))
