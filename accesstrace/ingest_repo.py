"""Scan a frontend repository and its git history into the Relate graph (issue #1).

    python -m accesstrace.ingest_repo --repo .demo-work --store store/acr.rl

What it reads:

* Components: files under the configured component folders, grouped by
  name, so Button.js + Button.css (or Button.tsx + Button.module.css, or
  Button/index.tsx) become one `Button`. Lower-case utility files such as
  css.js, and tests or stories, are not components.
* Pages: the configured page files. An HTML page is named after its module
  script (index.html loading src/pages/home.js is `home`); a page that is a
  module (src/pages/Cart.tsx, app/cart/page.tsx) is named after the file.
* Relationships from `import ... from`, `export ... from`, `import()`,
  `require()`, `<script src>` and `<link href>`. Packages (specifiers that
  do not start with `.`, `/` or a configured alias) are skipped.
* History: `git log --first-parent`, oldest first, each commit numbered by
  `seq`, and for every file a commit touched, the kinds of change guessed
  from the diff (see `line_kinds`).
"""
from __future__ import annotations

import argparse
import fnmatch
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import relate

from . import graph
from .config import Config, load

CODE_EXT = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".vue", ".svelte")
MARKUP_EXT = (".html", ".htm")
STYLE_EXT = (".css", ".scss", ".sass", ".less")
MEDIA_EXT = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".avif", ".ico", ".mp4", ".webm", ".mov",
             ".mp3", ".wav", ".ogg", ".vtt", ".srt")
NOT_COMPONENT = re.compile(r"\.(test|spec|stories|story)\.", re.I)
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"

IMPORTS = [
    re.compile(r"""\bimport\s+(?:type\s+)?(?:[\w*${}\s,]+?\s+from\s+)?["']([^"'\n]+)["']"""),
    re.compile(r"""\bexport\s+(?:type\s+)?[\w*${}\s,]+?\s+from\s+["']([^"'\n]+)["']"""),
    re.compile(r"""\bimport\(\s*["']([^"'\n]+)["']\s*\)"""),
    re.compile(r"""\brequire\(\s*["']([^"'\n]+)["']\s*\)"""),
]
SCRIPT_SRC = re.compile(r"""<script\b[^>]*?\bsrc\s*=\s*["']([^"']+)["']""", re.I)
LINK_TAG = re.compile(r"""<link\b[^>]*>""", re.I)
HREF = re.compile(r"""\bhref\s*=\s*["']([^"']+)["']""", re.I)
TITLE = re.compile(r"<title>(.*?)</title>", re.I | re.S)

# Kinds of change, guessed line by line. A line can have several kinds.
K_IMPORT = re.compile(r"^(import\b|export\b.*\bfrom\b|(const|let|var)\s+\w+\s*=\s*require\()")
K_SEMANTICS = re.compile(r"aria-|aria[A-Z]|\brole\s*=|\balt\s*=|<label\b|htmlFor\s*=|<h[1-6]\b|\blang\s*=|"
                         r"\bscope\s*=|<caption\b|<legend\b|<fieldset\b|<title\b|<(nav|main|header|footer|aside)\b")
K_INTERACTION = re.compile(r"key(down|up|press)|onKey\w*|\bfocus\(|\.blur\(|tabindex|tabIndex|addEventListener|"
                           r"removeEventListener|\bon[A-Z]\w*\s*=|\bon(click|change|input|submit)\b|preventDefault|"
                           r"\.click\(|\bdisabled\b|\binert\b")
K_TIMING = re.compile(r"setInterval|setTimeout|clearInterval|clearTimeout|requestAnimationFrame|\bautoplay\b")
K_STYLE = re.compile(r"\bclassName\s*=|\bclass\s*=|\bstyle\s*=|\.style\.|classList\.")
K_MEDIA = re.compile(r"<(img|video|audio|source|track|svg|picture|iframe)\b|\.(png|jpe?g|gif|svg|webp|mp4|webm|mp3)\b", re.I)
K_TAG = re.compile(r"</?[A-Za-z][\w.-]*[\s>/]")
K_TEXT_IN_TAG = re.compile(r">[^<>{}`]*[A-Za-z]{2,}")
K_STRING_TEXT = re.compile(r"""(["'`])[^"'`]*[A-Za-z]{2,}\s[^"'`]*\1""")


