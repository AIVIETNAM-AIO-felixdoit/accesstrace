"""Impact of a change: what a commit range (or uncommitted work) invalidated.

Used by `accesstrace impact`, `accesstrace pr-comment` and the MCP server.
"""
from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import relate

from .status import MAX_DEPTH, Result, Status, compute, stale_evidence


@dataclass
class ChangedFile:
    seq: int
    short: str
    message: str
    path: str
    kinds: list[str]
    components: list[str]
    pages: list[str]


@dataclass
class StaleItem:
    evidence: str
    method: str
    tester: str | None
    observed: str | None
    page: str
    criteria: list[str]
    commits: list[str]
    via: list[str]
    kinds: list[str]


@dataclass
class Impact:
    base: int
    head: int
    commits: list[dict]
    changed: list[ChangedFile]
    stale: list[StaleItem]
    status_changes: list[tuple[str, str, str, str]]  # sc, name, before, after
    retest_manual: dict[str, list[str]] = field(default_factory=dict)     # page -> criteria
    rescan_automated: dict[str, list[str]] = field(default_factory=dict)  # page -> criteria
    before: Result | None = None
    after: Result | None = None

    @property
    def is_empty(self) -> bool:
        return not self.stale and not self.status_changes

    @property
    def regressions(self) -> list[tuple[str, str, str, str]]:
        """Status changes that need work: to Needs Re-verification, Does Not Support or Partially Supports."""
        return [c for c in self.status_changes if c[3] in (Status.STALE, Status.FAILS, Status.PARTIAL)]


Q_CHANGED = f"""
MATCH (c:Commit)-[t:TOUCHED]->(f:File)
WHERE c.seq > $base AND c.seq <= $head
OPTIONAL MATCH (f)-[:DEFINES]->(x)
OPTIONAL MATCH (p:Page)-[:RENDERS|USES*0..{MAX_DEPTH}]->(x)
RETURN c.seq AS seq, c.short AS short, c.message AS message, f.path AS path, t.kinds AS kinds,
       collect(DISTINCT CASE WHEN x:Component THEN x.name END) AS components,
       collect(DISTINCT p.name) AS pages
ORDER BY seq, path"""


def _shorts(conn: relate.Connection) -> dict[int, str]:
    return {r["s"]: r["short"] for r in conn.execute("MATCH (c:Commit) RETURN c.seq AS s, c.short AS short")}


def impact(conn: relate.Connection, base: int, head: int) -> Impact:
    if base > head:
        base, head = head, base
    before, after = compute(conn, base), compute(conn, head)
    shorts = _shorts(conn)
    commits = [dict(r) for r in conn.execute(
        "MATCH (c:Commit) WHERE c.seq > $b AND c.seq <= $h "
        "RETURN c.seq AS seq, c.short AS short, c.message AS message, c.tag AS tag ORDER BY seq",
        {"b": base, "h": head})]
    changed = [ChangedFile(r["seq"], r["short"], r["message"], r["path"], list(r["kinds"] or []),
                           sorted(c for c in r["components"] if c), sorted(p for p in r["pages"] if p))
               for r in conn.execute(Q_CHANGED, {"base": base, "head": head})]

    in_range = stale_evidence(conn, head, base)  # reasons limited to the commits in (base, head]
    groups: dict[tuple[str, str], StaleItem] = {}
    manual: dict[str, set[str]] = {}
    automated: dict[str, set[str]] = {}
    for crit in after.criteria:
        for e in crit.evidence:
            reason = in_range.get((e.id, crit.sc, e.page))
            if e.state != "stale" or reason is None:
                continue
            item = groups.get((e.id, e.page))
            if item is None:
                item = groups[(e.id, e.page)] = StaleItem(e.id, e.method, e.tester, e.short, e.page, [], [], [], [])
            item.criteria.append(crit.sc)
            item.commits = sorted(set(item.commits) | {shorts.get(s, str(s)) for s in reason.commits})
            item.via = sorted(set(item.via) | set(reason.via))
            item.kinds = sorted(set(item.kinds) | set(reason.kinds))
            (automated if e.method == "automated" else manual).setdefault(e.page, set()).add(crit.sc)

    b = before.by_sc()
    changes = [(c.sc, c.name, b[c.sc].status, c.status) for c in after.criteria if b[c.sc].status != c.status]
    key = lambda sc: tuple(int(p) for p in sc.split("."))
    return Impact(
        base=base, head=head, commits=commits, changed=changed,
        stale=sorted(groups.values(), key=lambda s: (s.page, s.evidence)),
        status_changes=changes,
        retest_manual={p: sorted(v, key=key) for p, v in sorted(manual.items())},
        rescan_automated={p: sorted(v, key=key) for p, v in sorted(automated.items())},
        before=before, after=after,
    )


