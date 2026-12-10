"""VPAT-style Accessibility Conformance Report (ACR) from the graph (issue #3).

    accesstrace report --out reports/acr.html     # also writes reports/acr.md
    accesstrace report --at v1.2 --out reports/acr-v1.2.html

Each line says the conformance level, why, and which evidence it rests on
(who tested, how, at which commit), so the report can be checked again.
"""
from __future__ import annotations

import html
from dataclasses import dataclass
from pathlib import Path

import relate

from .status import Claim, CriterionResult, Result, Status, compute

LEVEL_TABLES = (("A", "Table 1: Success Criteria, Level A"), ("AA", "Table 2: Success Criteria, Level AA"))
METHOD_LABEL = {"automated": "automated scan", "manual": "manual test", "assistive-tech": "assistive technology test",
                "review": "review"}


@dataclass
class Line:
    sc: str
    name: str
    level: str
    status: str
    remarks: list[str]
    evidence: list[str]


def _commit(conn: relate.Connection, seq: int) -> dict:
    row = conn.execute("MATCH (c:Commit {seq: $s}) RETURN c.short AS short, c.sha AS sha, c.message AS message, "
                       "c.date AS date, c.tag AS tag", {"s": seq}).single()
    return dict(row) if row else {"short": str(seq), "sha": "", "message": "", "date": "", "tag": None}


def _notes(conn: relate.Connection) -> dict[str, str]:
    return {r["id"]: r["notes"] or "" for r in conn.execute("MATCH (e:Evidence) RETURN e.id AS id, e.notes AS notes")}


def _findings(conn: relate.Connection, evidence_ids: list[str], sc: str) -> list[dict]:
    if not evidence_ids:
        return []
    return [dict(r) for r in conn.execute(
        "MATCH (e:Evidence)-[:FOUND]->(f:Finding)-[:VIOLATES]->(:Criterion {sc: $sc}) WHERE e.id IN $ids "
        "OPTIONAL MATCH (f)-[:IN]->(c:Component) OPTIONAL MATCH (e)-[:COVERS]->(p:Page) "
        "RETURN f.rule AS rule, f.impact AS impact, f.help AS help, c.name AS component, "
        "collect(DISTINCT p.name) AS pages", {"sc": sc, "ids": evidence_ids})]


def _shorts(conn: relate.Connection) -> dict[int, str]:
    return {r["s"]: r["short"] for r in conn.execute("MATCH (c:Commit) RETURN c.seq AS s, c.short AS short")}


def _pages(c: CriterionResult, state: str) -> list[str]:
    return sorted(p for p, s in c.pages.items() if s == state)


class _Unique(list):
    def append(self, item: str) -> None:  # keep the first copy of a remark only
        if item and item not in self:
            super().append(item)


def _evidence_labels(c: CriterionResult) -> list[str]:
    """One label per manual record; automated scans grouped per commit and tool."""
    labels: list[str] = []
    seen: set[str] = set()
    scans: dict[tuple[str, str | None, str], list] = {}
    for e in c.evidence:
        if e.method == "automated":
            scans.setdefault((e.short or "", e.tester, e.state), []).append(e)
            continue
        if e.id in seen:
            continue
        seen.add(e.id)
        label = f"{e.id}: {METHOD_LABEL.get(e.method, e.method)}"
        if e.tester:
            label += f" by {e.tester}"
        label += f", at {e.short}"
        if e.state == "stale":
            label += " (stale)"
        labels.append(label)
    for (short, tool, state), items in sorted(scans.items(), key=lambda kv: kv[0][0]):
        pages = sorted({e.page for e in items})
        label = f"{METHOD_LABEL['automated']}{' by ' + tool if tool else ''}, at {short}, {len(pages)} page" \
                f"{'s' if len(pages) != 1 else ''} ({', '.join(sorted({e.id for e in items}))})"
        labels.append(label + (" (stale)" if state == "stale" else ""))
    return labels