class RepoError(Exception):
    pass


@dataclass
class PageInfo:
    name: str
    route: str
    title: str
    files: set[str] = field(default_factory=set)
    renders: set[str] = field(default_factory=set)


@dataclass
class RepoScan:
    files: set[str]
    components: dict[str, set[str]] = field(default_factory=dict)
    pages: dict[str, PageInfo] = field(default_factory=dict)
    uses: dict[str, set[str]] = field(default_factory=dict)
    file_component: dict[str, str] = field(default_factory=dict)


@dataclass
class CommitInfo:
    seq: int
    sha: str
    author: str
    date: str
    message: str
    tag: str | None
    touched: dict[str, list[str]]

    @property
    def short(self) -> str:
        return self.sha[:7]


# --------------------------------------------------------------------------- git

def git(repo: Path, *args: str) -> str:
    try:
        res = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=repo, capture_output=True,
                             text=True, encoding="utf-8", errors="replace")
    except FileNotFoundError as e:
        raise RepoError("git is not installed or not on PATH") from e
    if res.returncode != 0:
        raise RepoError(f"git {' '.join(args)} failed in {repo}: {res.stderr.strip()}")
    return res.stdout


def check_repo(repo: Path) -> None:
    if not repo.is_dir():
        raise RepoError(f"repository folder not found: {repo}")
    res = subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=repo, capture_output=True, text=True)
    if res.returncode != 0 or res.stdout.strip() != "true":
        raise RepoError(f"not a git repository: {repo}. Run `git init` and commit, or build the demo with "
                        f"`python demo/history.py`")
    if subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True).returncode != 0:
        raise RepoError(f"{repo} has no commits yet")


# --------------------------------------------------------------------------- kinds

def line_kinds(line: str, ext: str) -> set[str]:
    s = line.strip()
    if not s or s.startswith(("//", "/*", "*", "<!--", "-->")) or s in ("{", "}", "};", ")", ");", "`;", "`,"):
        return set()
    if ext in CODE_EXT and K_IMPORT.match(s):
        return {"structure"}
    kinds = set()
    if K_SEMANTICS.search(s):
        kinds.add("semantics")
    if K_INTERACTION.search(s):
        kinds.add("interaction")
    if K_TIMING.search(s):
        kinds.add("timing")
    if K_STYLE.search(s):
        kinds.add("style")
    if K_MEDIA.search(s):
        kinds.add("media")
    if K_TAG.search(s):
        kinds.add("structure")
        if K_TEXT_IN_TAG.search(s):
            kinds.add("content")
    if not kinds:
        if ext in MARKUP_EXT or K_STRING_TEXT.search(s):
            kinds.add("content")
        else:
            kinds.add("structure")  # plain logic changed: treat as a change in what gets rendered
    return kinds


def file_kinds(path: str, lines: list[str], binary: bool = False) -> list[str]:
    ext = PurePosixPath(path).suffix.lower()
    order = graph.change_kinds()
    if ext in STYLE_EXT:
        return ["style"]
    if ext in MEDIA_EXT:
        return ["media"]
    if binary or ext not in CODE_EXT + MARKUP_EXT:
        return ["content"]
    found: set[str] = set()
    for line in lines:
        found |= line_kinds(line, ext)
    return [k for k in order if k in found] or ["structure"]


