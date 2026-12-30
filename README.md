# glimmer-worker

A local coding worker on one 16 GB graphics card: settings that were measured, a guard for the card, and a queue where a machine check decides what is right.

Model: [Muse Glimmer 1.5 30B, Ora 3.1 bit](https://huggingface.co/oracomputing/Muse-Glimmer-1.5-30B-Ora-GGUF) with its DFlash-2 drafter, on [llama.cpp](https://github.com/ggml-org/llama.cpp). Harness: [OpenCode](https://opencode.ai).

## What the tuning brought

RTX 4070 Ti SUPER 16 GB, Linux, 31 December 2026. All rows are in `tune/results.jsonl`.

| | Before | After |
|---|---|---|
| Workers at once | 1 | 4 in one shared memory pool |
| Writing, all together | 83 tokens/s | **229 tokens/s** |
| Writing, one alone | 83 tokens/s | 89 tokens/s (51 without the drafter) |
| Writing, one alone after 26K tokens of code | 81 tokens/s | 79 tokens/s |
| Context | 64K | 224K shared, each worker safe to about 130K |
| Facts found in a 120K list | did not fit; 51 of 60 with the usual reading step | **60 of 60** |
| Card | 13.5 GB | 14.5 GB, 74 °C at most |

"Before" is build b13368 with a 64K context, one worker and a reading step of 512. Both were measured with the same questions. The gain is in several workers and in the memory; one worker alone is hardly faster.

Crash test: five fresh texts of 117K tokens while three other workers kept writing. All 25 hidden facts found, no failed request.

Coding exam: seven real past faults of a private TypeScript and Python project, each decided by a hidden test. **6 of 7 right** with the new setup and the working rules of `worker.py`, 5 of 7 with the old setup and shorter rules. One run each, so read it as "not worse", not as a law. It took 2.5 to 10 minutes per fault.

### What helped

- **`-ub 64`** instead of 512. With a long context llama.cpp on CUDA loses facts ([issue 35562](https://github.com/ggml-org/llama.cpp/issues/35562)); a small reading step helps. The price: reading at 1,025 instead of 1,503 tokens/s.
- **`-kvu`**, one memory pool for all workers: 217 instead of 168 tokens/s with four.
- **`--spec-draft-sampling probabilistic`**: +7 % for one worker, +6 % for four. The big model still approves every token.
- **Draft length 4.** 2, 3, 5 and 7 were slower or equal.

### What did not help

Sampling on the card (`-bs`), higher process priority, longer drafts with a minimum probability, the build of the same evening (b13842 against b13840).

### What to know

- **Leave room for the desktop.** A pool of 256K also ran, but used 14.8 GB. When the desktop needed a little more, the guard stopped the server in the middle of the work. 224K and `-ctkd q8_0 -ctvd q8_0` leave about 0.5 GB below the guard's limit.
- Four workers share 224K, so for coding jobs that each read 60K to 100K, run three together (`--together 3`).
- Above about 130K tokens it starts to forget, also with `-ub 64`: 46 of 60 facts at 240K. `-ub 32` finds 55 and reads at 538 tokens/s.
- Others report that this model with this drafter can crash llama.cpp on very long texts ([36051](https://github.com/ggml-org/llama.cpp/issues/36051)). It did not happen here, without a vision projector and below 130K. If it happens to you, set `DRAFT=0`.

## Start

You need Linux, an NVIDIA card with 16 GB, Python 3.11 or newer, `bwrap`, `git` and OpenCode.

```bash
./get-build.sh b13842        # llama.cpp for CUDA 13.5, checksum tested; puts it beside the script
```

The CUDA runtime is a second file of the same release, `cudart-llama-<build>-bin-ubuntu-cuda-13.5-x64.tar.gz`. Unpack it into the folder of the build. Put the two model files into one folder. Write your own paths into `settings.local.env`:

```text
MODELS=~/models/glimmer
BUILDS=~/glimmer-worker
CODE=~/projects
```

```bash
python3 serve.py             # the server, only for this PC: 127.0.0.1:8080
python3 worker.py check examples/job.md
python3 worker.py run --together 3
python3 worker.py score
```

Copy the provider from `examples/opencode.json` into your OpenCode settings. Its limit makes a worker tidy its memory at 128K. `examples/glimmer.service` is a systemd user unit.

## The parts

| File | What it does |
|---|---|
| `settings.env` | Every setting, one place |
| `serve.py` | Starts the server through the guard |
| `guard.py` | One card job at a time; stops it above 84 °C, 15,000 MB or a full BAR1 window |
| `worker.py` | The queue: sandbox, check, proof, at most three repairs, waits for a lost server, score per kind of work |
| `GUIDE.md` | How to work with a small model: which jobs, how to write them, when to trust it |
| `tune/` | The measurements; run them on your own card |
| `tests/` | Tests of the queue with a fake worker: `python3 -m unittest discover tests` |

The method of the tuning (one change at a time, controls in between, a long-text test before a setting counts) follows [inference-optimisation-skill](https://github.com/sybil-solutions/inference-optimisation-skill).

MIT license.
