# Agent Failure Drills

Break an AI agent on purpose, then fix it with ideas distributed systems and data governance already have.

This is the code for the **Agent Failure Drills** series from [Beyond the Stack](https://beyondthestacknotes.medium.com). Each drill is a small experiment you can run on your own computer.

| Drill | Question | Folder |
|---|---|---|
| 1. AI agent retries | A refund succeeds but the reply is lost. What happens when the agent tries again? | [part1-retries](part1-retries) |
| 2. AI agent rollback | Step 3 of 4 fails. Who undoes steps 1 and 2? | [part2-rollback](part2-rollback) |

## What you need

- Python 3 (tested with 3.15.0)
- No packages to install, no API keys and no network connection. Only the standard library is used.

The "agent" in these drills is a scripted loop, not a language model. The drills test what happens after an agent decides to act. All data is fictional, and all failure rates are settings in the simulation, not measurements of a real system.

```bash
git clone https://github.com/bmdayal/blog-agent-failure-drills.git
cd blog-agent-failure-drills
```

## Drill 1: retries

```bash
cd part1-retries
python3 drill.py
python3 -m unittest -v
```

`drill.py` compares four retry designs against three failures: a lost request, a lost reply and a slow commit. It then runs 10,000 simulated orders at several failure rates and writes `scenarios.csv` and `sweep.csv`.

Orders refunded more than once, out of 10,000, at a 20% chance that an attempt fails (seed 7):

| Design | Orders refunded twice or more |
|---|---|
| Blind retry | 1,432 |
| New key on every try | 1,432 |
| Check status, then retry | 650 |
| One key per refund | 0 |

**Try this:** change the failure rates in `main()` and compare the designs.

## Drill 2: rollback

```bash
cd part2-rollback
python3 rollback.py
python3 -m unittest -v
```

A fictional order change has four steps: hold a book, charge $25, book a courier and send an email. `rollback.py` compares four ways of handling a failure partway through. It includes a test that kills a real child process after step 3. It writes `rollback-scenarios.csv` and `rollback-sweep.csv`. The volume test takes longer than Drill 1.

Orders left half-done, out of 10,000, at a 20% chance that a call fails plus a 1% chance of a crash (seed 7):

| Design | Half-done orders |
|---|---|
| Stop on error | 4,514 |
| Undo list in memory | 3,143 |
| Saved journal | 1,022 |
| Journal and closed IDs | 1 (flagged for review) |

**Try this:** add a fifth step and decide where it belongs in the order.

## Limits

These are teaching simulations, not production code. One SQLite database stands in for the services. The "close an ID" operation in Drill 2 is part of this simulation, so check what your real services support. Each article lists the limits of its drill.