def parse_diff(text: str) -> dict[str, list[str]]:
    """{path: kinds} from `git diff -U0` output."""
    out: dict[str, list[str]] = {}
    path, lines, binary = None, [], False

    def flush():
        if path is not None:
            out[path] = file_kinds(path, lines, binary)

    for raw in text.splitlines():
        if raw.startswith("diff --git "):
            flush()
            m = re.match(r"diff --git a/(.*) b/(.*)$", raw)
            path, lines, binary = (m.group(2) if m else None), [], False
        elif raw.startswith("Binary files "):
            binary = True
        elif raw.startswith(("+++", "---", "@@", "index ", "new file", "deleted file", "similarity", "old mode", "new mode")):
            continue
        elif raw.startswith(("+", "-")) and path is not None:
            lines.append(raw[1:])
    flush()
    return out


def read_history(repo: Path, max_commits: int) -> list[CommitInfo]:
    log = git(repo, "log", "--first-parent", "--reverse", f"--max-count={max_commits}",
              "--format=%H%x1f%P%x1f%an%x1f%aI%x1f%s%x1e")
    tags: dict[str, list[str]] = {}
    for line in git(repo, "for-each-ref", "refs/tags", "--format=%(refname:short) %(objectname) %(*objectname)").splitlines():
        parts = line.split()
        if len(parts) >= 2:
            sha = parts[2] if len(parts) == 3 else parts[1]
            tags.setdefault(sha, []).append(parts[0])
    commits = []
    for seq, rec in enumerate((r.strip("\n") for r in log.split("\x1e") if r.strip()), start=1):
        sha, parents, author, date, subject = rec.split("\x1f")
        base = parents.split()[0] if parents.strip() else EMPTY_TREE
        diff = git(repo, "diff", "--no-renames", "--no-color", "--no-ext-diff", "-U0", base, sha)
        commits.append(CommitInfo(seq, sha, author, date, subject, ",".join(sorted(tags.get(sha, []))) or None,
                                  parse_diff(diff)))
    return commits


# --------------------------------------------------------------------------- scan

def tracked_files(repo: Path, cfg: Config) -> set[str]:
    files = set()
    for f in git(repo, "ls-files", "-z").split("\0"):
        if not f:
            continue
        parts = PurePosixPath(f).parts
        if any(p in cfg.ignore for p in parts):
            continue
        files.add(f)
    return files


def component_name(rel_to_dir: PurePosixPath) -> str | None:
    if NOT_COMPONENT.search(rel_to_dir.name):
        return None
    stem = rel_to_dir.name.split(".")[0]
    if stem == "index":
        if len(rel_to_dir.parts) < 2:
            return None
        stem = rel_to_dir.parts[-2]
    if not stem or not stem[0].isupper():
        return None  # utility module such as css.js or useThing.ts
    return stem


def resolve(spec: str, from_file: str, files: set[str], cfg: Config, *, html_attr: bool = False) -> str | None:
    spec = spec.split("?")[0].split("#")[0].strip()
    if not spec or re.match(r"^[a-z][a-z0-9+.-]*:", spec, re.I) or spec.startswith("//"):
        return None  # URL, data:, protocol-relative
    here = PurePosixPath(from_file).parent
    base: str | None = None
    for alias, target in sorted(cfg.aliases.items(), key=lambda kv: -len(kv[0])):
        if spec.startswith(alias):
            base = str(PurePosixPath(target) / spec[len(alias):])
            break
    if base is None:
        if spec.startswith("/"):
            base = spec.lstrip("/")
        elif spec.startswith(".") or html_attr:
            base = os.path.normpath(str(here / spec)).replace("\\", "/")
        else:
            return None  # a package
    base = base.removeprefix("./")
    candidates = [base] + [base + e for e in CODE_EXT + STYLE_EXT] + [f"{base}/index{e}" for e in CODE_EXT]
    for c in candidates:
        if c in files:
            return c
    return None


