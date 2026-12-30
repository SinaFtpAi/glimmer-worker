#!/usr/bin/env python3
"""Gives a local model a list of jobs. A machine check says right or wrong, so nobody has to read every answer.

python3 worker.py run [--together 3]       works until no job is waiting
python3 worker.py list                     every job and how it stands
python3 worker.py check <file>             is this job sheet complete?
python3 worker.py verdict <name> good|bad  what you found when you did look at a green one
python3 worker.py said <name>              its last words: what it changed, what the tests said, what it is unsure about
python3 worker.py score                    is it worth it? green without help, minutes, bad ones among those you looked at

A job is one file <JOBS>/<name>.md:
    folder: /full/path/of/a/git/worktree      (clean, and only for this job)
    check: command that must be green         (may stand several times; runs in the sandbox)
    check-outside: the same, outside the sandbox (for example tests with a database)
    prove: test command                       (optional: must be RED when the change is taken out again and only its tests stay)
    prove-outside: the same, outside the sandbox
    may-change: src/import test               (the job is red when another file changed)
    kind: bug fix                             (optional: one word or two; the score is counted per kind)
    after: other-name                         (optional: starts only when that job is green)
    ---
    the task text
A red check goes back to the worker with the raw error, at most ROUNDS times. Nothing is committed: <RESULTS>/<name>/change.diff.
"""
import concurrent.futures as cf, json, os, pathlib, re, shlex, signal, subprocess, sys, threading, time, urllib.request
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import settings

S, HOME = settings.load(), pathlib.Path.home()
JOBS, OUT = pathlib.Path(S['JOBS']), pathlib.Path(S['RESULTS'])
CHECKS = ('check', 'check-outside', 'prove', 'prove-outside')
KEYS = {'folder', 'kind', 'may-change', 'after', *CHECKS}
TEST_FILE = re.compile(r'(^|/)(tests?|__tests__|fixtures)/|[._]test\.|[._]spec\.|(^|/)test_')
QUIET = {**os.environ, 'CUDA_VISIBLE_DEVICES': '', 'GIT_OPTIONAL_LOCKS': '0'}
RULES = """

How you work here: read the named places first, and everyone who calls what you change. Keep your reading small.
Test first, see it fail, then change the code. Make the smallest change that fixes the cause; leave every other line as it is.
Run your own test file and those of the nearest users of the changed code: at most six files, named one by one, never a whole suite.
A test that was green before and is red now means your change is wrong.
No git command that writes, no installs, no change outside the named files, never loosen or skip a test, never write a test that cannot fail.
Never bend the product to please a test: if a test only passes with something a user would not want, the test is wrong. Stop and say so.
If something in this task is wrong or impossible, stop and say so instead of guessing. Before you stop, read the task once more, sentence by sentence.
End with three lines: what you changed, what the tests said, what you are unsure about."""
folder_locks, guard = {}, threading.Lock()

def read(path):
    head, _, text = path.read_text().partition('\n---\n')
    job = {'name': path.stem, 'text': text.strip(), **{c: [] for c in CHECKS}}
    for line in filter(str.strip, head.splitlines()):
        key, _, value = line.partition(':'); key, value = key.strip(), value.strip()
        if key not in KEYS: raise ValueError(f'{path.name}: unknown line "{key}"')
        if key in CHECKS: job[key].append(value)
        else: job[key] = value
    if not job['text']: raise ValueError(f'{path.name}: no task text after the line ---')
    if not (job['check'] or job['check-outside']): raise ValueError(f'{path.name}: no check, so nobody would notice a fault')
    folder = pathlib.Path(job.get('folder', ''))
    if not job.get('folder') or not (folder / '.git').exists(): raise ValueError(f'{path.name}: folder is not a git worktree')
    if folder.name in S['FORBID'].split(): raise ValueError(f'{path.name}: not in {folder.name}')
    if not job.get('may-change'): raise ValueError(f'{path.name}: may-change is missing')
    return job

def state(name):
    f = OUT / name / 'result.json'
    return json.loads(f.read_text()) if f.exists() else {'state': 'waiting'}
def write(name, **more):
    (OUT / name).mkdir(parents=True, exist_ok=True)
    f = OUT / name / 'result.json'; tmp = f.with_suffix('.new'); tmp.write_text(json.dumps(more, indent=1)); tmp.replace(f)

def git(folder, *words): return subprocess.check_output(['git', '-C', folder, *words], text=True, env=QUIET)
def changed(folder): return {l[3:].split(' -> ')[-1].strip('"') for l in git(folder, 'status', '--porcelain', '-uall').splitlines()}

