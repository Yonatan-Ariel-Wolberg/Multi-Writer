"""
Multi-Writer — Typeset Studio: Dual-Engine Module Entrypoint (`-m multiwriter`)
==============================================================================
Module:       multiwriter.__main__
Layer:        Dual-Engine Compiler — CLI Entrypoint
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib (`sys`); `multiwriter.cli`

Purpose:
    Enables invoking the Dual-Engine CLI directly via `python3 -m multiwriter`
    for all subcommands (`build`, `dual`, `audit`, `parity`, `tex-cache`).

Security & Rootless Invariants:
    - Minimal rootless CLI bootstrap delegating straight to `multiwriter.cli.main`.

Key Exports:
    - Delegates to `multiwriter.cli.main`
"""

import sys

from multiwriter.cli import main


if __name__ == "__main__":
    sys.exit(main())
