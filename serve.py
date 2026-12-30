#!/usr/bin/env python3
"""Starts the model on this PC only (127.0.0.1), through the guard. Settings: settings.env. Extra words go to llama-server."""
import os, pathlib, sys
HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import settings

s = settings.load()
def folder_of(build, name):
    found = sorted(pathlib.Path(s['BUILDS'], build).rglob(name))
    if not found: sys.exit(f'{name} is not in {s["BUILDS"]}/{build}: run get-build.sh {build}')
    return found[0].parent
server = folder_of(s['BUILD'], 'llama-server')
os.environ['LD_LIBRARY_PATH'] = f"{server}:{folder_of(s['CUDA_FROM'], 'libcudart.so*')}"
draft = [] if s['DRAFT'] == '0' else ['--spec-type', s['SPEC'], '--spec-draft-n-max', s['DRAFT'], '-ngld', '999', '-md', f"{s['MODELS']}/{s['DRAFTER']}"]
os.execv(sys.executable, [sys.executable, str(HERE / 'guard.py'), '--', str(server / 'llama-server'),
    '-m', f"{s['MODELS']}/{s['MODEL']}", '--alias', 'glimmer', '--host', '127.0.0.1', '--port', s['PORT'], '-ngl', '999', '-fa', 'on',
    '-c', s['CTX'], '-np', s['SLOTS'], '-b', '2048', '-ub', s['UB'], '-ctk', s['KV'], '-ctv', s['KV'],
    '--temp', '1.0', '--top-p', '0.95', '--top-k', '64', '--jinja', *draft, *s['EXTRA'].split(), *sys.argv[1:]])
