"""
Multi-Writer — Module Entrypoint (`python3 -m multiwriter`)
======================================================================
Module:       multiwriter.__main__
Layer:        Dual-Engine Compiler
License:      MIT (Commercial-Safe, Clean-Room Open Source)
Dependencies: Python stdlib (sys); multiwriter.cli

Purpose:
    Enables invoking the Dual-Engine CLI directly via `python3 -m multiwriter`
    for all subcommands (`build`, `dual`, `audit`, `parity`).
"""

import sys

from multiwriter.cli import main


if __name__ == "__main__":
    sys.exit(main())
