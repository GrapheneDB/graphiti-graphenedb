"""Graphiti on a GrapheneDB database: load customer histories, ask what's true now and what was true before, check the
answers, and see how big each memory is.

    python memory.py load sample/episodes.jsonl                 # add episodes in order, one memory per customer
    python memory.py ask --group acme-logistics "Who is Acme's main contact?"
    python memory.py check sample/questions.json                # known questions and answers: how many are right?
    python memory.py add --group my-notes notes/                # or add your own .md/.txt files as text episodes
    python memory.py size                                       # facts per memory, and which plan that size needs

Settings come from .env (see .env.example).
"""
import argparse, asyncio, json, os, sys, time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from graphiti_core import Graphiti
from graphiti_core.nodes import EpisodeType

load_dotenv(Path(__file__).resolve().parent / ".env", override=True)  # this folder's .env wins over any other
MODEL = os.environ.get("CLAUDE_MODEL", "claude-haiku-5-5")

# Search scans every fact in ONE memory, so the size of the biggest memory sets the plan (README, "Sizing").
PLAN_LIMITS = [(2_000, "DS1"), (10_000, "DS2"), (25_000, "DS3")]


def connect() -> Graphiti:
    from anthropic import AsyncAnthropic
    from graphiti_core.llm_client.anthropic_client import AnthropicClient
    from graphiti_core.llm_client.config import LLMConfig
    from graphiti_core.embedder.openai import OpenAIEmbedder, OpenAIEmbedderConfig
    from graphiti_core.cross_encoder.openai_reranker_client import OpenAIRerankerClient

    for k in ("NEO4J_URI", "NEO4J_PASSWORD", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        if not os.environ.get(k):
            sys.exit(f"{k} is missing: copy .env.example to .env and fill it in.")
    key = os.environ["OPENAI_API_KEY"]
    return Graphiti(
        os.environ["NEO4J_URI"], os.environ.get("NEO4J_USER", "neo4j"), os.environ["NEO4J_PASSWORD"],
        llm_client=AnthropicClient(config=LLMConfig(model=MODEL, small_model=MODEL), client=AsyncAnthropic()),
        # 1024 dimensions, Graphiti's default. Every tool writing to the same memory must use the same size
        # (Graphiti's MCP server config says 1536 unless you change it: see MCP.md).
        embedder=OpenAIEmbedder(OpenAIEmbedderConfig(api_key=key, embedding_dim=1024)),
        cross_encoder=OpenAIRerankerClient(config=LLMConfig(api_key=key)),
        max_coroutines=int(os.environ.get("MAX_COROUTINES", "5")),
    )


def ended(f):
    return f.invalid_at is not None or f.expired_at is not None


def show(f):
    day = lambda d: d.strftime("%b %-d, %Y") if d else "?"
    when = f"ended {day(f.invalid_at or f.expired_at)}" if ended(f) else f"since {day(f.valid_at)}"
    return f"{'  ' if not ended(f) else '✕ '}{f.fact}  ({when})"


async def load(g, args):
    """Episodes in a JSON-lines file: {"group", "time", "name", "type": "message"|"json"|"text", "body"}.
    Each customer's episodes go in order (each one is read against what its memory already knows); customers in parallel."""
    await g.build_indices_and_constraints()  # safe to repeat; "already exists" messages on first run are harmless
    eps = [json.loads(l) for l in Path(args.file).read_text().splitlines() if l.strip()]
    groups = {}
    for e in sorted(eps, key=lambda e: e["time"]):
        groups.setdefault(e["group"], []).append(e)
    kinds = {"message": EpisodeType.message, "json": EpisodeType.json, "text": EpisodeType.text}
    times = []

    async def one(group, items):
        for e in items:
            t0 = time.time()
            await g.add_episode(name=e["name"], episode_body=e["body"], group_id=group, source=kinds[e["type"]],
                                source_description=e.get("source", e["type"]),
                                reference_time=datetime.fromisoformat(e["time"].replace("Z", "+00:00")))
            times.append(time.time() - t0)
            print(f"  {group:18} {e['time'][:10]} {e['type']:7} {e['name']:24} {times[-1]:5.1f} s", flush=True)

    t0 = time.time()
    await asyncio.gather(*(one(k, v) for k, v in groups.items()))
    print(f"added {len(times)} episodes into {len(groups)} memories in {time.time() - t0:.0f} s ({sum(times) / len(times):.1f} s each)")


async def add(g, args):
    """Your own .md/.txt files, as text episodes dated by the file's modification time."""
    await g.build_indices_and_constraints()
    paths = []
    for p in map(Path, args.paths):
        paths += sorted(f for f in p.rglob("*") if f.suffix.lower() in (".md", ".txt")) if p.is_dir() else [p]
    for i, f in enumerate(paths, 1):
        t0 = time.time()
        await g.add_episode(name=f.stem, episode_body=f.read_text(), source=EpisodeType.text, source_description=f"file {f.name}",
                            reference_time=datetime.fromtimestamp(f.stat().st_mtime, timezone.utc), group_id=args.group or None)
        print(f"  {i}/{len(paths)} {f.name}  {time.time() - t0:.1f} s")


async def search(g, q, group):
    return await g.search(q, group_ids=[group] if group else None, num_results=5)


async def ask(g, args):
    t0 = time.time()
    res = await search(g, args.question, args.group)
    for f in res:
        print(show(f))
    print(f"({len(res)} facts, {time.time() - t0:.2f} s; ✕ = no longer true)")


async def check(g, args):
    """questions.json: [{"group", "q", "kind": "current"|"history"|"when", "all": [values that must appear in one fact],
    "any": true (one value is enough), "old": [values that would be a stale answer]}]. Current answers must come from a
    fact that is still true; history answers can come from an ended one."""
    qs = json.loads(Path(args.file).read_text())
    ok = {"current": [0, 0], "history": [0, 0], "when": [0, 0]}
    stale, times = 0, []
    for x in qs:
        t0 = time.time()
        res = await search(g, x["q"], x.get("group") or args.group)
        times.append(time.time() - t0)
        txt = lambda f: (f.fact + " " + (f.valid_at.isoformat() if f.valid_at else "")).lower()
        has = lambda f: (any if x.get("any") else all)(v.lower() in txt(f) for v in x["all"])
        kind = x.get("kind", "current")
        if kind == "current" and x.get("check") == "ended":   # "does it still have X?": right if X's fact has ended
            good = any(has(f) and (ended(f) or any(w in f.fact.lower() for w in ("end", "remov", "withdr", "no longer"))) for f in res)
        elif kind == "current":
            good = any(has(f) for f in res if not ended(f))
            new = [v.lower() for v in x["all"]]
            if any(not ended(f) and any(o.lower() in f.fact.lower() for o in x.get("old", [])) and not any(n in f.fact.lower() for n in new) for f in res):
                stale += 1
        else:
            good = any(has(f) for f in res)
        ok[kind][0] += good
        ok[kind][1] += 1
        print(f"  {'ok  ' if good else 'MISS'} {kind:7} {times[-1]:.2f} s  {x['q']}")
    print("  " + ", ".join(f"{k} {a}/{b}" for k, (a, b) in ok.items() if b) + f"; stale answers {stale}; {sum(times) / len(times):.2f} s per search")


async def size(g, args):
    rows = (await g.driver.execute_query(
        "MATCH ()-[e:RELATES_TO]->() RETURN e.group_id AS group, count(e) AS facts, "
        "sum(CASE WHEN e.invalid_at IS NOT NULL OR e.expired_at IS NOT NULL THEN 1 ELSE 0 END) AS ended ORDER BY facts DESC",
        routing_="r")).records
    if not rows:
        return print("no facts yet")
    for r in rows:
        n = r["facts"]
        plan = next((p for limit, p in PLAN_LIMITS if n <= limit), None)
        advice = f"fine on {plan} or larger" if plan else "split this memory or expect multi-second searches"
        print(f"  {r['group'] or '(default)':20} {n:6} facts ({r['ended']} no longer true): {advice}")


async def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("load").add_argument("file")
    a = sub.add_parser("ask"); a.add_argument("question"); a.add_argument("--group", default="")
    c = sub.add_parser("check"); c.add_argument("file"); c.add_argument("--group", default="")
    d = sub.add_parser("add"); d.add_argument("paths", nargs="+"); d.add_argument("--group", default="")
    sub.add_parser("size")
    args = p.parse_args()
    g = connect()
    try:
        await {"load": load, "ask": ask, "check": check, "add": add, "size": size}[args.cmd](g, args)
    finally:
        await g.close()


if __name__ == "__main__":
    asyncio.run(main())