def sandbox(folder):
    """The worker sees its folder and its tools; of the rest of the home folder nothing."""
    store = git(folder, 'rev-parse', '--path-format=absolute', '--git-common-dir').strip()
    box = ['bwrap', '--ro-bind', '/', '/', '--dev', '/dev', '--proc', '/proc', '--tmpfs', '/tmp', '--tmpfs', '/run/user', '--tmpfs', str(HOME), '--setenv', 'UV_CACHE_DIR', '/tmp/uv']
    for way, names in (('--ro-bind', S['SHOW']), ('--bind', S['KEEP'])):
        for n in names.split():
            if (HOME / n).exists(): box += [way, str(HOME / n), str(HOME / n)]
    return [*box, '--bind', folder, folder, '--ro-bind', store, store, '--die-with-parent', '--unshare-pid', '--chdir', folder]

def sh(cmd, cwd, out, limit):
    """Runs a command with its whole family; returns the exit code, or None when it took too long."""
    p = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, env=QUIET, start_new_session=True)
    try: return p.wait(limit)
    except subprocess.TimeoutExpired: os.killpg(p.pid, signal.SIGTERM); p.wait(); return None

def server_up(wait=0):
    end = time.time() + wait
    while S['SERVER']:
        try: urllib.request.urlopen(S['SERVER'], timeout=5); break
        except OSError:
            if time.time() >= end: return False
            time.sleep(5)
    return True

def ask(job, box, session, message, log):
    """One turn of the worker. A turn the server did not live through is no answer of the model: it goes on when the server is back."""
    code = None
    for _ in range(3):
        if not server_up(int(S['SERVER_WAIT_S'])): raise RuntimeError(f"the model server is not there ({S['SERVER']})")
        with open(log, 'w') as f:
            code = sh([*box, *shlex.split(S['HARNESS']), *(['--session', session] if session else []), message], job['folder'], f, int(S['WORK_LIMIT_S']))
        text = log.read_text(errors='replace')
        lost = not server_up() or '"provider.transport"' in text
        if session is None:
            found = re.search(r'"sessionID":\s*"([^"]+)"', text); session = found and found[1]
        if not lost: break
        message = 'The connection was lost for a moment. Go on with the task where you stopped.' if session else message
    return code, session

def run_check(cmd, box, folder, out):
    with open(out / 'check.txt', 'w') as f: code = sh([*box, 'bash', '-c', cmd], folder, f, int(S['CHECK_LIMIT_S']))
    return code, (out / 'check.txt').read_text(errors='replace')[-6000:]

def prove(job, files, box, out):
    """Takes the change out, leaves its tests, and wants red. Green would mean: the new tests test nothing."""
    code_files = sorted(f for f in files if not TEST_FILE.search(f))
    if not code_files: return ''
    if len(code_files) == len(files): return 'You wrote no test. Add one that is red without your change.'
    patch = out / 'without-tests.diff'; patch.write_text(git(job['folder'], 'diff', '--binary', '--', *code_files))
    subprocess.run(['git', '-C', job['folder'], 'apply', '-R', str(patch)], check=True, env=QUIET)
    try: codes = [run_check(c, way, job['folder'], out)[0] for key, way in (('prove', box), ('prove-outside', [])) for c in job[key]]
    finally: subprocess.run(['git', '-C', job['folder'], 'apply', str(patch)], check=True, env=QUIET)
    if None in codes: return 'The test took too long without your change.'
    return '' if any(codes) else 'Your new tests are also green WITHOUT your change, so they test nothing. Write a test that is red without it.'

def judge(job, box, out):
    """Returns '' when everything is right, or the text that goes back to the worker."""
    folder, files = job['folder'], changed(job['folder']); allowed = job['may-change'].split()
    if not files: return 'No file changed. Do the task, or say clearly why it cannot be done.'
    foreign = sorted(f for f in files if not any(f == a or f.startswith(a.rstrip('/') + '/') for a in allowed))
    if foreign: return 'You changed files that this task does not allow. Undo exactly these changes: ' + ', '.join(foreign)
    git(folder, 'add', '-N', '--', *sorted(f for f in files if (pathlib.Path(folder) / f).exists()))
    for place in ('check', 'check-outside'):
        for cmd in job[place]:
            code, text = run_check(cmd, box if place == 'check' else [], folder, out)
            if code != 0: return f'`{cmd}` ended with {code}:\n{text}'
    return prove(job, files, box, out) if job['prove'] or job['prove-outside'] else ''

def last_words(log):
    """The end of the worker's answer. Its last line says what it is unsure about: read that before anything else."""
    text = ''
    for line in log.read_text(errors='replace').splitlines():
        try: event = json.loads(line)
        except ValueError: continue
        if isinstance(event, dict) and event.get('type') == 'text': text = (event.get('part') or {}).get('text', '') or text
    return text.strip()[-1200:]

