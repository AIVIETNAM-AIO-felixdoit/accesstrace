"""MCP server over stdio for coding agents to query the AccessTrace graph."""
from __future__ import annotations

import argparse
from pathlib import Path

import relate
from mcp.server.fastmcp import FastMCP

from .cli import CliError, _range
from .config import ConfigError, load
from .graph import change_kinds
from .impact import Impact, impact, impact_of_paths, to_markdown
from .status import compute, resolve_ref
from .store import StoreError, open_store

mcp = FastMCP("accesstrace")
STORE: str | Path = load().store


def _impact_dict(imp: Impact) -> dict:
    return {
        "retest_manual": imp.retest_manual,
        "rescan_automated": imp.rescan_automated,
        "status_changes": [
            {"sc": sc, "name": n, "before": b, "after": a}
            for sc, n, b, a in imp.status_changes
        ],
        "stale": [vars(s) for s in imp.stale],
        "changed": [vars(f) for f in imp.changed],
        "claim": {
            "before": imp.before.claim if imp.before else None,
            "after": imp.after.claim if imp.after else None,
        },
        "markdown": to_markdown(imp),
    }


def _json_safe(val):
    if val is None or isinstance(val, (bool, int, float, str)):
        return val
    if isinstance(val, (list, tuple)):
        return [_json_safe(x) for x in val]
    if isinstance(val, dict):
        return {str(k): _json_safe(v) for k, v in val.items()}
    return str(val)


@mcp.tool()
def impact_of_change(
    ref: str | None = None,
    paths: list[str] | None = None,
    kinds: list[str] | None = None,
) -> dict:
    """Compute which accessibility evidence and WCAG criteria are invalidated by a change.

    Pass either `ref` (a commit or range like "HEAD~1..HEAD") to inspect recorded commits,
    or `paths` (file paths relative to the scanned repository) to simulate uncommitted edits.
    Optionally pass `kinds` (e.g. ["interaction"], ["style"]) when using `paths` to narrow
    the affected criteria; defaults to all change kinds.
    """
    if not ref and not paths:
        return {"error": "pass either `ref` (e.g. 'HEAD~1..HEAD') or `paths`"}
    try:
        conn = open_store(STORE, read_only=True)
        try:
            if ref:
                base, head = _range(conn, ref)
                imp = impact(conn, base, head)
                return _impact_dict(imp)
        finally:
            conn.close()
        selected_kinds = list(kinds) if kinds else change_kinds()
        imp = impact_of_paths(STORE, {p: selected_kinds for p in paths})
        return _impact_dict(imp)
    except (StoreError, LookupError, ValueError, CliError) as e:
        return {"error": str(e)}


@mcp.tool()
def criterion_status(sc: str, at: str = "HEAD") -> dict:
    """Return the VPAT status, page breakdown, and evidence for a WCAG success criterion.

    Args:
        sc: WCAG 2.2 success criterion number, e.g. "1.4.3" or "2.1.2".
        at: Commit reference ("HEAD", "HEAD~1", a tag like "v1.2", or a commit hash).
    """
    try:
        conn = open_store(STORE, read_only=True)
        try:
            res = compute(conn, resolve_ref(conn, at))
        finally:
            conn.close()
        crit = next((c for c in res.criteria if c.sc == sc), None)
        if crit is None:
            raise ValueError(f"unknown criterion: {sc}")
        return {
            "sc": crit.sc,
            "name": crit.name,
            "level": crit.level,
            "status": crit.status,
            "pages": crit.pages,
            "evidence": [
                {
                    "id": e.id,
                    "method": e.method,
                    "tester": e.tester,
                    "page": e.page,
                    "state": e.state,
                }
                for e in crit.evidence
            ],
            "claim": res.claim,
        }
    except (StoreError, LookupError, ValueError) as e:
        return {"error": str(e)}


@mcp.tool()
def pages_to_retest(component: str, kinds: list[str] | None = None) -> dict:
    """Find which pages and WCAG criteria must be retested if a component changes.

    Pass `kinds` to narrow the impact to the type of edit you plan to make—for example,
    `["interaction"]` when changing keyboard or focus handling, or `["style"]` when
    changing CSS. Omit `kinds` to assume all change kinds.
    """
    try:
        conn = open_store(STORE, read_only=True)
        try:
            rows = list(
                conn.execute(
                    "MATCH (f:File)-[:DEFINES]->(:Component {name: $c}) RETURN f.path AS path",
                    {"c": component},
                )
            )
            if not rows:
                known = [
                    r["name"]
                    for r in conn.execute("MATCH (c:Component) RETURN c.name AS name ORDER BY name")
                ]
                raise ValueError(
                    f"unknown component: {component}. Known components: {', '.join(known)}"
                )
            paths = [r["path"] for r in rows]
        finally:
            conn.close()
        selected_kinds = list(kinds) if kinds else change_kinds()
        imp = impact_of_paths(STORE, {p: selected_kinds for p in paths})
        return _impact_dict(imp)
    except (StoreError, LookupError, ValueError) as e:
        return {"error": str(e)}


@mcp.tool()
def read_cypher(statement: str, params: dict | None = None) -> list[dict]:
    """Execute a read-only Cypher query against the AccessTrace Relate store (max 200 rows)."""
    try:
        conn = open_store(STORE, read_only=True)
        try:
            rows = []
            for i, row in enumerate(conn.execute(statement, params or {})):
                if i >= 200:
                    break
                rows.append({k: _json_safe(v) for k, v in dict(row).items()})
            return rows
        finally:
            conn.close()
    except (StoreError, LookupError, ValueError, relate.Error) as e:
        return [{"error": str(e)}]


def main(argv: list[str] | None = None) -> None:
    global STORE
    ap = argparse.ArgumentParser(description="AccessTrace MCP server (stdio)")
    ap.add_argument("--config", help="path to accesstrace.toml")
    ap.add_argument("--store", help="Relate store path (default from accesstrace.toml)")
    args = ap.parse_args(argv)
    try:
        cfg = load(args.config)
    except ConfigError as e:
        raise SystemExit(f"error: {e}")
    STORE = args.store or cfg.store
    mcp.run()


if __name__ == "__main__":
    main()