def lines(conn: relate.Connection, result: Result) -> list[Line]:
    notes = _notes(conn)
    shorts = _shorts(conn)
    out = []
    for c in result.criteria:
        remarks: list[str] = _Unique()

        if c.status == Status.NONE:
            remarks.append("Not evaluated yet: no test evidence covers this criterion.")
        if c.status in (Status.FAILS, Status.PARTIAL):
            failing = sorted({e.id for e in c.evidence if e.state == "fail"})
            fails_on = _pages(c, "fail")
            for f in _findings(conn, failing, c.sc):
                where = f" in {f['component']}" if f["component"] else ""
                remarks.append(f"Fails{where} on {', '.join(sorted(f['pages'])) or 'the tested pages'}: "
                               f"{f['help'] or f['rule']} ({f['rule']}, {f['impact']}).")
            if not any(r.startswith("Fails") for r in remarks):
                remarks.append(f"Fails on {', '.join(fails_on)}.")
            for e in c.evidence:
                if e.state == "fail" and e.method != "automated" and notes.get(e.id):
                    remarks.append(notes[e.id])
            if c.status == Status.PARTIAL:
                remarks.append(f"Supported on {', '.join(_pages(c, 'pass')) or 'no other page'}.")
        if c.status == Status.STALE or (c.status != Status.FAILS and any(e.state == "stale" for e in c.evidence)):
            grouped: dict[tuple, list[str]] = {}
            for e in c.evidence:
                if e.state != "stale" or not e.reason:
                    continue
                key = (e.id, e.short, tuple(e.reason.commits), tuple(e.reason.via), tuple(e.reason.kinds))
                grouped.setdefault(key, []).append(e.page)
            for (eid, short, commits, via, kinds), pages in grouped.items():
                names = ", ".join(shorts.get(s, str(s)) for s in commits)
                remarks.append(f"Needs re-verification on {', '.join(sorted(pages))}: last verified by {eid} at {short}; "
                               f"since then {names} changed {', '.join(via)} ({', '.join(kinds)}).")
        if c.status in (Status.SUPPORTS, Status.NA, Status.PARTIAL, Status.STALE):
            scans: dict[str, set[str]] = {}
            for e in c.evidence:
                if e.state not in ("pass", "na"):
                    continue
                if e.method == "automated":
                    scans.setdefault(e.short or "", set()).add(e.page)
                elif notes.get(e.id):
                    remarks.append(notes[e.id])
            for short, pages in sorted(scans.items()):
                remarks.append(f"Automated scan at {short} found no violation of this criterion on "
                               f"{', '.join(sorted(pages))}. Automated tools check only part of a criterion.")
        out.append(Line(c.sc, c.name, c.level, c.status, list(remarks), _evidence_labels(c)))
    return out


def model(conn: relate.Connection, head: int) -> dict:
    result = compute(conn, head)
    commit = _commit(conn, head)
    sample = conn.execute("MATCH (e:Evidence) WHERE e.sample = true RETURN count(e) AS n").single()["n"]
    return {"result": result, "commit": commit, "lines": lines(conn, result), "sample": sample}


# --------------------------------------------------------------------------- markdown

def _md(s: str) -> str:
    return s.replace("|", "\\|").replace("\n", " ")


def to_markdown(m: dict) -> str:
    r: Result = m["result"]
    c = m["commit"]
    tag = f" ({c['tag']})" if c.get("tag") else ""
    out = [f"# Accessibility Conformance Report", "",
           f"**{r.claim_title}**", "",
           f"- Report generated from commit `{c['short']}`{tag}: {c['message']}",
           f"- Standard: WCAG 2.2, Levels A and AA ({len(r.criteria)} success criteria)",
           f"- Conformance claim: **{r.claim}**",
           "- Status counts: " + ", ".join(f"{k} {v}" for k, v in r.counts.items() if v), ""]
    if m["sample"]:
        out += [f"> {m['sample']} pieces of evidence in this report are sample data (fictional testers marked \"(demo)\").", ""]
    out += ["Needs Re-verification is an AccessTrace status: the evidence passed when it was recorded, "
            "but a later commit changed code it depends on.", ""]
    for level, title in LEVEL_TABLES:
        out += [f"## {title}", "", "| Criteria | Conformance Level | Remarks and Explanations | Evidence |",
                "| --- | --- | --- | --- |"]
        for ln in (x for x in m["lines"] if x.level == level):
            out.append(f"| {ln.sc} {_md(ln.name)} (Level {ln.level}) | **{ln.status}** | "
                       f"{'<br>'.join(_md(x) for x in ln.remarks)} | {'<br>'.join(_md(x) for x in ln.evidence)} |")
        out.append("")
    return "\n".join(out)


# --------------------------------------------------------------------------- html

