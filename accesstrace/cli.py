"""AccessTrace command line (issue #3).

    accesstrace demo                       one command: demo repo, graph, evidence, status, ACR, web data
    accesstrace build --repo PATH          scan a repository and its history into store/acr.rl
    accesstrace status [--at REF]          the 55 criteria at HEAD or any commit
    accesstrace impact [A..B | REF]        what a change invalidated (default HEAD~1..HEAD)
    accesstrace impact --working-tree      the same for uncommitted changes
    accesstrace record ...                 record a new manual test
    accesstrace report [--at REF]          write reports/acr.html and reports/acr.md
    accesstrace pr-comment [A..B]          Markdown for a pull request comment
    accesstrace export-web                 graph for the browser view (web/data)
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

import relate

from . import graph
from .config import ConfigError, load
from .impact import impact, impact_of_paths, to_markdown, to_text
from .ingest_repo import RepoError, parse_diff
from .status import Claim, Status, compute, resolve_ref
from .store import ROOT, StoreError, build_store, meta, open_store

SYMBOL = {Status.SUPPORTS: "ok", Status.FAILS: "FAIL", Status.PARTIAL: "PART", Status.STALE: "!!",
          Status.NA: "n/a", Status.NONE: "--"}
COLOR = {Status.SUPPORTS: "32", Status.FAILS: "31", Status.PARTIAL: "31", Status.STALE: "33", Status.NA: "90",
         Status.NONE: "90", Claim.HOLDS: "32", Claim.FAILS: "31", Claim.AT_RISK: "33", Claim.INCOMPLETE: "90"}


class CliError(Exception):
    pass


def _color(enabled: bool):
    def paint(text: str, key: str) -> str:
        code = COLOR.get(key)
        return f"\033[{code}m{text}\033[0m" if enabled and code else text
    return paint


def _resolve(conn: relate.Connection, ref: str) -> int:
    """A ref in the store, or a git ref (origin/main, a branch) resolved in the scanned repository."""
    try:
        return resolve_ref(conn, ref)
    except LookupError as first:
        repo = meta(conn).get("repo")
        if repo and Path(repo).is_dir():
            res = subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], cwd=repo,
                                 capture_output=True, text=True)
            if res.returncode == 0:
                try:
                    return resolve_ref(conn, res.stdout.strip())
                except LookupError:
                    raise CliError(f"{ref} is {res.stdout.strip()[:7]} in {repo}, but that commit is not in the store; "
                                   f"run `accesstrace build --repo {repo}` again") from None
        raise CliError(str(first)) from None


def _range(conn: relate.Connection, spec: str | None) -> tuple[int, int]:
    if not spec:
        head = resolve_ref(conn, "HEAD")
        return max(head - 1, 0), head
    if ".." in spec:
        a, b = spec.split("..", 1)
        return _resolve(conn, a or "HEAD"), _resolve(conn, b or "HEAD")
    head = _resolve(conn, spec)
    return head - 1, head


# --------------------------------------------------------------------------- commands

def cmd_build(args, cfg) -> int:
    info = build_store(args.repo, args.store, cfg, evidence=not args.no_evidence)
    ev = info["evidence"]
    print(f"Scanned {info['repo_label'] if 'repo_label' in info else args.repo}: {info['pages']} pages, "
          f"{info['components']} components, {info['commits']} commits ({info['bookmark']})")
    print(f"Evidence: {len(ev['ids'])} records from {ev['source']}")
    for f in ev["skipped"]:
        print(f"  skipped {f}: not an evidence record (waiting for its loader)")
    print(f"Wrote {info['store']}")
    return 0


def print_status(conn, head: int, paint, *, only_open: bool = False, as_json: bool = False) -> None:
    r = compute(conn, head)
    commit = conn.execute("MATCH (c:Commit {seq: $s}) RETURN c.short AS short, c.message AS m, c.tag AS tag",
                          {"s": head}).single()
    if as_json:
        print(json.dumps({"head": head, "commit": commit["short"], "claim": r.claim, "counts": r.counts,
                          "criteria": [{"sc": c.sc, "name": c.name, "level": c.level, "status": c.status,
                                        "pages": c.pages} for c in r.criteria]}, indent=1))
        return
    tag = f" ({commit['tag']})" if commit["tag"] else ""
    print(f"{r.claim_title}")
    print(f"At {commit['short']}{tag}: {commit['m']}")
    print(f"Claim: {paint(r.claim, r.claim)}   " + "  ".join(f"{k}: {v}" for k, v in r.counts.items() if v))
    print()
    for c in r.criteria:
        if only_open and c.status in (Status.SUPPORTS, Status.NA):
            continue
        pages = ""
        if c.status in (Status.FAILS, Status.PARTIAL, Status.STALE):
            bad = sorted(p for p, s in c.pages.items() if s in ("fail", "stale"))
            pages = f"  on {', '.join(bad)}"
        print(f"  {paint(SYMBOL[c.status].ljust(4), c.status)} {c.sc:<7} {c.level:<3} {c.name[:44]:<44} "
              f"{paint(c.status, c.status)}{pages}")


def cmd_status(args, cfg) -> int:
    conn = open_store(args.store)
    try:
        head = _resolve(conn, args.at) if args.at else resolve_ref(conn, "HEAD")
        print_status(conn, head, _color(args.color), only_open=args.open, as_json=args.json)
    finally:
        conn.close()
    return 0


def _working_tree_changes(repo: str) -> dict[str, list[str]]:
    res = subprocess.run(["git", "-c", "core.quotepath=off", "diff", "HEAD", "--no-renames", "--no-color", "-U0"],
                         cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode != 0:
        raise CliError(f"git diff failed in {repo}: {res.stderr.strip()}")
    return parse_diff(res.stdout)


def _working_tree_impact(store: str, repo_arg: str | None):
    conn = open_store(store)
    try:
        repo = repo_arg or meta(conn).get("repo")
    finally:
        conn.close()
    if not repo or not Path(repo).is_dir():
        raise CliError("cannot find the scanned repository; pass --repo PATH")
    changes = _working_tree_changes(repo)
    return repo, (impact_of_paths(store, changes) if changes else None)


def cmd_impact(args, cfg) -> int:
    if args.working_tree:
        repo, imp = _working_tree_impact(args.store, args.repo)
        if imp is None:
            print(f"No uncommitted changes in {repo}.")
            return 0
    else:
        conn = open_store(args.store)
        try:
            base, head = _range(conn, args.range)
            imp = impact(conn, base, head)
        finally:
            conn.close()
    if args.json:
        print(json.dumps({
            "base": imp.base, "head": imp.head, "commits": imp.commits,
            "changed": [vars(f) for f in imp.changed], "stale": [vars(s) for s in imp.stale],
            "status_changes": [{"sc": sc, "name": n, "before": b, "after": a} for sc, n, b, a in imp.status_changes],
            "retest_manual": imp.retest_manual, "rescan_automated": imp.rescan_automated,
            "claim": {"before": imp.before.claim, "after": imp.after.claim}}, indent=1))
    else:
        print(to_text(imp))
    return 0


def cmd_pr_comment(args, cfg) -> int:
    if args.working_tree:
        _, imp = _working_tree_impact(args.store, args.repo)
        text = to_markdown(imp) if imp is not None else "No changes to the scanned repository.\n"
    else:
        conn = open_store(args.store)
        try:
            base, head = _range(conn, args.range)
            text = to_markdown(impact(conn, base, head))
        finally:
            conn.close()
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"Wrote {args.out}")
    else:
        print(text, end="")
    return 0


def _next_id(conn) -> str:
    nums = [int(m.group(1)) for r in conn.execute("MATCH (e:Evidence) RETURN e.id AS id")
            if (m := re.fullmatch(r"M(\d+)", r["id"] or ""))]
    return f"M{max(nums, default=0) + 1}"


def _git_user() -> str | None:
    res = subprocess.run(["git", "config", "user.name"], capture_output=True, text=True)
    return res.stdout.strip() or None


def cmd_record(args, cfg) -> int:
    tester = args.tester or _git_user()
    if not tester:
        raise CliError("who tested? pass --tester NAME (or set git config user.name)")
    conn = open_store(args.store, read_only=False)
    try:
        head_before = resolve_ref(conn, "HEAD")
        seq = _resolve(conn, args.commit) if args.commit else head_before
        sha = conn.execute("MATCH (c:Commit {seq: $s}) RETURN c.sha AS sha", {"s": seq}).single()["sha"]
        before = compute(conn, head_before).by_sc()
        rec = {"id": args.id or _next_id(conn), "method": args.method, "tester": tester,
               "date": args.date or date.today().isoformat(), "commit": sha, "criteria": args.criterion,
               "pages": args.page, "components": args.component or [], "result": args.result, "notes": args.notes or ""}
        conn.autocommit = False
        try:
            written = graph.add_evidence(conn, rec)
            bookmark = conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.autocommit = True
        if bookmark:
            conn.execute("MATCH (e:Evidence {id: $id}) SET e.bookmark = $b", {"id": rec["id"], "b": bookmark})
        after = compute(conn, head_before).by_sc()
    finally:
        conn.close()
    if not args.no_file:
        folder = Path(cfg.manual)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{rec['id']}.json"
        path.write_text(json.dumps(rec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        where = f", saved to {path}"
    else:
        where = ""
    print(f"Recorded {rec['id']} ({rec['method']}, {tester}) at {written['short']} [{bookmark}]{where}")
    for sc in args.criterion:
        print(f"  {sc}: {before[sc].status} -> {after[sc].status}")
    return 0


def cmd_report(args, cfg) -> int:
    from .report import write

    conn = open_store(args.store)
    try:
        head = _resolve(conn, args.at) if args.at else resolve_ref(conn, "HEAD")
        paths = write(conn, head, args.out)
    finally:
        conn.close()
    print("Wrote " + " and ".join(str(p) for p in paths))
    return 0


def cmd_export_web(args, cfg) -> int:
    from .export_web import main as export_main

    return export_main(["--store", args.store, "--out", args.out])


def cmd_demo(args, cfg) -> int:
    from .report import write

    paint = _color(args.color)
    history = ROOT / "demo" / "history.py"
    if not history.exists():
        raise CliError("demo/history.py is missing (issue #5); it builds the demo repository")
    print("1/5  Building the demo repository (.demo-work, fixed hashes)")
    res = subprocess.run([sys.executable, str(history)], capture_output=True, text=True)
    if res.returncode != 0:
        raise CliError(f"demo/history.py failed:\n{res.stderr.strip()}")
    print("2/5  Scanning it into the Relate store and loading the evidence")
    info = build_store(ROOT / ".demo-work", args.store, cfg, sample_fallback=True)
    ev = info["evidence"]
    print(f"     {info['pages']} pages, {info['components']} components, {info['commits']} commits, "
          f"{len(ev['ids'])} evidence records -> {info['store']}")
    if ev["source"] == "sample":
        print("     No evidence records in demo/evidence/ yet: using the sample evidence from demo/fixture_graph.py "
              "(fictional testers, not real scans).")
    for f in ev["skipped"]:
        print(f"     skipped {f}: not an evidence record")

    print("3/5  Replaying the history")
    conn = open_store(args.store)
    try:
        commits = [dict(r) for r in conn.execute(
            "MATCH (c:Commit) RETURN c.seq AS seq, c.short AS short, c.message AS m, c.tag AS tag ORDER BY seq")]
        total = conn.execute("MATCH (e:Evidence) RETURN count(e) AS n").single()["n"]
        print(f"     {'commit':<9}{'message':<34}{'claim':<15}stale evidence / criteria to recheck")
        prev = None
        for c in commits:
            r = compute(conn, c["seq"])
            label = (c["m"] + (f" ({c['tag']})" if c["tag"] else ""))[:32]
            if prev is None:
                delta = ""
            else:
                imp = impact(conn, prev, c["seq"])
                n_ev = len({s.evidence for s in imp.stale})
                delta = f"{n_ev} of {total} / {len(imp.regressions)} of 55"
            print(f"     {c['short']:<9}{label:<34}{paint(r.claim.ljust(15), r.claim)}{delta}")
            prev = c["seq"]
        head = commits[-1]["seq"]
        print()
        print_status(conn, head, paint, only_open=True)
        print("4/5  Writing the ACR")
        paths = write(conn, head, Path(args.reports) / "acr.html")
        print("     " + ", ".join(str(p) for p in paths))
    finally:
        conn.close()
    if args.no_web:
        print("5/5  Skipped the web export")
    else:
        print("5/5  Exporting the graph for the browser view")
        from .export_web import main as export_main
        export_main(["--store", args.store, "--out", str(ROOT / "web" / "data")])
    print()
    print("Next: accesstrace impact HEAD~1..HEAD   |   accesstrace status --at v1.2   |   open reports/acr.html")
    return 0


# --------------------------------------------------------------------------- parser

def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="accesstrace", description="A living accessibility conformance report on Relate.")
    ap.add_argument("--config", help="path to accesstrace.toml")
    ap.add_argument("--store", help="Relate store (default from accesstrace.toml: store/acr.rl)")
    ap.add_argument("--no-color", dest="color", action="store_false", help="plain output")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("demo", help="build the demo and print the first results")
    p.add_argument("--reports", default="reports")
    p.add_argument("--no-web", action="store_true", help="do not rewrite web/data")
    p.set_defaults(func=cmd_demo)

    p = sub.add_parser("build", help="scan a repository and its history into the store")
    p.add_argument("--repo", required=True)
    p.add_argument("--no-evidence", action="store_true", help="only the repository graph")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("status", help="criterion statuses at HEAD or any commit")
    p.add_argument("--at", metavar="REF", help="HEAD~2, v1.2, a hash...")
    p.add_argument("--open", action="store_true", help="only criteria that are not Supports or Not Applicable")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("impact", help="what a change invalidated")
    p.add_argument("range", nargs="?", help="A..B, or one commit (default HEAD~1..HEAD)")
    p.add_argument("--working-tree", action="store_true", help="uncommitted changes in the scanned repository")
    p.add_argument("--repo", help="the scanned repository (default: as recorded in the store)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_impact)

    p = sub.add_parser("record", help="record a manual test")
    p.add_argument("--page", action="append", required=True, help="page name; repeat for several")
    p.add_argument("--criterion", action="append", required=True, help="WCAG success criterion, e.g. 2.1.2; repeat")
    p.add_argument("--result", required=True, choices=["pass", "fail", "not-applicable"])
    p.add_argument("--method", default="manual", choices=[m for m in graph.METHODS if m != "automated"])
    p.add_argument("--tester", help="default: git config user.name")
    p.add_argument("--commit", metavar="REF", help="commit the test ran on (default HEAD)")
    p.add_argument("--component", action="append", help="limit the scope to these components; repeat")
    p.add_argument("--notes")
    p.add_argument("--id", help="default: next M<n>")
    p.add_argument("--date", help="YYYY-MM-DD, default today")
    p.add_argument("--no-file", action="store_true", help="write to the store only, not to the evidence folder")
    p.set_defaults(func=cmd_record)

    p = sub.add_parser("report", help="write the ACR (HTML and Markdown)")
    p.add_argument("--at", metavar="REF")
    p.add_argument("--out", default="reports/acr.html")
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("pr-comment", help="Markdown for a pull request comment")
    p.add_argument("range", nargs="?", help="A..B (default HEAD~1..HEAD)")
    p.add_argument("--working-tree", action="store_true", help="uncommitted changes in the scanned repository")
    p.add_argument("--repo", help="the scanned repository (default: as recorded in the store)")
    p.add_argument("--out", help="write to a file instead of stdout")
    p.set_defaults(func=cmd_pr_comment)

    p = sub.add_parser("export-web", help="export the store for the browser view")
    p.add_argument("--out", default=str(ROOT / "web" / "data"))
    p.set_defaults(func=cmd_export_web)
    return ap


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = parser()
    args = ap.parse_args(argv)
    args.color = args.color and sys.stdout.isatty() and "NO_COLOR" not in __import__("os").environ
    try:
        cfg = load(args.config, getattr(args, "repo", None))
        args.store = args.store or cfg.store
        return args.func(args, cfg)
    except (CliError, StoreError, RepoError, ConfigError, graph.EvidenceError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
