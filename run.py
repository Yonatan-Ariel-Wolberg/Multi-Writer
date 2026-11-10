#!/usr/bin/env python3
"""
Convenience launcher for Multi-Writer.
Usage: python3 run.py [path/to/project_folder]
"""

import sys
import os

# Ensure package root is on sys.path
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

from multi_writer.app import main

if __name__ == "__main__":
    main()
