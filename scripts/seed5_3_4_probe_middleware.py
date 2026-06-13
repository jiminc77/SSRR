#!/usr/bin/env python3
import json, pathlib
ROOT=pathlib.Path('/home/jimin/Codex/Project-2')
print((ROOT/'artifacts/px4_execution/seed5_3_4_backend_readiness.json').read_text())
