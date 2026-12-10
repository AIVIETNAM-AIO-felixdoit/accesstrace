"""Scan the 7-commit demo storefront in .demo-work/ with axe-core via Playwright.

Writes deterministic JSON violation reports to demo/evidence/automated/.
Run: uv run --python 3.12 --with playwright python -m accesstrace.scan
Requires Playwright's Chromium browser: playwright install chromium
"""
from __future__ import annotations

import argparse
import functools
import http.server
import io
import json
import re
import subprocess
import sys
import tarfile
import tempfile
import threading
from pathlib import Path
from typing import Any

from playwright.sync_api import Browser, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / ".demo-work"
DEFAULT_OUT = ROOT / "demo" / "evidence" / "automated"
AXE_PATH = ROOT / "accesstrace" / "vendor" / "axe-core" / "axe.min.js"

PAGES = (
    "index.html",
    "products.html",
    "product.html",
    "cart.html",
    "checkout.html",
    "account.html",
)
RUN_ONLY_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]
WCAG_TAG_RE = re.compile(r"^wcag(\d)(\d)(\d+)$")

AXE_EVAL_JS = """async (tags) => {
  const res = await axe.run(document, {
    runOnly: { type: "tag", values: tags },
    resultTypes: ["violations", "passes"],
  });
  return {
    axeVersion: axe.version,
    violations: res.violations.map((v) => ({
      id: v.id,
      impact: v.impact ?? null,
      help: v.help,
      helpUrl: v.helpUrl,
      tags: v.tags,
      nodes: v.nodes.map((n) => {
        const sel = typeof n.target[0] === "string" ? n.target[0] : null;
        const el = sel ? document.querySelector(sel) : null;
        return {
          target: n.target,
          html: n.html,
          component: el?.closest("[data-component]")?.dataset.component ?? null,
        };
      }),
    })),
    passes: res.passes.map((p) => ({
      id: p.id,
      tags: p.tags,
    })),
  };
}"""


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        pass


def _git_text(*args: str) -> str:
    res = subprocess.run(
        ["git", "-C", str(WORK), *args],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return res.stdout


def _git_archive_bytes(sha: str) -> bytes:
    res = subprocess.run(
        ["git", "-C", str(WORK), "archive", "--format=tar", sha],
        check=True,
        capture_output=True,
    )
    return res.stdout


def _extract_commit(sha: str, dest: Path) -> None:
    raw = _git_archive_bytes(sha)
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as tf:
        tf.extractall(dest, filter="data")


def _tags_to_criteria(tags: list[str]) -> list[str]:
    criteria: set[str] = set()
    for tag in tags:
        m = WCAG_TAG_RE.match(tag)
        if m:
            criteria.add(f"{m.group(1)}.{m.group(2)}.{m.group(3)}")
    return sorted(criteria)


def _format_violations(raw_violations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    formatted: list[dict[str, Any]] = []
    for v in raw_violations:
        nodes = sorted(
            (
                {
                    "target": list(n["target"]),
                    "html": n["html"],
                    "component": n["component"],
                }
                for n in v["nodes"]
            ),
            key=lambda n: n["target"],
        )
        formatted.append(
            {
                "rule": v["id"],
                "impact": v["impact"],
                "help": v["help"],
                "help_url": v["helpUrl"],
                "criteria": _tags_to_criteria(v["tags"]),
                "nodes": nodes,
            }
        )
    formatted.sort(key=lambda item: item["rule"])
    return formatted


def _scan_commit(browser: Browser, sha: str, axe_js: str) -> tuple[dict[str, Any], str]:
    subject = _git_text("log", "-1", "--format=%s", sha).strip()
    tags_out = _git_text("tag", "--points-at", sha).strip()
    tags_at_commit = sorted(tags_out.splitlines()) if tags_out else []

    with tempfile.TemporaryDirectory() as tmpdir:
        _extract_commit(sha, Path(tmpdir))
        handler = functools.partial(_QuietHandler, directory=tmpdir)
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            pages: dict[str, dict[str, Any]] = {}
            axe_version = ""
            for page_name in PAGES:
                page = browser.new_page(viewport={"width": 1280, "height": 800})
                try:
                    page.goto(f"http://127.0.0.1:{port}/{page_name}", wait_until="networkidle")
                    page.add_script_tag(content=axe_js)
                    result = page.evaluate(AXE_EVAL_JS, RUN_ONLY_TAGS)
                finally:
                    page.close()
                if not axe_version:
                    axe_version = result["axeVersion"]
                violations = _format_violations(result["violations"])
                violated_criteria = {sc for v in violations for sc in v["criteria"]}
                passed_raw = {sc for p in result["passes"] for sc in _tags_to_criteria(p["tags"])}
                pages[page_name] = {
                    "violations": violations,
                    "passed_criteria": sorted(passed_raw - violated_criteria),
                }
        finally:
            server.shutdown()
            server.server_close()

    payload = {
        "commit": sha,
        "subject": subject,
        "tags_at_commit": tags_at_commit,
        "axe_version": axe_version,
        "run_only": list(RUN_ONLY_TAGS),
        "pages": pages,
    }
    return payload, subject


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("revs", nargs="*", metavar="REV", help="git revisions in .demo-work (default: all commits)")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help="output folder (default: demo/evidence/automated)")
    args = ap.parse_args(argv)

    if not (WORK / ".git").is_dir():
        print(f"error: {WORK / '.git'} not found; run `python demo/history.py` first.", file=sys.stderr)
        return 1
    if not AXE_PATH.is_file():
        print(f"error: vendored axe-core not found at {AXE_PATH}", file=sys.stderr)
        return 1

    all_commits = _git_text("rev-list", "--reverse", "HEAD").strip().splitlines()
    commit_index = {sha: i for i, sha in enumerate(all_commits, start=1)}

    if args.revs:
        targets: list[tuple[int, str]] = []
        for rev in args.revs:
            try:
                sha = _git_text("rev-parse", "--verify", f"{rev}^{{commit}}").strip()
            except subprocess.CalledProcessError:
                print(f"error: unknown revision {rev!r} in {WORK}", file=sys.stderr)
                return 1
            if sha not in commit_index:
                print(f"error: revision {rev!r} ({sha[:7]}) is not in HEAD history", file=sys.stderr)
                return 1
            targets.append((commit_index[sha], sha))
    else:
        targets = list(enumerate(all_commits, start=1))

    axe_js = AXE_PATH.read_text(encoding="utf-8")
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            for n, sha in targets:
                payload, subject = _scan_commit(browser, sha, axe_js)
                out_file = out_dir / f"c{n}-{sha[:7]}.json"
                out_file.write_text(
                    json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
                    encoding="utf-8",
                    newline="\n",
                )
                total_nodes = sum(len(v["nodes"]) for page_data in payload["pages"].values() for v in page_data["violations"])
                rules = sorted({v["rule"] for page_data in payload["pages"].values() for v in page_data["violations"]})
                rules_str = ", ".join(rules) if rules else "none"
                print(f"c{n} {sha[:7]} {subject}: {total_nodes} nodes, rules: {rules_str}")
        finally:
            browser.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
