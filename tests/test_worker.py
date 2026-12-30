"""Tests of the queue with a fake worker, no model and no card: python3 -m unittest discover tests"""
import json, os, pathlib, subprocess, sys, tempfile, unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
GOOD = "sed -i 's/a - b/a + b/' calc.py; printf 'from calc import add\\nassert add(2, 2) == 4\\n' > test_calc.py"
EMPTY = "sed -i 's/a - b/a + b/' calc.py; printf 'assert 1 == 1\\n' > test_calc.py"

class Queue(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=pathlib.Path.home() / '.cache'); self.addCleanup(self.tmp.cleanup)
        t = pathlib.Path(self.tmp.name); self.repo, self.jobs, self.out = t / 'repo', t / 'jobs', t / 'out'
        self.repo.mkdir(); self.jobs.mkdir()
        (self.repo / 'calc.py').write_text('def add(a, b): return a - b\n'); (self.repo / 'other.py').write_text('x = 1\n')
        for c in (['init', '-q'], ['add', 'calc.py', 'other.py'], ['-c', 'user.name=t', '-c', 'user.email=t@example.test', 'commit', '-qm', 'start']):
            subprocess.run(['git', '-C', self.repo, *c], check=True)
    def run_job(self, first, again='true', prove=True, sheet=None, server=''):
        """The fake worker does `first` in its first turn and `again` after a red check."""
        fake = self.repo.parent / 'fake.sh'
        fake.write_text(f'echo \'{{"type":"step_finish","sessionID":"s1","part":{{"tokens":{{"output":5}}}}}}\'\nif [ "$1" = --session ]; then {again}; else {first}; fi\n')
        (self.jobs / 'one.md').write_text(sheet or f'folder: {self.repo}\ncheck: python3 -B test_calc.py\n' + ('prove: python3 -B test_calc.py\n' if prove else '') + 'may-change: calc.py test_calc.py\n---\nAdd is wrong.\n')
        env = {**os.environ, 'JOBS': str(self.jobs), 'RESULTS': str(self.out), 'HARNESS': f'bash {fake}', 'WHEN_DONE': '', 'SERVER': server, 'SHOW': str(self.repo.parent.relative_to(pathlib.Path.home())), 'KEEP': ''}
        subprocess.run([sys.executable, ROOT / 'worker.py', 'run'], env=env, check=True, capture_output=True, text=True, timeout=60)
        return json.loads((self.out / 'one/result.json').read_text())
    def test_right_change_is_green_and_stays(self):
        r = self.run_job(GOOD + '; echo \'{"type":"text","part":{"text":"Unsure: nothing"}}\''); self.assertEqual(r['said'], 'Unsure: nothing'); self.assertEqual((r['state'], r['turns'], r['written']), ('green', 1, 5)); self.assertIn('a + b', (self.repo / 'calc.py').read_text())
    def test_empty_test_is_caught(self):
        r = self.run_job(EMPTY); self.assertEqual(r['state'], 'red'); self.assertIn('WITHOUT your change', r['why']); self.assertIn('a + b', (self.repo / 'calc.py').read_text())
    def test_empty_test_is_repaired_in_the_second_turn(self):
        r = self.run_job(EMPTY, GOOD); self.assertEqual((r['state'], r['turns']), ('green', 2))
    def test_foreign_file_is_red(self):
        r = self.run_job(GOOD + '; echo y >> other.py'); self.assertEqual(r['state'], 'red'); self.assertIn('other.py', r['why'])
    def test_nothing_done_is_red(self): self.assertEqual(self.run_job('true')['state'], 'red')
    def test_worker_sees_and_writes_only_its_folder(self):
        with tempfile.NamedTemporaryFile(dir=pathlib.Path.home()) as secret:   # visible to the worker = it changes a file it must not
            r = self.run_job(GOOD + f'; touch ../escaped; test -e {secret.name} && echo y >> other.py; true')
        self.assertEqual(r['state'], 'green', r); self.assertFalse((self.repo.parent / 'escaped').exists())
    def test_lost_connection_is_repeated_and_not_counted(self):
        r = self.run_job('echo \'{"type":"error","sessionID":"s1","error":{"type":"provider.transport"}}\'', GOOD); self.assertEqual((r['state'], r['turns']), ('green', 1))
    def test_missing_server_stops_the_job(self):
        self.addCleanup(os.environ.pop, 'SERVER_WAIT_S', None); os.environ['SERVER_WAIT_S'] = '0'
        r = self.run_job(GOOD, server='http://127.0.0.1:9/health'); self.assertEqual(r['state'], 'needs you'); self.assertIn('server', r['why'])
    def test_score_counts_per_kind(self):
        self.run_job(GOOD)
        env = {**os.environ, 'RESULTS': str(self.out)}
        subprocess.run([sys.executable, ROOT / 'worker.py', 'verdict', 'one', 'bad'], env=env, check=True)
        lines = subprocess.check_output([sys.executable, ROOT / 'worker.py', 'score'], env=env, text=True).splitlines()
        self.assertEqual(lines[1].split(), ['other', '1', '1', '1', '0', '1', '1'])
    def test_sheet_without_a_check_does_not_start(self):
        r = self.run_job(GOOD, sheet=f'folder: {self.repo}\nmay-change: calc.py\n---\nx\n'); self.assertEqual(r['state'], 'needs you'); self.assertIn('no check', r['why'])
if __name__ == '__main__': unittest.main()
