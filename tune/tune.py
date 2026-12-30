"""Tries settings one after the other and writes every number to results.jsonl.
python3 tune.py <round> ...     rounds: see ROUNDS. Nothing else may use the card meanwhile (the guard waits).
One change at a time, controls between the candidates: runs differ by 5 to 10 % by themselves."""
import concurrent.futures as cf, json, os, pathlib, re, signal, subprocess, sys, threading, time, urllib.request

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import settings
SETTINGS = settings.load()
CODE = pathlib.Path(SETTINGS['CODE'])   # a folder with much source code, for the long texts
PORT = 8081
URL = f'http://127.0.0.1:{PORT}'
ROUNDS = {   # name, what differs from settings.env, what is measured
 'read': [(f'read-ub{u}', dict(UB=u), 'lookup 120000') for u in (512, 128, 64, 32)],
 'full': [(f'full-ub{u}', dict(UB=u), 'lookup 240000') for u in (64, 512, 32)],
 'draft': [(f'draft-{d}', dict(DRAFT=d), 'write tools') for d in (0, 2, 4, 7)],
 'slots': [(f'slots-{n}', dict(SLOTS=n), f'crowd {n}') for n in (1, 2, 3, 4)],
 # speed only: nothing here changes what the model answers
 'speed': [(f'speed-{n}', e, 'panel') for n, e in (
   ('a', {}), ('oldbuild', dict(BUILD='b13840')), ('draft7', dict(DRAFT=7)), ('bs', dict(EXTRA='-bs')), ('b', {}),
   ('prob', dict(EXTRA='--spec-draft-sampling probabilistic')), ('draft7-pmin', dict(DRAFT=7, EXTRA='--spec-draft-p-min 0.3')),
   ('prio', dict(EXTRA='--prio 2 --poll 100')), ('c', {}))],
 'prob': [(f'prob-draft{d}{x}', dict(DRAFT=d, EXTRA='--spec-draft-sampling probabilistic'), 'panel tools') for d, x in ((4, ''), (3, ''), (5, ''), (7, ''), (4, '-again'))],
 # one pool of memory shared by the workers (-kvu) against a fixed part for each
 'pool': [(f'pool-{n}', dict(SLOTS=n, EXTRA='-kvu'), f'crowd {n}') for n in (2, 3, 4)],
 'pool-prob': [(f'pool-prob-{n}{x}', dict(SLOTS=n, EXTRA='-kvu' + e), f'crowd {n}') for n, x, e in ((4, '', ' --spec-draft-sampling probabilistic'), (4, '-control', ''), (3, '', ' --spec-draft-sampling probabilistic'))],
 # the setup before the tuning, measured the same way as the winner
 'before': [('before', dict(BUILD='b13368', SPEC='draft-dflash', CTX=65536, SLOTS=1, UB=512, EXTRA=''), 'panel tools'), ('after-one', {}, 'panel tools')],
 # only starts the server and reads the card: what does each saving free? The desktop needs room too
 'memory': [(f'memory-{n}', e, '') for n, e in (('base', {}), ('draft-kv-q8', dict(EXTRA='-kvu --spec-draft-sampling probabilistic -ctkd q8_0 -ctvd q8_0')),
   ('draft-ub32', dict(EXTRA='-kvu --spec-draft-sampling probabilistic --spec-draft-n-ubatch 32')), ('ctx-229k', dict(CTX=229376)), ('ctx-196k', dict(CTX=196608)), ('slots-3', dict(SLOTS=3)))],
# everything on exactly the settings of settings.env
 'final': [('final', {}, 'lookup 120000 crowd 4 panel tools soak 120000')],
}

NOW = {'SLOTS': 1}
def post(path, body, timeout=1800):
    req = urllib.request.Request(URL + path, json.dumps(body).encode(), {'content-type': 'application/json'})
    return json.load(urllib.request.urlopen(req, timeout=timeout))
def card():
    out = subprocess.check_output(['nvidia-smi', '--query-gpu=memory.used,temperature.gpu,power.draw', '--format=csv,noheader,nounits'], text=True)
    return [round(float(x)) for x in out.split(',')]
TASKS = ['Write a TypeScript function that merges overlapping time ranges, with five vitest tests.',
         'Write a Python class for a persistent job queue in one JSON file, safe against a crash while writing, with tests.',
         'Write a TypeScript parser for SRT subtitles with clear errors that name the line, with tests.',
         'Write a Python script that compares two folders by content and prints what is missing, with tests.']
def ask(text, n=900, **more):
    return post('/v1/chat/completions', {'model': 'glimmer', 'max_tokens': n, 'messages': [{'role': 'user', 'content': text}], **more})

def lookup(tokens):
    r = subprocess.run([sys.executable, str(HERE / 'lookup.py'), str(tokens), '60', URL], capture_output=True, text=True, timeout=1500)
    return json.loads(r.stdout) if r.returncode == 0 else {'error': r.stderr[-300:]}
def write():
    speeds = [ask(t)['timings']['predicted_per_second'] for t in TASKS]
    return {'write_per_s': round(sum(speeds) / len(speeds), 1), 'each': [round(s) for s in speeds]}
