"""Build a deterministic 7-commit demo git repository in .demo-work/.

Run: python demo/history.py (from anywhere).
Replaces <repo-root>/.demo-work/ with identical SHAs across OSes and git configs.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
APP_BASE = ROOT / "demo" / "app-base"
WORK = ROOT / ".demo-work"

GIT_FLAGS = [
    "-c", "core.autocrlf=false",
    "-c", "commit.gpgsign=false",
    "-c", "core.filemode=false",
]

REVIEWS: list[tuple[str, str, str]] = [
    ("src/components/ProductCard.js", 'import { Rating } from "./Rating.js";\n', ""),
    ("src/components/ProductCard.js", "    ${Rating(p.stars, p.reviews)}\n", ""),
    ("src/pages/product.js", 'import { Rating } from "../components/Rating.js";\n', ""),
    ("src/pages/product.js", "    ${Rating(p.stars, p.reviews)}\n", ""),
]

AUDIT: list[tuple[str, str, str]] = [
    (
        "src/components/SearchBox.js",
        '    <label for="q">Search gear</label>\n    <input id="q" name="q" type="search" autocomplete="off">',
        '    <input id="q" name="q" type="search" autocomplete="off" placeholder="Search gear">',
    ),
    (
        "src/components/ProductCard.js",
        '${Button({ label: "Add to cart", ariaLabel: `Add ${p.name} to cart` })}',
        '${Button({ label: "Add to cart" })}',
    ),
    (
        "src/styles/base.css",
        ":focus-visible { outline: 3px solid var(--focus); outline-offset: 2px; }",
        ":focus-visible { outline: none; }",
    ),
]


def _handle_remove_readonly(func, path, _exc) -> None:
    os.chmod(path, stat.S_IWRITE)
    func(path)


def rmtree_force(path: Path) -> None:
    if not path.exists():
        return
    kw = {"onexc": _handle_remove_readonly} if sys.version_info >= (3, 12) else {"onerror": _handle_remove_readonly}
    shutil.rmtree(path, **kw)


def edit(text: str, old: str, new: str) -> str:
    assert text.count(old) == 1, f"Expected 1 occurrence of {old!r}, got {text.count(old)}"
    return text.replace(old, new, 1)


def load_app_base() -> dict[str, bytes]:
    tree: dict[str, bytes] = {}
    for p in sorted(APP_BASE.rglob("*")):
        if p.is_file():
            rel = p.relative_to(APP_BASE).as_posix()
            tree[rel] = p.read_bytes().replace(b"\r\n", b"\n")
    return tree


def apply_edits(tree: dict[str, bytes], edits: list[tuple[str, str, str]], reverse: bool = False) -> None:
    for rel, good, bad in edits:
        text = tree[rel].decode("utf-8")
        old, new = (bad, good) if reverse else (good, bad)
        tree[rel] = edit(text, old, new).encode("utf-8")


def sync_tree(work_dir: Path, tree: dict[str, bytes]) -> None:
    for existing in sorted(work_dir.rglob("*"), reverse=True):
        if ".git" in existing.relative_to(work_dir).parts:
            continue
        if existing.is_file() or existing.is_symlink():
            rel = existing.relative_to(work_dir).as_posix()
            if rel not in tree:
                existing.unlink()
        elif existing.is_dir() and not any(existing.iterdir()):
            existing.rmdir()
    for rel in sorted(tree):
        dest = work_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(tree[rel])


def git_env(commit_index: int | None = None) -> dict[str, str]:
    env = os.environ.copy()
    env.update({
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Fernway Dev",
        "GIT_AUTHOR_EMAIL": "dev@fernway.example",
        "GIT_COMMITTER_NAME": "Fernway Dev",
        "GIT_COMMITTER_EMAIL": "dev@fernway.example",
    })
    if commit_index is not None:
        date = f"2026-11-0{commit_index}T09:00:00+00:00"
        env["GIT_AUTHOR_DATE"] = date
        env["GIT_COMMITTER_DATE"] = date
    return env


def run_git(args: list[str], commit_index: int | None = None) -> str:
    res = subprocess.run(
        ["git", *GIT_FLAGS, *args],
        cwd=WORK,
        env=git_env(commit_index),
        check=True,
        capture_output=True,
        text=True,
    )
    return res.stdout


def commit_step(index: int, message: str, tree: dict[str, bytes]) -> None:
    sync_tree(WORK, tree)
    run_git(["add", "-A"], commit_index=index)
    run_git(["commit", "-q", "-m", message], commit_index=index)


def main() -> None:
    base_tree = load_app_base()
    for rel, good, _bad in REVIEWS + AUDIT:
        assert base_tree[rel].decode("utf-8").count(good) == 1, f"Missing/duplicate good snippet in {rel}"

    rmtree_force(WORK)
    WORK.mkdir(parents=True, exist_ok=True)
    run_git(["init", "-q", "-b", "main"])

    readme_v1 = (
        "# Fernway Outfitters\n\n"
        "Demo storefront for AccessTrace. Plain HTML and ES modules, no build step.\n"
    ).encode("utf-8")

    # 1. Initial storefront
    tree = dict(base_tree)
    apply_edits(tree, REVIEWS)
    apply_edits(tree, AUDIT)
    del tree["src/components/Rating.js"]
    tree["README.md"] = readme_v1
    commit_step(1, "Initial storefront", tree)

    # 2. Add product reviews
    tree = dict(base_tree)
    apply_edits(tree, AUDIT)
    tree["README.md"] = readme_v1
    commit_step(2, "Add product reviews", tree)

    # 3. Accessibility fixes from audit
    apply_edits(tree, AUDIT, reverse=True)
    for rel, data in base_tree.items():
        assert tree[rel] == data, f"Mismatch with app-base at commit 3 for {rel}"
    commit_step(3, "Accessibility fixes from audit", tree)

    # 4. Release 1.2
    tree["CHANGELOG.md"] = (
        "# Changelog\n\n"
        "## 1.2.0\n\n"
        "- Product reviews on cards and the product page.\n"
        "- Accessibility fixes from the audit: search label, unique button names, focus outline.\n"
    ).encode("utf-8")
    commit_step(4, "Release 1.2", tree)
    run_git(["tag", "v1.2"], commit_index=4)

    # 5. Update README
    tree["README.md"] = tree["README.md"] + (
        "\n## Run locally\n\n"
        "```\n"
        "python -m http.server 8000\n"
        "```\n\n"
        "Then open http://localhost:8000.\n"
    ).encode("utf-8")
    commit_step(5, "Update README", tree)

    # 6. Rebrand: new primary colour
    btn_css = tree["src/components/Button.css"].decode("utf-8")
    btn_css = edit(
        btn_css,
        "border: 2px solid var(--brand); border-radius: 6px;\n  background: var(--brand); color: var(--brand-ink);",
        "border: 2px solid #f0883e; border-radius: 6px;\n  background: #f0883e; color: #ffffff;",
    )
    btn_css = edit(
        btn_css,
        ".btn--ghost { background: transparent; color: var(--brand); }",
        ".btn--ghost { background: transparent; color: #f0883e; }",
    )
    tree["src/components/Button.css"] = btn_css.encode("utf-8")
    commit_step(6, "Rebrand: new primary colour", tree)

    # 7. Close modal on outside click
    modal_js = tree["src/components/Modal.js"].decode("utf-8")
    modal_js = edit(
        modal_js,
        '  close.addEventListener("click", hide);\n',
        '  close.addEventListener("click", hide);\n  root.addEventListener("click", (e) => { if (e.target === root) root.hidden = true; });\n',
    )
    tree["src/components/Modal.js"] = modal_js.encode("utf-8")
    commit_step(7, "Close modal on outside click", tree)

    log_out = run_git(["log", "--format=%H %s", "--reverse"])
    tag_sha = run_git(["rev-parse", "v1.2^{commit}"]).strip()

    lines = log_out.strip().splitlines()
    assert len(lines) == 7, f"Expected 7 commits, got {len(lines)}"
    commit4_sha = lines[3].split(" ", 1)[0]
    assert tag_sha == commit4_sha, f"Tag v1.2 ({tag_sha}) != commit 4 ({commit4_sha})"

    print(log_out, end="")
    print(f"v1.2 -> {tag_sha}")


if __name__ == "__main__":
    main()
