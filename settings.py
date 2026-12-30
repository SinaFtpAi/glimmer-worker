"""One place for all settings: settings.env, then settings.local.env (yours, not in git), then the environment."""
import os, pathlib

HERE = pathlib.Path(__file__).resolve().parent

def load():
    found = {}
    for name in ('settings.env', 'settings.local.env'):
        if not (HERE / name).exists(): continue
        for line in (HERE / name).read_text().splitlines():
            line = line.split(' #')[0].strip()
            if line and not line.startswith('#'):
                key, _, value = line.partition('='); found[key.strip()] = value.strip()
    return {k: os.path.expanduser(os.environ.get(k, v)) for k, v in found.items()}