def panel():
    """Eight fixed answers: four short questions, four after 30K tokens of real code. Speed = all words / all writing time."""
    code = ''
    for f in sorted(p for p in CODE.rglob('*') if p.suffix in ('.ts', '.py', '.go', '.rs', '.js', '.c') and not {'node_modules', 'dist', '.git'} & set(p.parts)):
        code += f'// {f.name}\n{f.read_text(errors='replace')}\n'
        if len(code) > 105_000: break
    out = {}
    for name, before in (('short', ''), ('deep', code[:105_000] + '\n\nThe code above is the project. ')):
        t = [ask(before + q, seed=7)['timings'] for q in TASKS]
        out[name + '_per_s'] = round(sum(x['predicted_n'] for x in t) / sum(x['predicted_ms'] for x in t) * 1000, 1)
        out[name + '_each'] = [round(x['predicted_per_second']) for x in t]
        out[name + '_taken'] = round(sum(x.get('draft_n_accepted', 0) for x in t) / max(1, sum(x.get('draft_n', 0) for x in t)), 2)
        out[name + '_read'] = t[0]['prompt_n']
    return out
def soak(tokens):
    """Others lost the server on long texts with the drafter on (llama.cpp issue 36051): five fresh long texts of code, one after
    the other, while the other slots write all the time. Every fact must be found and the server must live."""
    rows, stop, side = [], threading.Event(), []
    def busy(i):
        while not stop.is_set():
            try: side.append(ask(TASKS[i % 4])['usage']['completion_tokens'])
            except Exception as e: side.append(f'{type(e).__name__}'); return
    others = [threading.Thread(target=busy, args=(i,)) for i in range(NOW['SLOTS'] - 1)]
    for t in others: t.start()
    for i in range(5):
        r = subprocess.run([sys.executable, str(HERE / 'long.py'), str(tokens)], capture_output=True, text=True, timeout=1500, env={**os.environ, 'GLIMMER_URL': URL, 'SEED': str(100 + i), 'CODE': str(CODE)})
        rows.append(json.loads(r.stdout) if r.returncode == 0 else {'found': 0, 'error': r.stderr[-200:]})
        rows[-1]['degrees'] = card()[1]; print('  soak', json.dumps(rows[-1]), flush=True)
        if r.returncode: break
    stop.set(); [t.join() for t in others]
    return {'soak_ok': f"{sum('error' not in x for x in rows)}/5", 'soak_facts': f"{sum(x['found'] for x in rows)}/25", 'soak_rows': rows,
            'others_done': sum(isinstance(x, int) for x in side), 'others_failed': [x for x in side if not isinstance(x, int)]}
def tools(n=24):
    """Broken tool calls: the arguments must be the exact path we ask for."""
    tool = [{'type': 'function', 'function': {'name': 'read', 'description': 'Read a file', 'parameters': {'type': 'object', 'required': ['filePath', 'offset'],
             'properties': {'filePath': {'type': 'string'}, 'offset': {'type': 'integer'}}}}}]
    good = 0
    for i in range(n):
        path = f'/home/user/projects/.worktrees/app-{i}/packages/server/src/import/local-state/part-{i * 37}.test.ts'
        r = ask(f'Read the file {path} from line {i * 11 + 1}.', 1500, tools=tool)
        try:
            args = json.loads(r['choices'][0]['message']['tool_calls'][0]['function']['arguments'])
            good += args == {'filePath': path, 'offset': i * 11 + 1}
        except (KeyError, IndexError, TypeError, ValueError): pass
    return {'tool_calls_right': f'{good}/{n}'}
def crowd(n):
    start = time.time()
    with cf.ThreadPoolExecutor(n) as pool: out = list(pool.map(lambda i: ask(TASKS[i % 4]), range(n * 2)))
    took = time.time() - start; tokens = sum(r['usage']['completion_tokens'] for r in out)
    return {'together_per_s': round(tokens / took, 1), 'each_per_s': round(tokens / took / n, 1)}

def one(name, env, todo):
    env = {k: str(v) for k, v in {**{k: SETTINGS[k] for k in ('BUILD', 'CTX', 'SLOTS', 'UB', 'KV', 'DRAFT', 'SPEC', 'EXTRA')}, **env, 'PORT': PORT}.items()}
    log = open(HERE / f'{name}.log', 'w')
    job = subprocess.Popen([sys.executable, str(HERE.parent / 'serve.py')], env={**os.environ, **env}, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    row = {'name': name, **env}; NOW['SLOTS'] = int(env['SLOTS'])
    try:
        for _ in range(180):
            if job.poll() is not None: raise RuntimeError('server ended')
            try: urllib.request.urlopen(URL + '/health', timeout=2); break
            except OSError: time.sleep(1)
        row['card_mb_empty'] = card()[0]
        words = todo.split()
        while words:
            what = words.pop(0)
            row.update({'lookup': lookup, 'crowd': crowd, 'soak': soak}[what](int(words.pop(0))) if what in ('lookup', 'crowd', 'soak') else {'write': write, 'tools': tools, 'panel': panel}[what]())
        row['card_mb'], row['degrees'], row['watt'] = card()
    except Exception as e: row['error'] = f'{type(e).__name__}: {e}'[:300]
    finally:
        if job.poll() is None: os.killpg(job.pid, signal.SIGTERM); job.wait(40)
        log.close(); row['guard'] = (re.findall(r'guard: .*', (HERE / f'{name}.log').read_text(errors='replace')) or [''])[-1]
    with open(HERE / 'results.jsonl', 'a') as f: f.write(json.dumps(row) + '\n')
    print(json.dumps({k: v for k, v in row.items() if k not in ('PORT', 'card')}), flush=True)
    time.sleep(4)

if not sys.argv[1:] or any(a not in ROUNDS for a in sys.argv[1:]): sys.exit(__doc__ + '\n' + ' '.join(ROUNDS))
for r in sys.argv[1:]:
    for item in ROUNDS[r]: one(*item)
