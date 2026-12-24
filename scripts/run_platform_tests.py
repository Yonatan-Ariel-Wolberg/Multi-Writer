#!/usr/bin/env python3
"""
Multi-Writer — Cross-OS Platform Unit Test Runner with Per-Test Watchdog
========================================================================
License:      MIT — Commercial-Safe, Rootless Open Source
Dependencies: Python stdlib only (`argparse`, `faulthandler`, `os`, `sys`, `time`, `unittest`)

Purpose:
    Executes `unittest` discovery over `tests/` with unbuffered live test-name
    logging and a per-test `faulthandler` watchdog so any real-PySide6 offscreen
    modal hang or thread deadlock aborts deterministically with a complete
    all-thread Python stack trace instead of stalling CI runners silently.
"""

from __future__ import annotations

import argparse
import faulthandler
import os
import sys
import time
import unittest
from typing import Any, List, Optional


class _WatchdogTestResult(unittest.TextTestResult):
    """TextTestResult that flushes each test name immediately and arms a per-test watchdog."""

    def __init__(self, stream: Any, descriptions: bool, verbosity: int, timeout_s: float = 90.0) -> None:
        super().__init__(stream, descriptions, verbosity)
        self._timeout_s = max(5.0, float(timeout_s))
        self._active_test_id: str = ""
        self._test_start_ts: float = 0.0

    def startTest(self, test: unittest.TestCase) -> None:
        self._active_test_id = test.id()
        self._test_start_ts = time.monotonic()
        if self.showAll:
            # Emit a complete newline-terminated line so line-buffered CI viewers show the active test immediately.
            self.stream.write(f"[RUN] {self._active_test_id}\n")
            self.stream.flush()
        faulthandler.dump_traceback_later(self._timeout_s, repeat=False, file=sys.stderr, exit=True)
        super().startTest(test)

    def stopTest(self, test: unittest.TestCase) -> None:
        faulthandler.cancel_dump_traceback_later()
        try:
            from tests.qt_test_helpers import sweep_orphan_qt_widgets

            sweep_orphan_qt_widgets()
        except Exception as exc:
            sys.stderr.write(f"[WARN] Qt widget sweep after {self._active_test_id} failed: {exc}\n")
        super().stopTest(test)
        self.stream.flush()


class _WatchdogTestRunner(unittest.TextTestRunner):
    """TextTestRunner wiring `_WatchdogTestResult` with configurable per-test timeout."""

    def __init__(self, *args: Any, timeout_s: float = 90.0, **kwargs: Any) -> None:
        self._timeout_s = float(timeout_s)
        super().__init__(*args, **kwargs)

    def _makeResult(self) -> unittest.TestResult:
        return _WatchdogTestResult(self.stream, self.descriptions, self.verbosity, timeout_s=self._timeout_s)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run Multi-Writer platform unit test suite with per-test watchdog.")
    parser.add_argument("--start-dir", default="tests", help="Test discovery directory (default: tests)")
    parser.add_argument("--pattern", default="test_*.py", help="Test filename glob (default: test_*.py)")
    parser.add_argument("--timeout", type=float, default=90.0, help="Per-test watchdog timeout in seconds (default: 90)")
    parser.add_argument("-v", "--verbosity", type=int, default=2, help="unittest verbosity level (default: 2)")
    args = parser.parse_args(argv)

    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)

    start_path = os.path.join(repo_root, args.start_dir)
    if start_path not in sys.path:
        sys.path.insert(0, start_path)

    faulthandler.enable(file=sys.stderr, all_threads=True)

    loader = unittest.defaultTestLoader
    suite = loader.discover(start_dir=start_path, pattern=args.pattern, top_level_dir=start_path)
    runner = _WatchdogTestRunner(stream=sys.stderr, verbosity=args.verbosity, timeout_s=args.timeout)
    result = runner.run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
