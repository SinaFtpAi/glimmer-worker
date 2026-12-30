"""Does the model still find facts in a long text? CODE=<folder with much source code> python3 long.py <tokens> ... (server must run)
Fills the context with real code, hides five facts in it, asks for them in one answer, then lets it write much about the same text."""
import json, os, random, subprocess, sys, time, urllib.request
from pathlib import Path

URL = os.environ.get('GLIMMER_URL', 'http://127.0.0.1:8080')
SEED = int(os.environ.get('SEED', 7))   # another seed = other code in another order, so nothing comes from the cache
ROOT = Path(os.path.expanduser(os.environ['CODE']))
WORDS = ['copper', 'violet', 'harbor', 'lantern', 'maple']

def post(path, body):
    req = urllib.request.Request(URL + path, json.dumps(body).encode(), {'content-type': 'application/json'})
    return json.load(urllib.request.urlopen(req, timeout=3000))

def card():
    return subprocess.check_output(['nvidia-smi', '--query-gpu=memory.used,memory.free', '--format=csv,noheader'], text=True).strip()

files = sorted(p for p in ROOT.rglob('*') if p.suffix in ('.ts', '.tsx', '.js', '.py', '.go', '.rs', '.c', '.cpp', '.java') and p.is_file() and not {'node_modules', 'dist', '.git'} & set(p.parts))
random.Random(SEED).shuffle(files)
for want in map(int, sys.argv[1:]):
    text, size = [], 0
    for p in files:
        body = f'// FILE {p.relative_to(ROOT)}\n{p.read_text(errors='replace')}'
        text.append(body); size += len(body)
        if size > want * 4.5: break
    toks = post('/tokenize', {'content': '\n'.join(text)})['tokens'][:want - 3000]
    rnd = random.Random(want + SEED)
    facts = {w: rnd.randint(10000, 99999) for w in WORDS}
    step = len(toks) // 5
    parts = []
    for i, (w, n) in enumerate(facts.items()):
        cut = toks[i * step:(i + 1) * step]; half = rnd.randint(len(cut) // 10, len(cut) * 9 // 10)
        parts += [post('/detokenize', {'tokens': cut[:half]})['content'], f'\n// The secret number of {w} is {n}.\n',
                  post('/detokenize', {'tokens': cut[half:]})['content']]
    ask = '\n\nIn the code above, five comments give a secret number for: ' + ', '.join(WORDS) + '. Answer only with JSON {"word": number}.'
    t = time.time()
    talk = [{'role': 'user', 'content': ''.join(parts) + ask}]
    r = post('/v1/chat/completions', {'model': 'glimmer', 'temperature': 0.2, 'max_tokens': 2500, 'messages': talk})
    out = r['choices'][0]['message'].get('content') or ''
    ti = r.get('timings', {})
    # a second question on the same text, with much writing: this is where the drafter crashed for others (issue 36051)
    talk += [{'role': 'assistant', 'content': out}, {'role': 'user', 'content': 'Now explain in detail what the last file above does and write three tests for it.'}]
    again = post('/v1/chat/completions', {'model': 'glimmer', 'max_tokens': 1500, 'messages': talk}).get('timings', {})
    print(json.dumps({'tokens': r['usage']['prompt_tokens'], 'found': sum(str(n) in out for n in facts.values()), 'of': 5, 'seconds': round(time.time() - t),
          'read_per_s': round(ti.get('prompt_per_second', 0)), 'write_per_s': round(again.get('predicted_per_second', 0)), 'again_read': again.get('prompt_n'), 'again_written': again.get('predicted_n'), 'card_used_free': card()}), flush=True)
