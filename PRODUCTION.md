# Before production

A checklist from running Graphiti on GrapheneDB. Most items come from our tests; the rest are plain facts about running a library yourself.

## Database

- [ ] **Size for your largest memory, not the whole database.** Search scans every fact in one memory. See the sizing table in the README, and run `bench.py` on your own plan.
- [ ] **Upgrade early.** GrapheneDB databases on AWS can change disk size once every 6 hours. If you upgrade DS1 → DS2 today, the next upgrade waits until the cooldown ends. Plan the jump you need instead of going step by step under load.
- [ ] **Expect a slow first search after an upgrade or restart** (up to about 5 seconds) while the database loads data into memory.
- [ ] **Keep snapshots on.** The memory is your agents' knowledge; set a snapshot policy like any production database.
- [ ] **Use `neo4j+s://`.** Graphiti marks its searches as reads, so the driver routes them to read replicas when you add them.
- [ ] **Add a read replica (DS3 and up) when many agents search at once.** In our test one replica raised searches per second by 20–30% at 20–40 at once, freed the main node for writes, and gave a copy in another availability zone. It doesn't make a single search faster.
- [ ] **Run your code near the database.** Graphiti makes several queries per episode: adding took about 5 s per episode nearby and about 10 s across Europe.

## Memories

- [ ] **One memory per user, customer or project** (`group_id`) where you can. Smaller memories search faster and keep data apart.
- [ ] **Decide who can query which memory.** Graphiti has no access control: anyone who can search a group sees everything in it. Your application has to enforce who gets which group.
- [ ] **Keep a `questions.json` for each important memory** and run `memory.py check` after every change: new data, a new model, a Graphiti upgrade.
- [ ] **Check current-state answers in particular.** History and dates were reliable in our test; "what's true now" was right about 4 times in 5. Facts can end when a neighbouring fact ends, a repeated mention can replace a sharper original, and one-day events can look finished.
- [ ] **Prefer clean events for changes.** Plan changes, new contacts and cancellations sent as JSON events give Graphiti a clear "this replaced that". Chats that only mention a change are vaguer.

## AI providers

- [ ] **Watch rate limits.** Adding documents makes several AI calls each. Lower `MAX_COROUTINES` (or `SEMAPHORE_LIMIT` for the MCP server) if you see 429 errors.
- [ ] **Budget the reading.** About $0.0017 per episode with Claude Haiku 5.5. A backfill of 100,000 episodes is about $170 and, five at a time near the database, more than a day.
- [ ] **Pin versions.** Graphiti changes quickly. Pin `graphiti-core` and test before upgrading.

## Getting data in

- [ ] **Plan how documents arrive and stay current.** Graphiti adds what you hand it; syncing from your CRM, tickets and chats, in order, is code you write and run.
- [ ] **Keep secrets out.** Whatever you add becomes facts any searcher can read. Filter passwords, keys and personal data before adding documents.
