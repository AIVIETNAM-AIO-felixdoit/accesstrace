"""Status engine: stale evidence, criterion status, conformance claim (issue #2).

This is a line-for-line port of `web/status.js` and uses the same Cypher, so
the CLI, the report and the browser view always agree. If you change a query
or a rule here, change it there too (tests/test_status.py pins the behaviour).

Rules, in short:

* Evidence goes stale for a (criterion, page) when a commit after the one it
  was observed at, and not after `head`, touched a file of a component in the
  scope it examined, with a kind of change that can affect the criterion.
  The scope is everything the page renders, following RENDERS and USES, or
  only the EXAMINED components (and what they use) when the test was narrow.
* A "not applicable" note goes stale only when media or structure changes.
* Per (criterion, page) the latest automated evidence and the latest human
  evidence both count: an axe re-scan does not refresh a manual check.
* `head` is a commit sequence number, so any past commit can be replayed.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import relate

PROVES = "SUPPORTS|REFUTES|NOT_APPLICABLE"
MAX_DEPTH = 6  # longest RENDERS/USES chain followed; see README "Limitations"

_RETURN = """
WITH e, c0, sc, p, x, r, f, c, t,
     CASE type(r) WHEN 'NOT_APPLICABLE' THEN ['media', 'structure'] ELSE sc.affected_by END AS relevant
WHERE c.seq > c0.seq AND c.seq <= $head AND any(k IN t.kinds WHERE k IN relevant)
RETURN e.id AS evidence, sc.sc AS sc, p.name AS page,
       collect(DISTINCT c.seq) AS commits, collect(DISTINCT x.name) AS via,
       collect(DISTINCT f.path) AS files, collect(DISTINCT [k IN t.kinds WHERE k IN relevant]) AS kinds"""

Q_STALE_PAGE_SCOPE = f"""
MATCH (e:Evidence)-[:OBSERVED_AT]->(c0:Commit), (e)-[r:{PROVES}]->(sc:Criterion),
      (e)-[:COVERS]->(p:Page)-[:RENDERS|USES*0..{MAX_DEPTH}]->(x)
WHERE NOT (e)-[:EXAMINED]->()
MATCH (f:File)-[:DEFINES]->(x), (c:Commit)-[t:TOUCHED]->(f)""" + _RETURN

Q_STALE_EXAMINED_SCOPE = f"""
MATCH (e:Evidence)-[:OBSERVED_AT]->(c0:Commit), (e)-[r:{PROVES}]->(sc:Criterion),
      (e)-[:COVERS]->(p:Page), (e)-[:EXAMINED]->(:Component)-[:USES*0..{MAX_DEPTH}]->(x)
