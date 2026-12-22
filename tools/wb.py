#!/usr/bin/env python3
"""Entry point for the V3 assistive workbench."""
from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# Git Bash / CI expect UTF-8; Windows console default codepage would mangle
# Chinese output and break UTF-8 consumers. Binary blob output uses stdout.buffer.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from wb_lib.commands import main  # noqa: E402


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
