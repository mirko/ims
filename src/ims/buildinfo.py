"""Source revision of this IMS installation.

`pip install .` bakes the git revision into the wheel as a generated
`ims/_buildinfo.py` (see setup.py) - installed trees are not git
checkouts, so the value must be captured at build time. A development
checkout has no generated file and asks git directly. When neither
source yields anything (tarball build without the env override, git
missing), `revision()` returns None and the UI simply omits it.
"""

import subprocess
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def revision() -> str | None:
    """Short git revision of this build, or None if unknown."""
    try:
        from ims._buildinfo import REVISION  # generated at build time
    except ImportError:
        pass
    else:
        if REVISION:
            return REVISION
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=Path(__file__).resolve().parent,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() or None
