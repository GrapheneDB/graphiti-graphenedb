"""How fast does search stay as one memory grows? Run it on YOUR database and plan.

    python bench.py questions.json 1000,5000,10000,25000 [--group NAME]

Pads the memory with synthetic facts (random embeddings, no AI calls, no cost), times your questions at each size,
then deletes the synthetic facts again. Use a test database: it writes to the graph while it runs.

Why it matters: Graphiti's fact search compares the question with every fact in the memory (there is no vector
index), so search time grows with the number of facts in one memory.
"""
import argparse, asyncio, json, random, sys, time
from pathlib import Path

from memory import connect


async def main():
    p = argparse.ArgumentParser()
    p.add_argument("questions")
    p.add_argument("sizes", help="facts to grow to, e.g. 1000,5000,10000")
    p.add_argument("--group", default="", help="which memory (default: the database's default one)")
    args = p.parse_args()
    qs = json.loads(Path(args.questions).read_text())
    qs = [x for x in qs if x.get("group", args.group) == args.group]  # only this memory's questions
    if not qs:
        sys.exit(f"no questions for memory '{args.group}' in {args.questions}")
    sizes = [int(x) for x in args.sizes.split(",")]
    g = connect()
    try:
        rec = (await g.driver.execute_query(
            "MATCH ()-[e:RELATES_TO {group_id: $g}]->() WHERE e.fact_embedding IS NOT NULL "
            "RETURN e.group_id AS g, size(e.fact_embedding) AS d LIMIT 1", g=args.group)).records
        if not rec:
            sys.exit("Add a few documents first (python memory.py add ...), so there are real facts to find.")
        gid, dim = rec[0]["g"], rec[0]["d"]
        have = (await g.driver.execute_query(
            "MATCH ()-[e:RELATES_TO {group_id: $g}]->() RETURN count(e) AS n", g=gid)).records[0]["n"]
        print(f"memory '{gid or '(default)'}': {have} real facts, {dim}-dim embeddings")
        for target in sizes:
            while have < target:
                n = min(250, target - have)  # small batches: big ones can time out on small plans
                rows = [{"u": f"bench-{have + i}", "a": f"bench-entity-{(have + i) // 3}", "b": f"bench-entity-{(have + i) // 3 + 1}",
                         "f": f"Synthetic fact {have + i} about item {random.randint(1, 10**6)}",
                         "v": [random.gauss(0, 1) for _ in range(dim)]} for i in range(n)]
                await g.driver.execute_query("""UNWIND $rows AS r
                    MERGE (a:Entity {uuid: r.a}) ON CREATE SET a.name = r.a, a.group_id = $g, a.created_at = datetime(), a.summary = ''
                    MERGE (b:Entity {uuid: r.b}) ON CREATE SET b.name = r.b, b.group_id = $g, b.created_at = datetime(), b.summary = ''
                    CREATE (a)-[e:RELATES_TO {uuid: r.u, group_id: $g, name: 'BENCH', fact: r.f, created_at: datetime(), valid_at: datetime(), episodes: []}]->(b)
                    WITH e, r CALL db.create.setRelationshipVectorProperty(e, 'fact_embedding', r.v)""", rows=rows, g=gid)
                have += n
            times, found = [], 0
            for x in qs:
                t0 = time.time()
                res = await g.search(x["q"], group_ids=[gid] if gid else None, num_results=5)
                times.append(time.time() - t0)
                found += all(a.lower() in " | ".join(r.fact for r in res).lower() for a in x["all"])
            times.sort()
            print(f"  {have:>7,} facts: {sum(times) / len(times):.2f} s average, {times[len(times) // 2]:.2f} s median search; found {found}/{len(qs)}")
    finally:
        print("removing the synthetic facts...")
        while (await g.driver.execute_query(
                "MATCH (n:Entity) WHERE n.uuid STARTS WITH 'bench-' WITH n LIMIT 1000 DETACH DELETE n RETURN count(*) AS c")).records[0]["c"]:
            pass
        await g.close()


if __name__ == "__main__":
    asyncio.run(main())
