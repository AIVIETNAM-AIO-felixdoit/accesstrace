"""Export a Relate store as a Cypher script for the browser view (issue #9).

The WebAssembly build of Relate cannot open a `.rl` file, so the browser
rebuilds the same graph in memory from `web/data/graph.cypher` and runs the
same status queries there.

    python -m accesstrace.export_web --store store/acr.rl
    python -m accesstrace.export_web --fixture        # sample graph, until the store exists
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import relate

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web" / "data"


def literal(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if math.isnan(v) or math.isinf(v):
            raise ValueError(f"cannot export {v!r}")
        return repr(v)
    if isinstance(v, str):
        return "'" + v.replace("\\", "\\\\").replace("'", "\\'") + "'"
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(literal(x) for x in v) + "]"
    return literal(str(v))


def props(d: dict, extra: dict | None = None) -> str:
    items = {**d, **(extra or {})}
    items = {k: v for k, v in items.items() if v is not None}
    if not items:
        return ""
    return " {" + ", ".join(f"`{k}`: {literal(v)}" for k, v in sorted(items.items())) + "}"


def export(conn: relate.Connection) -> tuple[str, dict]:
    nodes = [row["n"] for row in conn.execute("MATCH (n) RETURN n ORDER BY id(n)")]
    rels = [row["r"] for row in conn.execute("MATCH ()-[r]->() RETURN r ORDER BY id(r)")]
    index = {n.id: i for i, n in enumerate(nodes)}

    # One CREATE statement: relationships refer to nodes by variable, so loading needs no
    # lookups. One MATCH per relationship scanned every node and took ~15 s in the browser.
    parts = []
    for n in nodes:
        labels = "".join(f":`{label}`" for label in n.labels)
        parts.append(f"(n{index[n.id]}{labels}{props(dict(n.properties))})")
    for r in rels:
        parts.append(f"(n{index[r.start]})-[:`{r.type}`{props(dict(r.properties))}]->(n{index[r.end]})")
    lines = ["// AccessTrace graph, exported from Relate for the browser view.",
             f"// {len(nodes)} nodes, {len(rels)} relationships, created in one statement.",
             "CREATE " + ",\n       ".join(parts) + ";"]

    commits = [dict(row) for row in conn.execute(
        "MATCH (c:Commit) OPTIONAL MATCH (c)-[t:TOUCHED]->(f:File) "
        "WITH c, collect({path: f.path, kinds: t.kinds}) AS files "
        "RETURN c.seq AS seq, c.short AS short, c.sha AS sha, c.message AS message, c.tag AS tag, "
        "size(files) AS touched, files ORDER BY seq")]
    for c in commits:
        if c["touched"] > 12:  # the initial commit touches everything; keep the payload small
            c["files"] = []
    sample = conn.execute("MATCH (e:Evidence) WHERE e.sample = true RETURN count(e) AS n").single()["n"]
    meta = {"nodes": len(nodes), "relationships": len(rels), "commits": commits, "sampleEvidence": sample}
    return "\n".join(lines) + "\n", meta


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--store", help="path to a Relate store (.rl file or directory)")
    src.add_argument("--fixture", action="store_true", help="export the sample graph in demo/fixture_graph.py")
    ap.add_argument("--out", default=str(OUT), help="output folder (default: web/data)")
    args = ap.parse_args(argv)

    if args.fixture:
        sys.path.insert(0, str(ROOT))
        from demo.fixture_graph import build
        conn = relate.connect(":memory:")
        build(conn)
    else:
        if not Path(args.store).exists():
            ap.error(f"store not found: {args.store}")
        conn = relate.connect(args.store, read_only=True)

    script, meta = export(conn)
    conn.close()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "graph.cypher").write_text(script, encoding="utf-8")
    (out / "meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out / 'graph.cypher'}: {meta['nodes']} nodes, {meta['relationships']} relationships, "
          f"{len(meta['commits'])} commits")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