MATCH (f:File)-[:DEFINES]->(x), (c:Commit)-[t:TOUCHED]->(f)""" + _RETURN

Q_EVIDENCE = f"""
MATCH (e:Evidence)-[:OBSERVED_AT]->(c0:Commit) WHERE c0.seq <= $head
MATCH (e)-[r:{PROVES}]->(sc:Criterion), (e)-[:COVERS]->(p:Page)
RETURN e.id AS evidence, e.method AS method, e.tester AS tester, e.notes AS notes,
       c0.seq AS seq, c0.short AS short, type(r) AS verdict, sc.sc AS sc, p.name AS page"""

Q_CRITERIA = """
MATCH (:ConformanceClaim)-[:REQUIRES]->(sc:Criterion)
RETURN sc.sc AS sc, sc.name AS name, sc.level AS level, sc.affected_by AS affectedBy"""

Q_CLAIM = "MATCH (k:ConformanceClaim) RETURN k.id AS id, k.title AS title LIMIT 1"


class Status:
    SUPPORTS = "Supports"
    PARTIAL = "Partially Supports"
    FAILS = "Does Not Support"
    STALE = "Needs Re-verification"
    NA = "Not Applicable"
    NONE = "Not Evaluated"
    ALL = (SUPPORTS, PARTIAL, FAILS, STALE, NA, NONE)


class Claim:
    HOLDS = "Holds"
    AT_RISK = "At risk"
    FAILS = "Does not hold"
    INCOMPLETE = "Incomplete"


RANK = {"fail": 3, "stale": 2, "pass": 1, "na": 0}


@dataclass
class StaleReason:
    commits: list[int]
    via: list[str]
    files: list[str]
    kinds: list[str]


@dataclass
class EvidenceState:
    id: str
    method: str
    tester: str | None
    seq: int
    short: str | None
    page: str
    verdict: str
    state: str  # pass | fail | na | stale
    reason: StaleReason | None = None


@dataclass
class CriterionResult:
    sc: str
    name: str
    level: str
    affected_by: list[str]
    status: str = Status.NONE
    pages: dict[str, str] = field(default_factory=dict)
    evidence: list[EvidenceState] = field(default_factory=list)


@dataclass
class Result:
    head: int
    claim: str
    claim_title: str
    counts: dict[str, int]
    criteria: list[CriterionResult]
    stale_evidence: list[str]

    def by_sc(self) -> dict[str, CriterionResult]:
        return {c.sc: c for c in self.criteria}


def _method_class(method: str | None) -> str:
    return "automated" if method == "automated" else "human"


def _merge(seen: list, more: list) -> list:
    out = list(seen)
    for v in more:
        if v not in out:
            out.append(v)
    return out


def stale_evidence(conn: relate.Connection, head: int, base: int | None = None) -> dict[tuple[str, str, str], StaleReason]:
    """(evidence id, criterion, page) -> why it is stale at commit `head`.

    With `base`, only commits after `base` count, which answers "what did
    this range of commits invalidate" (used by impact).
    """
    stale: dict[tuple[str, str, str], StaleReason] = {}
    queries = (Q_STALE_PAGE_SCOPE, Q_STALE_EXAMINED_SCOPE)
    params = {"head": head}
    if base is not None:
        queries = tuple(q.replace("c.seq > c0.seq AND", "c.seq > c0.seq AND c.seq > $base AND") for q in queries)
        params["base"] = base
    for q in queries:
        for r in conn.execute(q, params):
            key = (r["evidence"], r["sc"], r["page"])
            kinds = sorted({k for group in r["kinds"] for k in group})
            prev = stale.get(key)
            if prev is None:
                stale[key] = StaleReason(sorted(r["commits"]), sorted(r["via"]), sorted(r["files"]), kinds)
            else:
                prev.commits = sorted(set(prev.commits) | set(r["commits"]))
                prev.via = sorted(set(prev.via) | set(r["via"]))
                prev.files = sorted(set(prev.files) | set(r["files"]))
                prev.kinds = sorted(set(prev.kinds) | set(kinds))
    return stale


def criterion_status(conn: relate.Connection, head: int) -> list[CriterionResult]:
    stale = stale_evidence(conn, head)

    latest: dict[tuple[str, str, str], tuple[int, list[dict]]] = {}
    for e in conn.execute(Q_EVIDENCE, {"head": head}):
        e = dict(e)
        key = (e["sc"], e["page"], _method_class(e["method"]))
        cur = latest.get(key)
        if cur is None or e["seq"] > cur[0]:
            latest[key] = (e["seq"], [e])
        elif e["seq"] == cur[0]:
            cur[1].append(e)

    criteria = [CriterionResult(r["sc"], r["name"], r["level"], list(r["affectedBy"] or []))
                for r in conn.execute(Q_CRITERIA)]
    criteria.sort(key=lambda c: tuple(int(p) for p in c.sc.split(".")))
    by_sc = {c.sc: c for c in criteria}

    for (sc, page, _cls), (_seq, items) in latest.items():
        crit = by_sc.get(sc)
        if crit is None:
            continue
        for e in items:
            reason = stale.get((e["evidence"], sc, page))
            if e["verdict"] == "REFUTES":
                state = "fail"
            elif e["verdict"] == "NOT_APPLICABLE":
                state = "stale" if reason else "na"
            else:
                state = "stale" if reason else "pass"
            crit.evidence.append(EvidenceState(e["evidence"], e["method"], e["tester"], e["seq"], e["short"],
                                               page, e["verdict"], state, reason))
            prev = crit.pages.get(page)
            if prev is None or RANK[state] > RANK[prev]:
                crit.pages[page] = state

    for c in criteria:
        states = list(c.pages.values())
        applicable = [s for s in states if s != "na"]
        if not states:
            c.status = Status.NONE
        elif not applicable:
            c.status = Status.NA
        elif "fail" in applicable:
            c.status = Status.FAILS if all(s == "fail" for s in applicable) else Status.PARTIAL
        elif "stale" in applicable:
            c.status = Status.STALE
        else:
            c.status = Status.SUPPORTS
        c.evidence.sort(key=lambda e: (e.page, e.id))
    return criteria


def claim_status(counts: dict[str, int]) -> str:
    if counts.get(Status.FAILS) or counts.get(Status.PARTIAL):
        return Claim.FAILS
    if counts.get(Status.STALE):
        return Claim.AT_RISK
    if counts.get(Status.NONE):
        return Claim.INCOMPLETE
    return Claim.HOLDS


def compute(conn: relate.Connection, head: int) -> Result:
    criteria = criterion_status(conn, head)
    counts = {s: 0 for s in Status.ALL}
    for c in criteria:
        counts[c.status] += 1
    stale_ids = sorted({e.id for c in criteria for e in c.evidence if e.state == "stale"})
    row = conn.execute(Q_CLAIM).single()
    title = row["title"] if row else "Conformance claim"
    return Result(head, claim_status(counts), title, counts, criteria, stale_ids)


def head_seq(conn: relate.Connection) -> int:
    row = conn.execute("MATCH (c:Commit) RETURN max(c.seq) AS s").single()
    if row is None or row["s"] is None:
        raise LookupError("the store has no commits; run `accesstrace build` first")
    return int(row["s"])


def resolve_ref(conn: relate.Connection, ref: str | int | None) -> int:
    """Turn HEAD, HEAD~n, a tag, a (short) sha or a sequence number into a commit seq."""
    top = head_seq(conn)
    if ref is None:
        return top
    if isinstance(ref, int):
        return ref
    ref = ref.strip()
    if ref.upper() == "HEAD":
        return top
    if ref.upper().startswith("HEAD~"):
        n = int(ref[5:] or 1)
        if n > top - 1:
            raise LookupError(f"{ref} goes past the first commit")
        return top - n
    if ref.upper().startswith("HEAD") and set(ref[4:]) == {"^"}:
        n = len(ref) - 4
        if n > top - 1:
            raise LookupError(f"{ref} goes past the first commit")
        return top - n
    if ref.isdigit() and len(ref) <= 4:
        return int(ref)
    rows = [dict(r) for r in conn.execute(
        "MATCH (c:Commit) WHERE c.tag = $r OR c.short = $r OR c.sha STARTS WITH $r "
        "RETURN c.seq AS s ORDER BY s", {"r": ref})]
    if not rows:
        raise LookupError(f"unknown commit: {ref}")
    if len(rows) > 1:
        raise LookupError(f"ambiguous commit: {ref} matches {len(rows)} commits")
    return int(rows[0]["s"])
