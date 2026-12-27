"""The viewer of the runs. Its modules import the harness's scripts by name, so the directory of those goes on the path here."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / ".claude" / "scripts"))