CSS = """
:root { --ink: #1b1f24; --muted: #4a5360; --line: #d0d7de; --bg: #ffffff; --head: #f3f5f7;
  --ok: #1a7f37; --fail: #b3261e; --stale: #8a5300; --na: #4a5360; --none: #4a5360; --focus: #0a58ca; }
@media (prefers-color-scheme: dark) { :root { --ink: #e6edf3; --muted: #aab4be; --line: #3a434d; --bg: #0f1419;
  --head: #1a2129; --ok: #56d364; --fail: #ff8a80; --stale: #e3b341; --na: #aab4be; --none: #aab4be; --focus: #79b8ff; } }
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--ink); font: 16px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }
main { max-width: 1200px; margin: 0 auto; padding: 24px 16px 64px; }
h1 { font-size: 1.75rem; margin: 0 0 4px; }
h2 { font-size: 1.25rem; margin: 40px 0 12px; }
.claim { font-size: 1.1rem; margin: 0 0 16px; }
dl.meta { display: grid; grid-template-columns: max-content 1fr; gap: 4px 16px; margin: 16px 0; }
dl.meta dt { color: var(--muted); }
dl.meta dd { margin: 0; }
.note { border-left: 4px solid var(--stale); padding: 8px 12px; background: var(--head); }
.table-wrap { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; min-width: 720px; }
caption { text-align: left; font-weight: 600; padding: 8px 0; }
th, td { border: 1px solid var(--line); padding: 8px 10px; vertical-align: top; text-align: left; }
thead th { background: var(--head); }
td ul { margin: 0; padding-left: 18px; }
.status { font-weight: 700; white-space: nowrap; }
.s-supports { color: var(--ok); } .s-fails, .s-partial { color: var(--fail); }
.s-stale { color: var(--stale); } .s-na { color: var(--na); } .s-none { color: var(--none); }
.status::before { display: inline-block; width: 1.2em; }
.s-supports::before { content: "\\2713"; } .s-fails::before { content: "\\2717"; } .s-partial::before { content: "\\25D1"; }
.s-stale::before { content: "\\26A0"; } .s-na::before { content: "\\2013"; } .s-none::before { content: "\\25CB"; }
.evidence { color: var(--muted); font-size: 0.9rem; }
a:focus-visible { outline: 3px solid var(--focus); outline-offset: 2px; }
"""

STATUS_CLASS = {Status.SUPPORTS: "s-supports", Status.FAILS: "s-fails", Status.PARTIAL: "s-partial",
                Status.STALE: "s-stale", Status.NA: "s-na", Status.NONE: "s-none"}


def _ul(items: list[str]) -> str:
    if not items:
        return ""
    if len(items) == 1:
        return html.escape(items[0])
    return "<ul>" + "".join(f"<li>{html.escape(i)}</li>" for i in items) + "</ul>"


def to_html(m: dict) -> str:
    r: Result = m["result"]
    c = m["commit"]
    e = html.escape
    tag = f" ({e(c['tag'])})" if c.get("tag") else ""
    counts = ", ".join(f"{e(k)} {v}" for k, v in r.counts.items() if v)
    parts = [
        "<!doctype html>", '<html lang="en">', "<head>", '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>Accessibility Conformance Report · {e(c['short'])}</title>", f"<style>{CSS}</style>", "</head>",
        "<body>", "<main>",
        "<h1>Accessibility Conformance Report</h1>",
        f'<p class="claim">{e(r.claim_title)}</p>',
        '<dl class="meta">',
        f"<dt>Conformance claim</dt><dd><strong>{e(r.claim)}</strong></dd>",
        f"<dt>Generated from commit</dt><dd><code>{e(c['short'])}</code>{tag}: {e(c['message'] or '')}</dd>",
        f"<dt>Standard</dt><dd>WCAG 2.2, Levels A and AA ({len(r.criteria)} success criteria)</dd>",
        f"<dt>Status counts</dt><dd>{counts}</dd>",
        "</dl>",
    ]
    if m["sample"]:
        parts.append(f'<p class="note">{m["sample"]} pieces of evidence in this report are sample data '
                     "(fictional testers marked &ldquo;(demo)&rdquo;).</p>")
    parts.append("<p><strong>Needs Re-verification</strong> is an AccessTrace status: the evidence passed when it was "
                 "recorded, but a later commit changed code it depends on.</p>")
    for level, title in LEVEL_TABLES:
        parts += [f'<h2 id="level-{level.lower()}">{e(title)}</h2>', '<div class="table-wrap">', "<table>",
                  f"<caption>{e(title)}</caption>",
                  '<thead><tr><th scope="col">Criteria</th><th scope="col">Conformance Level</th>'
                  '<th scope="col">Remarks and Explanations</th><th scope="col">Evidence</th></tr></thead>', "<tbody>"]
        for ln in (x for x in m["lines"] if x.level == level):
            parts.append(
                f'<tr><th scope="row">{e(ln.sc)} {e(ln.name)} <span class="evidence">(Level {e(ln.level)})</span></th>'
                f'<td><span class="status {STATUS_CLASS[ln.status]}">{e(ln.status)}</span></td>'
                f"<td>{_ul(ln.remarks)}</td><td class=\"evidence\">{_ul(ln.evidence)}</td></tr>")
        parts += ["</tbody>", "</table>", "</div>"]
    parts += ["</main>", "</body>", "</html>"]
    return "\n".join(parts) + "\n"


def write(conn: relate.Connection, head: int, out: str | Path) -> list[Path]:
    """Write the HTML report to `out` and the Markdown one next to it."""
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    m = model(conn, head)
    html_path = out if out.suffix.lower() in (".html", ".htm") else out.with_suffix(".html")
    md_path = html_path.with_suffix(".md")
    html_path.write_text(to_html(m), encoding="utf-8", newline="\n")
    md_path.write_text(to_markdown(m), encoding="utf-8", newline="\n")
    return [html_path, md_path]