def impact_of_paths(store: str | Path, changes: dict[str, list[str]]) -> Impact:
    """What would change if these files changed now, with these kinds.

    Works on a copy of the store, so the real store is never written and a
    read-only server can call it. Paths the graph does not know are added
    as plain files (they define nothing, so they invalidate nothing).
    """
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "what-if.rl"
        shutil.copyfile(store, copy)
        conn = relate.connect(str(copy))
        try:
            top = conn.execute("MATCH (c:Commit) RETURN max(c.seq) AS s").single()["s"]
            conn.autocommit = False
            conn.execute("MATCH (h:Commit {seq: $s}) CREATE (:Commit {seq: $n, sha: 'working-tree', short: 'working', "
                         "message: 'Uncommitted changes'})-[:PARENT]->(h)", {"s": top, "n": top + 1})
            for path, kinds in changes.items():
                conn.execute("MERGE (f:File {path: $p}) WITH f MATCH (c:Commit {seq: $n}) "
                             "CREATE (c)-[:TOUCHED {kinds: $k}]->(f)", {"p": path, "n": top + 1, "k": list(kinds)})
            conn.commit()
            conn.autocommit = True
            return impact(conn, top, top + 1)
        finally:
            conn.close()


# --------------------------------------------------------------------------- text

def _fmt_criteria(scs: list[str]) -> str:
    return ", ".join(scs)


def to_text(imp: Impact) -> str:
    lines = []
    if imp.commits and imp.commits[0]["short"] == "working":
        lines.append("Impact of uncommitted changes")
    elif imp.commits:
        first, last = imp.commits[0], imp.commits[-1]
        span = first["short"] if first is last else f"{first['short']}..{last['short']}"
        lines.append(f"Impact of {span} ({len(imp.commits)} commit{'s' if len(imp.commits) != 1 else ''})")
        for c in imp.commits:
            lines.append(f"  {c['short']}  {c['message']}")
    lines.append("")
    lines.append("Changed files")
    if not imp.changed:
        lines.append("  (none)")
    for f in imp.changed:
        target = ", ".join(f.components) or "no component or page"
        pages = f" -> pages {', '.join(f.pages)}" if f.pages else ""
        lines.append(f"  {f.path} [{', '.join(f.kinds)}] -> {target}{pages}")
    lines.append("")
    if imp.is_empty:
        lines.append("No evidence went stale and no criterion changed status.")
        return "\n".join(lines)
    lines.append(f"Evidence that went stale ({len({s.evidence for s in imp.stale})})")
    for s in imp.stale:
        who = f"{s.method}, {s.tester}" if s.tester else s.method
        lines.append(f"  {s.evidence} ({who}, verified at {s.observed}) on {s.page}: {_fmt_criteria(s.criteria)}"
                     f"  <- {', '.join(s.via)} [{', '.join(s.kinds)}] in {', '.join(s.commits)}")
    lines.append("")
    lines.append(f"Criteria that changed status ({len(imp.status_changes)})")
    for sc, name, before, after in imp.status_changes:
        lines.append(f"  {sc:<7} {name}: {before} -> {after}")
    lines.append("")
    if imp.retest_manual:
        lines.append("Retest by hand")
        for page, scs in imp.retest_manual.items():
            lines.append(f"  {page}: {_fmt_criteria(scs)}")
    if imp.rescan_automated:
        lines.append("Re-run the automated scan (accesstrace scan)")
        for page, scs in imp.rescan_automated.items():
            lines.append(f"  {page}: {_fmt_criteria(scs)}")
    if imp.after:
        lines.append("")
        lines.append(f"Conformance claim: {imp.before.claim} -> {imp.after.claim}")
    return "\n".join(lines)


def to_markdown(imp: Impact) -> str:
    """Pull request comment."""
    out = ["### AccessTrace: accessibility evidence affected by this change", ""]
    if imp.is_empty:
        out.append("No accessibility evidence went stale. The conformance report is unchanged "
                   f"(claim: **{imp.after.claim if imp.after else 'unknown'}**).")
        return "\n".join(out) + "\n"
    n_ev = len({s.evidence for s in imp.stale})
    out.append(f"**{n_ev}** piece{'s' if n_ev != 1 else ''} of evidence went stale and "
               f"**{len(imp.status_changes)}** criteri{'a' if len(imp.status_changes) != 1 else 'on'} changed status. "
               f"Conformance claim: **{imp.before.claim} → {imp.after.claim}**.")
    out.append("")
    if imp.status_changes:
        out += ["| Criterion | Before | After |", "| --- | --- | --- |"]
        for sc, name, before, after in imp.status_changes:
            out.append(f"| {sc} {name} | {before} | **{after}** |")
        out.append("")
    if imp.retest_manual:
        out.append("**Retest by hand**")
        out.append("")
        for page, scs in imp.retest_manual.items():
            out.append(f"- `{page}`: {_fmt_criteria(scs)}")
        out.append("")
    if imp.rescan_automated:
        out.append("**Re-run the automated scan**")
        out.append("")
        for page, scs in imp.rescan_automated.items():
            out.append(f"- `{page}`: {_fmt_criteria(scs)}")
        out.append("")
    out.append("<details><summary>Why</summary>")
    out.append("")
    for f in imp.changed:
        if f.components:
            out.append(f"- `{f.path}` ({', '.join(f.kinds)}) is part of {', '.join(f.components)}, "
                       f"rendered on {', '.join(f.pages) or 'no page'}")
    for s in imp.stale:
        out.append(f"- `{s.evidence}` ({s.method}{', ' + s.tester if s.tester else ''}) on `{s.page}` checked "
                   f"{_fmt_criteria(s.criteria)}; {', '.join(s.via)} changed ({', '.join(s.kinds)})")
    out.append("")
    out.append("</details>")
    return "\n".join(out) + "\n"