def references(path: str, text: str, files: set[str], cfg: Config) -> set[str]:
    ext = PurePosixPath(path).suffix.lower()
    refs = set()
    if ext in MARKUP_EXT:
        for m in SCRIPT_SRC.finditer(text):
            r = resolve(m.group(1), path, files, cfg, html_attr=True)
            if r:
                refs.add(r)
        for tag in LINK_TAG.findall(text):
            if "stylesheet" in tag.lower():
                h = HREF.search(tag)
                r = resolve(h.group(1), path, files, cfg, html_attr=True) if h else None
                if r:
                    refs.add(r)
        return refs
    if ext in CODE_EXT:
        for rx in IMPORTS:
            for m in rx.finditer(text):
                r = resolve(m.group(1), path, files, cfg)
                if r and r != path:
                    refs.add(r)
    return refs


def _read(repo: Path, rel: str) -> str:
    try:
        return (repo / rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _page_files(repo: Path, files: set[str], cfg: Config) -> list[str]:
    out = []
    for f in sorted(files):
        if any(fnmatch.fnmatchcase(f, pat) for pat in cfg.pages):
            out.append(f)
    return out


def scan(repo: Path, cfg: Config) -> RepoScan:
    files = tracked_files(repo, cfg)
    s = RepoScan(files=files)
    comp_dirs = [d.strip("/") for d in cfg.components]
    for f in sorted(files):
        for d in comp_dirs:
            if f.startswith(d + "/"):
                name = component_name(PurePosixPath(f).relative_to(d))
                if name and PurePosixPath(f).suffix.lower() in CODE_EXT + STYLE_EXT + MARKUP_EXT:
                    s.components.setdefault(name, set()).add(f)
                    s.file_component[f] = name
                break

    refs = {f: references(f, _read(repo, f), files, cfg)
            for f in files if PurePosixPath(f).suffix.lower() in CODE_EXT + MARKUP_EXT}

    for name, comp_files in s.components.items():
        for f in comp_files:
            for r in refs.get(f, ()):
                other = s.file_component.get(r)
                if other and other != name:
                    s.uses.setdefault(name, set()).add(other)

    page_paths = _page_files(repo, files, cfg)
    shared_styles: set[str] = set()
    for route in page_paths:
        text = _read(repo, route)
        ext = PurePosixPath(route).suffix.lower()
        title_m = TITLE.search(text) if ext in MARKUP_EXT else None
        title = re.split(r"\s+[·|–—-]\s+", title_m.group(1).strip())[0] if title_m else ""
        p = PurePosixPath(route)
        name = p.stem if p.stem not in ("index", "page") or len(p.parts) < 2 else p.parts[-2]
        if ext in MARKUP_EXT:
            scripts = [r for r in refs.get(route, ()) if PurePosixPath(r).suffix.lower() in CODE_EXT
                       and r not in s.file_component]
            if scripts:
                name = PurePosixPath(sorted(scripts)[0]).stem
        info = PageInfo(name=name, route=route, title=title or name)
        info.files.add(route)
        # Walk local imports until a component is reached; helpers on the way belong to the page.
        todo, seen = [route], set()
        while todo:
            cur = todo.pop()
            if cur in seen:
                continue
            seen.add(cur)
            for r in refs.get(cur, ()):
                comp = s.file_component.get(r)
                if comp:
                    info.renders.add(comp)
                elif PurePosixPath(r).suffix.lower() in STYLE_EXT:
                    shared_styles.add(r)
                    info.renders.add(cfg.shared_styles)
                elif r not in page_paths or r == route:
                    info.files.add(r)
                    todo.append(r)
        if name in s.pages:
            name = PurePosixPath(route).with_suffix("").as_posix().replace("/", "-")
            info.name = name
        s.pages[name] = info
    if shared_styles:
        s.components[cfg.shared_styles] = shared_styles
        for f in shared_styles:
            s.file_component[f] = cfg.shared_styles
    missing = [c for c in cfg.every_page if c not in s.components]
    if missing:
        raise RepoError(f"[repo].every_page names unknown components: {', '.join(missing)}")
    for info in s.pages.values():
        info.renders |= set(cfg.every_page)
    return s


# --------------------------------------------------------------------------- write

def write(conn: relate.Connection, s: RepoScan, history: list[CommitInfo], cfg: Config) -> str | None:
    """Write the whole repository graph in one transaction; returns its bookmark."""
    conn.autocommit = False
    try:
        x = conn.execute
        graph.create_claim(conn, cfg.claim_id, cfg.claim_title)
        all_files = sorted(s.files | {p for c in history for p in c.touched})
        x("UNWIND $paths AS p CREATE (:File {path: p})", {"paths": all_files})
        x("UNWIND $names AS n CREATE (:Component {name: n})", {"names": sorted(s.components)})
        x("UNWIND $rows AS r MATCH (f:File {path: r.f}), (c:Component {name: r.c}) CREATE (f)-[:DEFINES]->(c)",
          {"rows": [{"f": f, "c": c} for c, fs in sorted(s.components.items()) for f in sorted(fs)]})
        x("UNWIND $rows AS r MATCH (a:Component {name: r.a}), (b:Component {name: r.b}) CREATE (a)-[:USES]->(b)",
          {"rows": [{"a": a, "b": b} for a, bs in sorted(s.uses.items()) for b in sorted(bs)]})
        x("UNWIND $rows AS r CREATE (:Page {name: r.name, route: r.route, title: r.title})",
          {"rows": [{"name": p.name, "route": p.route, "title": p.title} for p in s.pages.values()]})
        x("UNWIND $rows AS r MATCH (f:File {path: r.f}), (p:Page {name: r.p}) CREATE (f)-[:DEFINES]->(p)",
          {"rows": [{"f": f, "p": p.name} for p in s.pages.values() for f in sorted(p.files)]})
        x("UNWIND $rows AS r MATCH (p:Page {name: r.p}), (c:Component {name: r.c}) CREATE (p)-[:RENDERS]->(c)",
          {"rows": [{"p": p.name, "c": c} for p in s.pages.values() for c in sorted(p.renders)]})
        x("UNWIND $rows AS r CREATE (:Commit {seq: r.seq, sha: r.sha, short: r.short, message: r.message, "
          "author: r.author, date: r.date, tag: r.tag})",
          {"rows": [{"seq": c.seq, "sha": c.sha, "short": c.short, "message": c.message, "author": c.author,
                     "date": c.date, "tag": c.tag} for c in history]})
        x("UNWIND $rows AS r MATCH (a:Commit {seq: r.a}), (b:Commit {seq: r.b}) CREATE (a)-[:PARENT]->(b)",
          {"rows": [{"a": c.seq, "b": c.seq - 1} for c in history[1:]]})
        x("UNWIND $rows AS r MATCH (c:Commit {seq: r.seq}), (f:File {path: r.path}) CREATE (c)-[:TOUCHED {kinds: r.kinds}]->(f)",
          {"rows": [{"seq": c.seq, "path": p, "kinds": k} for c in history for p, k in sorted(c.touched.items())]})
        bookmark = conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.autocommit = True
    return bookmark


def ingest(conn: relate.Connection, repo: str | Path, cfg: Config) -> dict:
    repo = Path(repo).resolve()
    check_repo(repo)
    s = scan(repo, cfg)
    if not s.pages:
        raise RepoError(f"no pages found in {repo} with {cfg.pages}; set [repo].pages in accesstrace.toml")
    history = read_history(repo, cfg.max_commits)
    bookmark = write(conn, s, history, cfg)
    return {"repo": str(repo), "pages": len(s.pages), "components": len(s.components),
            "files": len(s.files), "commits": len(history), "bookmark": bookmark, "scan": s, "history": history}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Scan a repository and its git history into a Relate store")
    ap.add_argument("--repo", required=True)
    ap.add_argument("--store", default=":memory:")
    ap.add_argument("--config")
    args = ap.parse_args(argv)
    cfg = load(args.config, args.repo)
    conn = relate.connect(args.store)
    try:
        info = ingest(conn, args.repo, cfg)
    except RepoError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    finally:
        conn.close()
    print(f"{info['pages']} pages, {info['components']} components, {info['commits']} commits ({info['bookmark']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
