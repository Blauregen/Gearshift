"""Notice when Gearshift itself was updated on disk while it runs.

`./install.sh`, `makepkg -si` or a distro update replace the package files, but a running
service (or a GUI kept alive in the tray) would go on running the old code until it is
restarted. Both watch the files' modification times and restart once they have settled.
"""
from __future__ import annotations

import os
import sys

PKG_DIR = os.path.dirname(os.path.abspath(__file__))


def code_stamp(root: str = PKG_DIR) -> float:
    """Newest modification time of the package's Python files (0 if none can be read)."""
    newest = 0.0
    for dirpath, dirnames, files in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != "__pycache__"]
        for f in files:
            if f.endswith(".py"):
                try:
                    newest = max(newest, os.stat(os.path.join(dirpath, f)).st_mtime)
                except OSError:
                    pass
    return newest


class UpdateWatch:
    """check() turns True once the code changed and then stayed the same for one more
    check, so a restart never lands in the middle of an install."""

    def __init__(self, root: str = PKG_DIR):
        self.root = root
        self.started = code_stamp(root)
        self._seen = None

    def changed(self) -> bool:
        """The code on disk differs from what this process started with."""
        now = code_stamp(self.root)
        return bool(now) and now != self.started

    def check(self) -> bool:
        now = code_stamp(self.root)
        if not now or now == self.started:
            self._seen = None
            return False
        settled = now == self._seen
        self._seen = now
        return settled


def restart_self(extra_args: list[str] | None = None, drop: list[str] | None = None) -> None:
    """Replace this process with a fresh start of the same command (minus `drop`)."""
    # orig_argv keeps "-m gearshift.daemon" and interpreter flags; argv would lose them
    args = [a for a in getattr(sys, "orig_argv", [sys.executable] + sys.argv)[1:] if a not in (drop or [])]
    os.execv(sys.executable, [sys.executable] + args + list(extra_args or []))