def work(job):
    name, folder = job['name'], job['folder']; out = OUT / name; out.mkdir(parents=True, exist_ok=True)
    with guard: lock = folder_locks.setdefault(folder, threading.Lock())
    with lock:
        before = changed(folder)
        if before: return write(name, state='needs you', why=f'the folder already has changes: {sorted(before)[:5]}')
        start, box, session, message, tokens = time.time(), sandbox(folder), None, job['text'] + RULES, 0
        for turn in range(1, int(S['ROUNDS']) + 2):
            write(name, state='running', turn=turn, since=time.strftime('%F %T'))
            log = out / f'turn-{turn}.jsonl'
            code, session = ask(job, box, session, message, log)
            for line in log.read_text(errors='replace').splitlines():
                try: event = json.loads(line)
                except ValueError: continue
                if not isinstance(event, dict): continue
                tokens += (event.get('part') or {}).get('tokens', {}).get('output', 0) if event.get('type') == 'step_finish' else 0
            red = judge(job, box, out) if code == 0 else f'the worker ended with {code}'
            if not red: break
            (out / f'red-{turn}.txt').write_text(red)
            message = 'The check outside your session is red. Find the cause and fix it; do not change the check.\n\n' + red
        (out / 'change.diff').write_text(git(folder, 'diff'))
        write(name, state='red' if red else 'green', turns=turn, minutes=round((time.time() - start) / 60, 1), kind=job.get('kind', 'other'), written=tokens, said=last_words(log), files=sorted(changed(folder)), why=red[:600], folder=folder)

def score():
    """Trust is earned per kind of work: many green at the first try, and none bad among those somebody looked at."""
    rows = [r for f in OUT.glob('*/result.json') if (r := json.loads(f.read_text()))['state'] in ('green', 'red')]
    print(f'{"kind":20} jobs green first-try minutes looked-at bad')
    for kind in [*sorted({r['kind'] for r in rows}), 'ALL']:
        some = [r for r in rows if kind in (r['kind'], 'ALL')]; green = [r for r in some if r['state'] == 'green']
        print(f"{kind:20} {len(some):4} {len(green):5} {sum(r['turns'] == 1 for r in green):9} {sum(r['minutes'] for r in some):7.0f} "
              f"{sum('verdict' in r for r in green):9} {sum(r.get('verdict') == 'bad' for r in green):3}")

def main():
    todo = sys.argv[1:]
    if todo[:1] == ['check'] and len(todo) == 2: read(pathlib.Path(todo[1])); return print('complete')
    if todo == ['score']: return score()
    if todo[:1] == ['said'] and len(todo) == 2: return print(state(todo[1]).get('said', 'nothing yet'))
    if todo[:1] == ['verdict'] and len(todo) == 3 and todo[2] in ('good', 'bad') and state(todo[1])['state'] == 'green': return write(todo[1], **{**state(todo[1]), 'verdict': todo[2]})
    if todo == ['list']:
        for p in sorted(JOBS.glob('*.md')): s = state(p.stem); print(f'{p.stem:32} {s["state"]:10} {s.get("minutes", "")} {str(s.get("why", ""))[:90]}')
        return
    if todo[:1] != ['run']: sys.exit(__doc__)
    together = int(todo[todo.index('--together') + 1]) if '--together' in todo else 1
    running, seen = {}, set()
    with cf.ThreadPoolExecutor(together) as pool:
        while True:
            for p in sorted(JOBS.glob('*.md')):
                if p.stem in seen or state(p.stem)['state'] in ('green', 'red', 'needs you') or len(running) >= together: continue
                try: job = read(p)
                except ValueError as e: write(p.stem, state='needs you', why=str(e)); seen.add(p.stem); continue
                first = state(job['after'])['state'] if job.get('after') else 'green'
                if first in ('red', 'needs you'): write(p.stem, state='needs you', why=f'{job["after"]} is not green'); seen.add(p.stem); continue
                if first != 'green' or any(j['folder'] == job['folder'] for j in running.values()): continue
                seen.add(p.stem); running[pool.submit(work, job)] = job
            if not running: break
            for f in cf.wait(running, timeout=20, return_when=cf.FIRST_COMPLETED).done:
                job = running.pop(f)
                if f.exception(): write(job['name'], state='needs you', why=f'{type(f.exception()).__name__}: {f.exception()}')
    ended = '; '.join(f'{n}: {state(n)["state"]}' for n in sorted(seen)) or 'nothing was waiting'
    print(ended)
    if S['WHEN_DONE'] and seen: subprocess.run([*shlex.split(S['WHEN_DONE']), f'The local queue is through. {ended}. Results: {OUT}'])
if __name__ == '__main__': main()
