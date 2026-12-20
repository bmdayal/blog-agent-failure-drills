# Agent Failure Drills

Break an AI agent on purpose, then fix it with ideas distributed systems and data governance already have.

This is the code for the **Agent Failure Drills** series from [Beyond the Stack](https://beyondthestacknotes.medium.com). Each drill is a small experiment you can run on your own computer.

| Drill | Question | Folder |
|---|---|---|
| 1. AI agent retries | A refund succeeds but the reply is lost. What happens when the agent tries again? | [part1-retries](part1-retries) |
| 2. AI agent rollback | An agent charges a customer, then the courier booking fails. Who undoes the charge? | [part2-rollback](part2-rollback) |
| 3. AI agent memory | An agent remembers a total that has since changed. Which checks stop the wrong charge? | [part3-memory](part3-memory) |
| 4. AI agent permissions | An agent runs on one shared account. Can it read data its user cannot? | [part4-permissions](part4-permissions) |
| 5. AI agent data deletion | A customer asks to be deleted. Which copies of her data does the agent still see? | [part5-erasure](part5-erasure) |
| 6. AI agent data lineage | An agent gives a wrong answer. Can you trace it to the data it relied on? | [part6-lineage](part6-lineage) |

## What you need

- Python 3 (tested with 3.15.0)
- No packages to install, no API keys and no network connection. Only the standard library is used.

The AWS versions in each drill's `aws` folder are separate from this standard-library setup: each has its own README with the packages it needs, and none has been deployed.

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

**On AWS:** [part1-retries/aws](part1-retries/aws) applies the same fix with AWS Lambda and Amazon DynamoDB. Unlike the drills, it needs two packages (boto3 and moto) for its local tests. It has not been deployed to AWS.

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

**On AWS:** [part2-rollback/aws](part2-rollback/aws) keeps a saga journal in DynamoDB, closes step IDs, and recovers stalled orders with a scheduled AWS Lambda function. It also has a Strands agent for Amazon Bedrock AgentCore. It needs boto3 and moto for its local tests, plus `strands-agents` and `bedrock-agentcore` for the agent tests. It has not been deployed to AWS.

## Drill 3: memory

```bash
cd part3-memory
python3 memory.py
python3 -m unittest -v
```

An agent quotes $25 (a $30 book with $5 off), saves it in memory and charges it later. `memory.py` compares five ways of using that memory while the price and discount may change. It writes `memory-scenarios.csv`, `memory-sweep.csv` and `memory-timelimit.csv`.

Wrong charges out of 10,000, when the price and discount each change 0.25 times a day on average and the description is edited 0.5 times a day (seed 7):

| Design | Wrong charges | Charges held back |
|---|---|---|
| Trust memory | 2,073 | 0 |
| Check price version only | 688 | 2,949 |
| Re-read after 1 hour | 20 | 2,053 |
| Re-read, then charge | 15 | 2,058 |
| Check all versions | 0 | 3,691 |

**Try this:** add a third record, such as a tax rate, and see which checks notice.

**On AWS:** [part3-memory/aws](part3-memory/aws) saves the source versions with a quote and checks them in one DynamoDB transaction before the charge, with a Strands agent. It needs boto3 and moto, plus the two agent packages for the agent tests. It has not been deployed to AWS.

## Drill 4: permissions

```bash
cd part4-permissions
python3 permissions.py
python3 -m unittest -v
```

A fictional bookstore agent reads orders for customers Ana and Ben and a staff member, Sam. `permissions.py` makes six requests against four designs: one shared account, a user name taken from the chat, the user's signed token, and a token cut down to the task. The scripted agent obeys any instruction it finds inside data, which is the worst case. The tokens are a standard-library demo, not a real identity system. It writes `permissions-scenarios.csv`.

Requests, out of 6, in which a record the person or task should not see reached the agent:

| Design | Requests that leaked |
|---|---|
| One shared account | 5 |
| Name from the chat | 2 |
| The user's signed token | 1 |
| Token cut down to the task | 0 |

**Try this:** add a second staff member with fewer rights and see which requests change.

**On AWS:** [part4-permissions/aws](part4-permissions/aws) signs a token for each task with an AWS KMS HMAC key, and each Lambda tool verifies it and logs who asked, with a Strands agent. It needs boto3 and moto, plus the two agent packages for the agent tests. moto does not enforce IAM, so the split between minting and verifying is untested. It has not been deployed to AWS.

## Drill 5: erasure

```bash
cd part5-erasure
python3 erasure.py
python3 -m unittest -v
```

A fictional customer, Ana, asks a bookstore to delete her data. The system keeps a search index, agent memory, an answer cache, a summary, chat logs and a backup file, besides the customer table. `erasure.py` tries five ways of handling the request, then searches every store for her details, asks the agent three questions, and checks whether a nightly sync or a backup restore brings her back. It writes `erasure-results.csv`.

Stores that still held her data after the request (6 stores besides the source table):

| Method | Stores still holding her data |
|---|---|
| Delete the source row only | 6 |
| Row, then rebuild the index | 5 |
| Scrub her name everywhere | 5 |
| Delete by source ID everywhere | 1 (the backup file) |
| Source ID plus a tombstone | 1 (the backup file), and no return after sync or restore |

Those counts describe what database queries can still read. The script also runs the strongest method on a database **file** and searches the raw bytes (SQLite 3.54.0). Queries saw nothing in every case. This table is **without** a cleanup step:

| Database setup | "Ana Lopez" left | "12 Elm Street" left |
|---|---|---|
| `secure_delete` off | 3 | 2 |
| `secure_delete` on from the start | 0 | 0 |
| Off, then `VACUUM` | 0 | 0 |
| Turned on only after erasing | 3 | 2 |
| WAL mode, `secure_delete` on | 6 | 3 |
| WAL mode, then `wal_checkpoint(TRUNCATE)` | 0 | 0 |

`erase()` now ends by cleaning the files: it runs `VACUUM`, then empties the write-ahead log, and raises an error if the log cannot be emptied. With that step, both strings were gone with `secure_delete` off and in WAL mode. To see the difference yourself:

```bash
python3 reproduce_residue.py off --old   # without cleanup: text stays in the file
python3 reproduce_residue.py off         # with the fixed erase()
```

Thanks to the developer who ran this drill on a database file and reported the leftover text. The file check and the cleanup step exist because of that test.

Defaults and counts can differ between SQLite builds. This check does not cover file system snapshots, replicas or what the storage device keeps.

**Try this:** add a seventh store, such as an email outbox, and see whether the check finds it.

**On AWS:** [part5-erasure/aws](part5-erasure/aws) registers every copy under its source ID and erases by ID across DynamoDB, a versioned Amazon S3 bucket and AgentCore Memory, including old S3 versions. AgentCore Memory is tested through a fake, not the service. It needs boto3 and moto, plus the two agent packages for the agent tests. It has not been deployed to AWS.

## Drill 6: lineage

```bash
cd part6-lineage
python3 lineage.py
python3 -m unittest -v
```

A fictional agent answers 2,000 questions over 30 days. A returns policy has three versions, and the version live is not always the version the agent used, because its search index is rebuilt weekly. At the end, 10 of 50 customers are erased. `lineage.py` compares three logs: the answer only, plus tool calls and time, and plus source IDs and versions. It writes `lineage-results.csv`.

| Log | Answers rebuilt exactly (of 2,000) | Bad-policy answers found (of 239) | Erased customers' answers found (of 415) |
|---|---|---|---|
| Answer text only | 1,114 | 204 | 0 |
| Plus tool calls and time | 1,461 | 204 | 74 |
| Plus source IDs and versions | 2,000 | 239 | 415 |

**Try this:** change `INDEX_EVERY` and see how the gaps between live and used versions move.

**On AWS:** [part6-lineage/aws](part6-lineage/aws) writes each read to a DynamoDB lineage table before the data reaches the agent, and audits by query, with a Strands agent. It needs boto3 and moto, plus the two agent packages for the agent tests. It has not been deployed to AWS.

## Limits

These are teaching simulations, not production code. One SQLite database stands in for the services. The "close an ID" operation in Drill 2 is part of this simulation, so check what your real services support. Drill 3 keeps all records in one database, which is what makes its single conditional write possible. Drill 4 filters results inside each tool and uses demo tokens, not a real identity provider. Drills 5 and 6 use tiny, invented systems and say nothing about what a trained model has learned. Each article lists the limits of its drill.
