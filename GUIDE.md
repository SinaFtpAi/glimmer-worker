# Working with a small local model

How to get work from a 30B model on one graphics card that nobody has to check line by line. It holds for any model of this size; the numbers are for Muse Glimmer 1.5 30B on an RTX 4070 Ti SUPER (16 GB).

## The idea

A small model writes good code when the job is small and exact. It fails quietly when the job is wide or vague: it still reports success. So a machine check decides, not the report. If you must read every answer, do not use a local model for that job.

## Which jobs to give

| Give | Keep for a stronger model |
|---|---|
| One goal, one place, with a test that can say right or wrong | Design, wide changes, anything with an open question |
| Follow a pattern that already exists in the project | The first piece of a new pattern |
| Tests for existing behavior, moves, renames, error texts, small faults with a known cause | A fault nobody has understood yet |
| Many similar jobs, one after the other through the night | Security, money, deleting data |

Trust is earned per kind of work. `worker.py score` counts it. Look closely at the first five green jobs of a kind. If none was bad, look at one in five. If two were bad, make the check stronger or stop giving that kind.

**Read its last line first** (`worker.py said <name>`). It must say what it is unsure about. In our exam it missed two faults with the new working rules, and both times this line named exactly the missing part. That one line costs seconds; the whole diff costs minutes.

## How to write a job

1. **One goal** that fits in one sentence. A job with six goals took this model an hour; the same work in small pieces took 5 to 13 minutes each.
2. **Name the places:** files, functions, line numbers. It then spends its memory on the work and not on the search.
3. **Say what must stay:** the special cases the code treats on purpose. It likes to simplify them away.
4. **Decide every open question yourself.** It guesses instead of asking.
5. **Give the check command,** and include the tests of everyone who uses the changed code. By itself it runs only the test beside its own change.
6. **Ask for a proof** (`prove:`): the new tests must be red when the change is taken out. This catches tests that test nothing.
7. **List the files it may change** (`may-change:`). It sometimes tidies unrelated code.

## How to run it

- **A fresh session for every job.** Only a red check goes back into the same session, with the raw error text and nothing else.
- **At most three repairs.** After that a stronger model gets the job, with the diff and the errors.
- **Several workers in one shared memory pool** (`-kvu`). It was faster than a fixed part for each, and one long job can use what the others leave.
- **Stay below the length where it forgets.** Measure it for your build with `tune/lookup.py`; ordinary text hides this fault. Here: safe to about 130K tokens.
- **The highest thinking level** for code. Choose it before the session starts and keep it.
- **A sandbox.** It sees its folder and its tools, nothing else of your home folder.

## Mistakes it really made

| What it did | What stops it now |
|---|---|
| Reported success while four tests in the next file were red | The queue runs the wider check itself |
| Wrote a test that compared a value with itself | `prove:` |
| Pressed ten unrelated places together to keep a file under a length limit | The rules forbid it; the job says "move a part into its own file" |
| Told to "run the tests of everyone who uses it", it started the whole suite and waited 10 minutes | The rules say: at most six test files, named one by one |
| Set a value to "nothing" to make the types fit, which would have hidden a wrong one | Name such traps under "what must stay" |
| Dropped a special case that a test in another file protected | The wider check, and the rule to read every caller first |
| My browser test took hold of a button that was below the visible screen. To make it pass, it let the page scroll by itself whenever it opened. All checks were green | The rule "never bend the product to please a test". A job that needed repairs is always read in full |
