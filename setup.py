# pyproject.toml remains the single source of packaging truth; this file
# exists only to hook build_py and bake the source revision into the
# wheel as ims/_buildinfo.py (an installed site-packages tree cannot ask
# git). The file is written into the BUILD tree only - a development
# checkout stays clean and ims.buildinfo falls back to calling git.
#
# Revision source, in order:
#   1. $IMS_SOURCE_REVISION - for builds from tarballs without .git
#      (e.g. distro packaging, which knows the revision it fetched)
#   2. git rev-parse --short HEAD
# If neither yields one, no _buildinfo.py is written.

import os
import subprocess

from setuptools import setup
from setuptools.command.build_py import build_py


def _revision():
    rev = os.environ.get("IMS_SOURCE_REVISION", "").strip()
    if rev:
        return rev
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() or None


class build_py_with_revision(build_py):
    def run(self):
        super().run()
        # editable installs (pip install -e) copy nothing into build_lib -
        # writing there raised FileNotFoundError - and a live checkout must
        # not freeze a revision anyway: ims.buildinfo asks git directly
        if getattr(self, "editable_mode", False):
            return
        rev = _revision()
        if rev:
            path = os.path.join(self.build_lib, "ims", "_buildinfo.py")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("# generated at build time - see setup.py\n")
                fh.write(f"REVISION = {rev!r}\n")


setup(cmdclass={"build_py": build_py_with_revision})
