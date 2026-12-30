"""Hard memory test: a long list of look-alike lines `K-12345 = 678`, then ask for single ones.
python3 lookup.py <list tokens> [lookups] [server address]. Ordinary text hides this fault, a list shows it."""
import json, random, re, subprocess, sys, time, urllib.request

URL = sys.argv[3] if len(sys.argv) > 3 else 'http://127.0.0.1:8080'
def post(path, body):
    req = urllib.request.Request(URL + path, json.dumps(body).encode(), {'content-type': 'application/json'})
    return json.load(urllib.request.urlopen(req, timeout=3600))

want, asks = int(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 60
rnd = random.Random(want)
keys = rnd.sample(range(10000, 99999), 60000)
lines = [f'K-{k} = {rnd.randint(100, 999)}' for k in keys]
per = len(post('/tokenize', {'content': '\n'.join(lines[:1000])})['tokens']) / 1000
lines = lines[:int(want / per)]
text = '\n'.join(lines) + '\n'
t = time.time()
first = post('/completion', {'prompt': text, 'n_predict': 1, 'temperature': 0, 'cache_prompt': True})
read = time.time() - t
right = [0, 0, 0, 0]; total = [0, 0, 0, 0]
for i in sorted(rnd.sample(range(len(lines)), asks)):
    key, value = lines[i].split(' = ')
    out = post('/completion', {'prompt': text + key + ' =', 'n_predict': 6, 'temperature': 0, 'cache_prompt': True})['content']
    q = i * 4 // len(lines); total[q] += 1
    right[q] += bool(re.match(rf'\s*{value}\b', out))
card = subprocess.check_output(['nvidia-smi', '--query-gpu=memory.used,memory.free', '--format=csv,noheader'], text=True).strip()
print(json.dumps({'tokens': first['tokens_evaluated'], 'right': sum(right), 'of': asks, 'by_quarter': [f'{a}/{b}' for a, b in zip(right, total)],
                  'read_seconds': round(read), 'read_per_s': round(first['tokens_evaluated'] / read), 'card': card}), flush=True)
