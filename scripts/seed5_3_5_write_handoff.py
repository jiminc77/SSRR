#!/usr/bin/env python3
import pathlib, subprocess, sys
ROOT=pathlib.Path('/home/jimin/Codex/Project-2')
raise SystemExit(subprocess.call([sys.executable, str(ROOT/'scripts/seed5_3_5_run_all.py')], cwd=str(ROOT)))
