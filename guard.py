#!/usr/bin/env python3
"""Runs one graphics card job with a guard: python3 guard.py -- <command>

One job at a time (the others wait). The job is stopped when the card gets too hot, when its memory is nearly full, or when
the BAR1 window is full (256 MB on many cards and shared with the desktop: a full one can freeze the whole PC).
When the guard itself is told to stop, the job stops too. Limits: GUARD_* in settings.env.
"""
import fcntl, os, signal, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import settings

def card():
    out = subprocess.run(['nvidia-smi', '-q', '-d', 'MEMORY,TEMPERATURE'], capture_output=True, text=True, timeout=10).stdout
    part, v = '', {}
    for line in out.splitlines():
        name, _, value = line.partition(':'); name = name.strip()
        if name in ('FB Memory Usage', 'BAR1 Memory Usage'): part = name.split()[0]
        elif name == 'Used' and part: v[part] = int(value.split()[0]); part = ''
        elif name == 'GPU Current Temp': v['temp'] = round(float(value.split()[0]))
    return v['BAR1'], v['FB'], v['temp']

def main():
    args = sys.argv[1:]; s = settings.load()
    if args[:1] == ['--max-bar1']: s['GUARD_BAR1_MB'] = args[1]; args = args[2:]
    if args[:1] == ['--']: args = args[1:]
    if not args: sys.exit(__doc__)
    limits = [int(s['GUARD_BAR1_MB']), int(s['GUARD_MEMORY_MB']), int(s['GUARD_DEGREES'])]
    lock = open(s['GUARD_LOCK'], 'w'); fcntl.flock(lock, fcntl.LOCK_EX)
    if card()[0] > limits[0]: sys.exit('guard: the BAR1 window is already over the limit, not started')
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP): signal.signal(sig, lambda n, _: sys.exit(128 + n))
    job = subprocess.Popen(args, env={k: v for k, v in os.environ.items() if k != 'CUDA_VISIBLE_DEVICES'}, start_new_session=True)
    top, why = [0, 0, 0], ''
    try:
        while job.poll() is None and not why:
            now = card(); top = [max(a, b) for a, b in zip(top, now)]
            why = ', '.join(f'{name} {n}' for name, n, limit in zip(('BAR1 MB', 'card memory MB', 'degrees'), now, limits) if n > limit)
            if not why: time.sleep(0.15)
    finally:
        if job.poll() is None:
            os.killpg(job.pid, signal.SIGTERM)
            try: job.wait(10)
            except subprocess.TimeoutExpired: os.killpg(job.pid, signal.SIGKILL); job.wait()
    print(f'guard: most used BAR1 {top[0]} MB, card memory {top[1]} MB, {top[2]} degrees' + (f'; STOPPED: {why}' if why else ''), file=sys.stderr)
    sys.exit(75 if why else job.returncode)
main()
