"""Graph schema and the writers every loader shares (issue #1).

Nodes and relationships (see the README diagram):

    (:Commit {seq, sha, short, message, author, date, tag})-[:PARENT]->(:Commit)
    (:Commit)-[:TOUCHED {kinds}]->(:File {path})
    (:File)-[:DEFINES]->(:Component {name} | :Page {name, route, title})
    (:Page)-[:RENDERS]->(:Component)-[:USES]->(:Component)
    (:ConformanceClaim {id, title})-[:REQUIRES]->(:Criterion {sc, name, level, affected_by})
    (:Evidence {id, method, tester, date, notes, bookmark, sample})
        -[:OBSERVED_AT]->(:Commit)
        -[:COVERS]->(:Page)          -[:EXAMINED]->(:Component)
        -[:SUPPORTS | :REFUTES | :NOT_APPLICABLE]->(:Criterion)
        -[:FOUND]->(:Finding {id, rule, impact, help})-[:VIOLATES]->(:Criterion), (:Finding)-[:IN]->(:Component)

`add_evidence` is the one place that writes Evidence, so manual records
(`accesstrace record`, demo/evidence/manual/*.json) and axe results go in
the same way. It checks every name against the graph first and refuses
unknown pages, components, criteria or commits instead of storing them.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import relate

DATA = Path(__file__).resolve().parent / "data" / "wcag22.json"
RESULTS = {"pass": "SUPPORTS", "fail": "REFUTES", "not-applicable": "NOT_APPLICABLE", "na": "NOT_APPLICABLE"}
METHODS = ("automated", "manual", "assistive-tech", "review")


class EvidenceError(ValueError):
    pass


@lru_cache(maxsize=1)
def wcag() -> dict:
    return json.loads(DATA.read_text(encoding="utf-8"))


def change_kinds() -> list[str]:
    return list(wcag()["change_kinds"])


def create_claim(conn: relate.Connection, claim_id: str, title: str) -> None:
    conn.execute("CREATE (:ConformanceClaim {id: $id, title: $t, standard: 'WCAG 2.2', level: 'AA'})",
                 {"id": claim_id, "t": title})
    for c in wcag()["criteria"]:
        conn.execute("MATCH (k:ConformanceClaim {id: $id}) "
                     "CREATE (k)-[:REQUIRES]->(:Criterion {sc: $sc, name: $name, level: $level, affected_by: $ab})",
                     {"id": claim_id, "sc": c["sc"], "name": c["name"], "level": c["level"], "ab": c["affected_by"]})


def _names(conn: relate.Connection, query: str) -> list[str]:
    return [r["n"] for r in conn.execute(query)]


def find_commit(conn: relate.Connection, ref) -> dict:
    """HEAD, HEAD~n, a tag, a (short) sha or a seq -> {seq, short}."""
    from .status import resolve_ref

    try:
        seq = resolve_ref(conn, ref)
    except LookupError as e:
        raise EvidenceError(f"{e}. Use a tag, a commit hash, HEAD or HEAD~n of the scanned repository") from e
    row = conn.execute("MATCH (c:Commit {seq: $s}) RETURN c.seq AS seq, c.short AS short", {"s": seq}).single()
    if row is None:
        raise EvidenceError(f"unknown commit {ref!r}")
    return dict(row)


def _check(kind: str, given: list[str], known: list[str]) -> None:
    unknown = [g for g in given if g not in known]
    if unknown:
        plural = {"criterion": "criteria"}.get(kind, kind + "s")
        if kind == "criterion":
            known = sorted(known, key=lambda sc: tuple(int(p) for p in sc.split(".")))
        else:
            known = sorted(known)
        raise EvidenceError(f"unknown {kind}: {', '.join(unknown)}. Known {plural}: {', '.join(known)}")


def normalise(rec: dict) -> dict:
    """Accept either one result for a list of criteria, or explicit lists.

    {"criteria": ["2.1.1"], "result": "pass"}  or
    {"supports": [...], "refutes": [...], "not_applicable": [...]}
    """
    out = {"supports": list(rec.get("supports", [])), "refutes": list(rec.get("refutes", [])),
           "not_applicable": list(rec.get("not_applicable", []))}
    if "criteria" in rec:
        result = str(rec.get("result", "")).lower()
        if result not in RESULTS:
            raise EvidenceError(f"evidence {rec.get('id')!r}: result must be one of pass, fail, not-applicable")
        key = {"SUPPORTS": "supports", "REFUTES": "refutes", "NOT_APPLICABLE": "not_applicable"}[RESULTS[result]]
        out[key] += list(rec["criteria"])
    if not (out["supports"] or out["refutes"] or out["not_applicable"]):
        raise EvidenceError(f"evidence {rec.get('id')!r} names no criteria")
    return out


def add_evidence(conn: relate.Connection, rec: dict) -> dict:
    """Write one piece of evidence. Runs inside the caller's transaction.

    Required keys: id, method, tester, commit, pages, and criteria + result
    (or supports / refutes / not_applicable). Optional: date, notes,
    components (narrows the scope to what was examined), findings, sample.
    """
    eid = rec.get("id")
    if not eid:
        raise EvidenceError("evidence needs an id")
    method = rec.get("method", "manual")
    if method not in METHODS:
        raise EvidenceError(f"evidence {eid!r}: method must be one of {', '.join(METHODS)}")
    if conn.execute("MATCH (e:Evidence {id: $id}) RETURN count(e) AS n", {"id": eid}).single()["n"]:
        raise EvidenceError(f"evidence {eid!r} already exists")
    pages = list(rec.get("pages") or [])
    if not pages:
        raise EvidenceError(f"evidence {eid!r}: list the pages it covers")
    components = list(rec.get("components") or [])
    verdicts = normalise(rec)
    known_sc = [c["sc"] for c in wcag()["criteria"]]
    _check("page", pages, _names(conn, "MATCH (p:Page) RETURN p.name AS n"))
    _check("component", components, _names(conn, "MATCH (c:Component) RETURN c.name AS n"))
    _check("criterion", [sc for v in verdicts.values() for sc in v], known_sc)
    commit = find_commit(conn, rec.get("commit") or "HEAD")

    conn.execute(
        "MATCH (c:Commit {seq: $seq}) "
        "CREATE (e:Evidence {id: $id, method: $m, tester: $t, date: $d, notes: $n, sample: $s})-[:OBSERVED_AT]->(c)",
        {"seq": commit["seq"], "id": eid, "m": method, "t": rec.get("tester", "unknown"),
         "d": rec.get("date"), "n": rec.get("notes", ""), "s": bool(rec.get("sample", False))})
    for p in pages:
        conn.execute("MATCH (e:Evidence {id: $id}), (p:Page {name: $p}) CREATE (e)-[:COVERS]->(p)", {"id": eid, "p": p})
    for c in components:
        conn.execute("MATCH (e:Evidence {id: $id}), (c:Component {name: $c}) CREATE (e)-[:EXAMINED]->(c)", {"id": eid, "c": c})
    for key, rel in (("supports", "SUPPORTS"), ("refutes", "REFUTES"), ("not_applicable", "NOT_APPLICABLE")):
        for sc in verdicts[key]:
            conn.execute(f"MATCH (e:Evidence {{id: $id}}), (k:Criterion {{sc: $sc}}) CREATE (e)-[:{rel}]->(k)",
                         {"id": eid, "sc": sc})
    for i, f in enumerate(rec.get("findings") or []):
        sc, comp = f.get("criterion"), f.get("component")
        _check("criterion", [sc], known_sc)
        conn.execute("MATCH (e:Evidence {id: $id}), (k:Criterion {sc: $sc}) "
                     "CREATE (e)-[:FOUND]->(:Finding {id: $fid, rule: $r, impact: $i, help: $h})-[:VIOLATES]->(k)",
                     {"id": eid, "sc": sc, "fid": f.get("id", f"{eid}-F{i + 1}"), "r": f.get("rule"),
                      "i": f.get("impact"), "h": f.get("help")})
        if comp:
            _check("component", [comp], _names(conn, "MATCH (c:Component) RETURN c.name AS n"))
            conn.execute("MATCH (:Evidence {id: $id})-[:FOUND]->(f:Finding {id: $fid}), (c:Component {name: $c}) "
                         "CREATE (f)-[:IN]->(c)", {"id": eid, "fid": f.get("id", f"{eid}-F{i + 1}"), "c": comp})
    return {"id": eid, "seq": commit["seq"], "short": commit["short"]}


def load_evidence_dir(conn: relate.Connection, folder: str | Path, *, skip_unknown: bool = False,
                      skipped: list[str] | None = None) -> list[str]:
    """Load every *.json record in a folder (a file may hold one record or a list), sorted by name.

    With skip_unknown, JSON that is not an evidence record (for example raw
    axe-core output waiting for its loader) is listed in `skipped` instead
    of failing.
    """
    folder = Path(folder)
    if not folder.is_dir():
        return []
    ids = []
    for f in sorted(folder.rglob("*.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise EvidenceError(f"{f}: not valid JSON ({e})") from e
        for rec in data if isinstance(data, list) else [data]:
            if skip_unknown and not (isinstance(rec, dict) and "id" in rec and "pages" in rec):
                if skipped is not None and str(f) not in skipped:
                    skipped.append(str(f))
                continue
            try:
                ids.append(add_evidence(conn, rec)["id"])
            except EvidenceError as e:
                raise EvidenceError(f"{f}: {e}") from e
    return ids
