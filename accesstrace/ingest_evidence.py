"""Load manual and automated (axe-core) evidence into the Relate graph.

    python -m accesstrace.ingest_evidence [--store PATH] [--config accesstrace.toml]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import relate

from . import graph
from .config import Config, ConfigError, load


def automated_records(conn: relate.Connection, path: str | Path) -> list[dict]:
    """Convert one axe-core JSON report into `graph.add_evidence` records (one per page)."""
    p = Path(path)
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise graph.EvidenceError(f"{p}: failed to read axe JSON ({e})") from e

    route_to_page = {r["r"]: r["n"] for r in conn.execute("MATCH (p:Page) RETURN p.route AS r, p.name AS n")}
    commit = data.get("commit")
    axe_version = data.get("axe_version", "")
    tester = f"axe-core {axe_version} (automated)"
    short_tag = p.stem.split("-")[0]

    records: list[dict] = []
    for route, page_data in sorted(data.get("pages", {}).items()):
        if route not in route_to_page:
            raise graph.EvidenceError(f"{p}: unknown page route: {route}")
        page = route_to_page[route]
        violations = page_data.get("violations", [])
        supports = list(page_data.get("passed_criteria", []))
        refutes = sorted({sc for v in violations for sc in v.get("criteria", [])})
        if not supports and not refutes:
            continue

        eid = f"axe-{page}-{short_tag}"
        rules = sorted({v["rule"] for v in violations})
        if rules:
            notes = f"{len(rules)} violated rule{'s' if len(rules) != 1 else ''}: {', '.join(rules)}."
        else:
            notes = "No violations with the WCAG 2.2 A/AA rule set."

        findings: list[dict] = []
        seen: set[tuple[str, str, str | None]] = set()
        for v in violations:
            rule = v["rule"]
            impact = v.get("impact")
            help_text = v.get("help")
            nodes = v.get("nodes") or []
            components = (
                sorted({n.get("component") for n in nodes}, key=lambda c: (c is None, c or ""))
                if nodes
                else [None]
            )
            for criterion in v.get("criteria", []):
                for comp in components:
                    key = (rule, criterion, comp)
                    if key in seen:
                        continue
                    seen.add(key)
                    fid = f"{eid}-{rule}-{criterion}-{comp}" if comp else f"{eid}-{rule}-{criterion}"
                    finding: dict = {
                        "id": fid,
                        "rule": rule,
                        "impact": impact,
                        "help": help_text,
                        "criterion": criterion,
                    }
                    if comp is not None:
                        finding["component"] = comp
                    findings.append(finding)

        records.append(
            {
                "id": eid,
                "method": "automated",
                "tester": tester,
                "commit": commit,
                "pages": [page],
                "supports": supports,
                "refutes": refutes,
                "notes": notes,
                "findings": findings,
            }
        )
    return records


def _ensure_fulltext_indexes(conn: relate.Connection) -> None:
    conn.execute("CREATE FULLTEXT INDEX evidence_notes IF NOT EXISTS FOR (n:Evidence) ON EACH [n.notes]")
    conn.execute("CREATE FULLTEXT INDEX finding_help IF NOT EXISTS FOR (n:Finding) ON EACH [n.help]")


def ingest_evidence(conn: relate.Connection, cfg: Config) -> dict:
    """Load manual and automated evidence into `conn` in two transactions."""
    _ensure_fulltext_indexes(conn)

    conn.autocommit = False
    try:
        manual_ids = graph.load_evidence_dir(conn, cfg.manual)
        b1 = conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.autocommit = True

    auto_dir = Path(cfg.automated)
    auto_ids: list[str] = []
    conn.autocommit = False
    try:
        if auto_dir.is_dir():
            for f in sorted(auto_dir.glob("*.json")):
                for rec in automated_records(conn, f):
                    auto_ids.append(graph.add_evidence(conn, rec)["id"])
        b2 = conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.autocommit = True

    # Each record keeps the bookmark of the transaction that wrote it, as provenance.
    for ids, b in ((manual_ids, b1), (auto_ids, b2)):
        if b:
            conn.execute("MATCH (e:Evidence) WHERE e.id IN $ids SET e.bookmark = $b", {"ids": ids, "b": b})
    return {"manual": len(manual_ids), "automated": len(auto_ids), "bookmarks": [b1, b2],
            "ids": manual_ids + auto_ids}


def load_all(conn: relate.Connection, cfg: Config) -> list[str]:
    """Entry point used by `accesstrace.store.load_evidence` (build and demo)."""
    return ingest_evidence(conn, cfg)["ids"]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Ingest manual and automated evidence into a Relate store")
    ap.add_argument("--store")
    ap.add_argument("--config")
    args = ap.parse_args(argv)

    try:
        cfg = load(args.config)
    except ConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    store_path = args.store or cfg.store
    conn = relate.connect(store_path)
    try:
        info = ingest_evidence(conn, cfg)
    except graph.EvidenceError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    finally:
        conn.close()

    bookmarks = ", ".join(str(b) for b in info["bookmarks"] if b)
    print(f"{info['manual']} manual, {info['automated']} automated ({bookmarks})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
