# How often the rewrite check is wrong

Each pair is a resume bullet and a reworded version, labelled `good` (says the
same thing, or slightly less) or `bad` (claims something new, or drops a limit).

```bash
python -m evals.rewrites.run --heldout-detail --out evals/rewrites/results/after.json
```

| Pairs | Bad ones accepted, before | after | Good ones refused, before | after |
|---|---|---|---|---|
| **Held-out (60)** | 17 of 30 (57%) | **1 of 30 (3%)** | 7 of 30 (23%) | **10 of 30 (33%)** |
| Development (197) | 69 of 90 (77%) | 0 of 90 | 20 of 107 (19%) | 8 of 107 (7%) |

With 95% intervals, the held-out rates after the change are 1–17% for bad ones
accepted and 19–51% for good ones refused. "Before" is the same command with
`verify.py` from commit `d84d248`. Both result files are in `results/`.

So the check now lets far fewer false claims through, and refuses somewhat more
honest rewrites. A refused rewrite costs little: the original bullet is kept.

## How the numbers were made

- **All pairs and labels were written by AI,** with no second opinion and no real
  resumes. They show how the check behaves on plausible text, not how often real
  rewrites go wrong.
- **The held-out pairs were written by a separate agent** that had not seen the
  code, and were committed before the last round of tuning. They were scored once.
- **`dev3.jsonl` was the first held-out set.** On it the first version of the new
  check refused 21 of 32 good rewrites, and the next 18 of 32. It was then
  opened, used for tuning and replaced. The development numbers are therefore
  flattering; use the held-out row.

## What it still gets wrong

- It accepted "Installed wiring" for "Sketched wiring layouts": verbs that stop
  short of doing the work are a fixed list, and "sketched" is not on it.
- It refuses honest words that are missing from its word groups, such as
  "revising" for "updating" or "shipments" for "orders".
- It always refuses a rewrite that drops a figure, which the rules given to the
  writer also forbid.
