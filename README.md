# Graphiti on GrapheneDB

A starter for running [Graphiti](https://github.com/getzep/graphiti), the open-source framework for temporal context graphs, on a managed Neo4j database at [GrapheneDB](https://www.graphenedb.com).

Graphiti turns a stream of chat messages and business events into facts in a graph, and keeps track of **when each fact was true**. So your agent can answer "what's true now?" and "what was it before?". This repo gets you a working setup in about ten minutes, with a sample of customer histories that change over time.

The numbers below come from tests we ran on GrapheneDB in November 2026.

## What you need

- A GrapheneDB database running Neo4j 5.26 or later. A DS1 is enough to start.
- An [Anthropic API key](https://console.anthropic.com). Claude reads each episode and pulls out the facts.
- An [OpenAI API key](https://platform.openai.com), for embeddings.
- Python 3.10 or later.

## Quick start

```bash
git clone https://github.com/GrapheneDB/graphiti-graphenedb.git
cd graphiti-graphenedb
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Fill in `.env`. The database address, user and password are in the GrapheneDB console under your database's **Connection** details. Use the `neo4j+s://` address.

Load the sample: 8 customers of a made-up SaaS company, 51 episodes of support chats and JSON events from July to October. Each customer gets its own memory.

```bash
python memory.py load sample/episodes.jsonl
```

```
  acme-logistics     2026-09-20 json    crm-contact               4.8 s
  ...
added 51 episodes into 8 memories in 62 s (5.2 s each)
```

The first run prints a few `EquivalentSchemaRuleAlreadyExists` messages. They're harmless: Graphiti creates its indexes in parallel and some attempts overlap.

## Ask what's true now, and what was true before

```bash
python memory.py ask --group acme-logistics "Who is Acme's main contact?"
```

```
✕ Acme Logistics has Priya Shah as its contact, who serves as Operations Manager  (ended Sep 20, 2026)
  Tom Becker became the primary contact for Acme Logistics, serving as Head of Data, replacing Priya Shah.  (since Sep 20, 2026)
  ...
(5 facts, 0.56 s; ✕ = no longer true)
```

Nobody told Graphiti that Priya's fact ended. It read the CRM event about the new contact and marked the old fact as no longer true, with the date. The old fact stays in the graph, so "who was the contact before Tom?" still has an answer.

## Check the answers

A memory that returns *something* isn't the same as one that returns the *right* thing. `sample/questions.json` holds 25 questions with the values a right answer must contain:

- **current**: the answer must come from a fact that's still true ("What plan is Cobalt Studio on now?")
- **history**: the answer can come from a fact that has ended ("Who was Acme's contact before Tom Becker?")
- **when**: the date something changed ("When did Cobalt Studio downgrade?")

```bash
python memory.py check sample/questions.json
```

```
  ok   current 0.24 s  What plan is Cobalt Studio on now?
  ...
  current 15/19, history 4/4, when 2/2; stale answers 2; 0.24 s per search
```

History and dates come out right. The current-state misses come from three Graphiti behaviours worth knowing:

1. **A fact can end when something next to it ends.** If Graphiti writes "moved to Growth, with a 15% discount" as one fact, removing the discount ends the whole fact, plan included.
2. **A repeated fact can replace the original.** A later chat that mentions something an event already recorded can end the original and keep the chat's vaguer version.
3. **One-day events look finished.** "Cancelled, effective October 10" can get the same start and end date.

Write a `questions.json` for your own data and run `check` after every change: new data, a new model, a Graphiti upgrade.

## One memory per customer

Each episode carries a `group`, and each group is its own memory. A search only looks inside its own group:

```bash
python memory.py ask --group bluefin-health "When does Bluefin renew?"
```

This keeps customers' data apart, and it keeps search fast, as the next section shows. To add your own files as text episodes:

```bash
python memory.py add --group my-project notes/
```

## Sizing: which plan you need

On Neo4j, Graphiti doesn't use a vector index. To find facts, it compares your question with **every fact in the memory it searches**. So search time depends on the size of the largest memory, not on the size of the database.

**Many small memories:** we added 800 synthetic customer memories next to the 8 real ones, on a DS3. Search inside one customer's memory stayed the same:

| Facts in the whole database | Search in one customer's memory |
|---|---|
| 131 | 0.37 s |
| 20,000 | 0.36 s |
| 40,000 | 0.34 s |

**One big memory:** we grew a single memory and timed search on three plans:

| Facts in one memory | DS1 | DS2 | DS3 |
|---|---|---|---|
| 5,000 | 1.13 s | 0.98 s | 0.89 s |
| 10,000 | 1.94 s | 1.12 s | 1.02 s |
| 25,000 | 6.60 s | 2.64 s | 2.01 s |

As a rule of thumb, for your **largest single memory**:

| Facts in your largest memory | Plan |
|---|---|
| up to 2,000 | DS1 |
| up to 10,000 | DS2 |
| up to 25,000 | DS3 |
| more | Split the memory by customer, team or topic |

`python memory.py size` shows the facts in each memory and which plan that size fits.

To measure your own database, run the benchmark. It pads one memory with synthetic facts (no AI calls, no cost), times that memory's questions at each size, then removes them. Use a test database.

```bash
python bench.py sample/questions.json 1000,5000,10000 --group acme-logistics
```

## Read replicas

From DS3, GrapheneDB can add read replicas in other availability zones. Graphiti marks its searches as reads, so with `neo4j+s://` they go to the replica **with no code change**. We measured, on a DS3:

| | DS3 alone | DS3 + 1 replica |
|---|---|---|
| One search | 0.37 s | 0.35 s |
| 20 searches at once | 13 per second | 17 per second |
| 40 searches at once | 17 per second | 20 per second |
| Writing while searching | 232 facts/s | 271 facts/s |

A replica adds capacity, not single-search speed. Graphiti's lookups while adding episodes also went to the replica, and created no duplicates.

## Costs

Measured with Claude Haiku 5.5:

- About 13,700 input and 720 output tokens per episode: **about $0.0017 each**. A short chat message costs about the same as a page of text, because Graphiti's own instructions make up most of each request.
- About **5 seconds per episode** with the database close by, and about 10 seconds over a long network path (in our test, from Spain to a database in Frankfurt): Graphiti makes several database queries for each episode, so run it near your database.

Searching uses one embedding of the question, a tiny fraction of a cent.

The database is billed by the hour: about $44 a month for a DS1, $87 for a DS2 and $181 for a DS3 running all month. Each read replica costs the same as its main node.

## Use it from Claude

See [MCP.md](MCP.md) to connect a memory to Claude Desktop or Claude Code with Graphiti's MCP server.

## Before production

See [PRODUCTION.md](PRODUCTION.md).

## Versions

Tested with `graphiti-core` 0.32.1, Graphiti's MCP server 1.1.5, Neo4j 2026.8 on GrapheneDB and Claude Haiku 5.5. The single-memory sizing table was measured with `graphiti-core` 0.31.2.
