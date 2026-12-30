"""Runnable demo: PYTHONPATH=src python3 examples/demo.py"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from mini_index.cli import run_demo  # noqa: E402

if __name__ == "__main__":
    run_demo()
