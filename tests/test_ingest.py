"""Repository scanner tests (issue #1)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
import relate

from accesstrace.config import Config
from accesstrace.ingest_repo import RepoError, component_name, file_kinds, ingest, line_kinds
from pathlib import PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
HISTORY = ROOT / "demo" / "history.py"


def _git(repo: Path, *args: str) -> None:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    subprocess.run(["git", "-c", "core.autocrlf=false", *args], cwd=repo, env=env, check=True, capture_output=True)


def _write(repo: Path, files: dict[str, str]) -> None:
    for rel, text in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    if not HISTORY.exists():
        pytest.skip("demo/history.py (issue #5) is not in this checkout")
    subprocess.run([sys.executable, str(HISTORY)], check=True, capture_output=True)
    conn = relate.connect(":memory:")
    info = ingest(conn, ROOT / ".demo-work", Config())
    yield conn, info
    conn.close()


def test_demo_counts(demo):
    conn, info = demo
    assert info["pages"] == 6
    assert info["commits"] == 7
    names = {r["n"] for r in conn.execute("MATCH (c:Component) RETURN c.name AS n")}
    assert "GlobalStyles" in names and len(names - {"GlobalStyles"}) == 12
    assert conn.execute("MATCH (c:Criterion) RETURN count(c) AS n").single()["n"] == 55


def test_demo_commit_kinds(demo):
    conn, _ = demo
    rows = {r["seq"]: (r["paths"], r["kinds"]) for r in conn.execute(
        "MATCH (c:Commit)-[t:TOUCHED]->(f:File) WITH c, collect(f.path) AS paths, collect(t.kinds) AS kinds "
        "RETURN c.seq AS seq, paths, kinds")}
    assert rows[6] == (["src/components/Button.css"], [["style"]])
    assert rows[7] == (["src/components/Modal.js"], [["interaction"]])
    assert rows[5] == (["README.md"], [["content"]])
    tag = conn.execute("MATCH (c:Commit {tag: 'v1.2'}) RETURN c.seq AS s").single()["s"]
    assert tag == 4


def test_demo_relationships(demo):
    conn, _ = demo
    on_pages = sorted(r["p"] for r in conn.execute(
        "MATCH (p:Page)-[:RENDERS|USES*0..6]->(:Component {name: 'Button'}) RETURN DISTINCT p.name AS p"))
    assert on_pages == ["account", "cart", "checkout", "home", "product", "products"]
    modal = sorted(r["p"] for r in conn.execute(
        "MATCH (p:Page)-[:RENDERS]->(:Component {name: 'Modal'}) RETURN p.name AS p"))
    assert modal == ["cart", "checkout"]
    defines = sorted(r["f"] for r in conn.execute("MATCH (f:File)-[:DEFINES]->(:Component {name: 'Button'}) RETURN f.path AS f"))
    assert defines == ["src/components/Button.css", "src/components/Button.js"]


def test_component_names():
    assert component_name(PurePosixPath("Button.js")) == "Button"
    assert component_name(PurePosixPath("Button.module.css")) == "Button"
    assert component_name(PurePosixPath("Modal/index.tsx")) == "Modal"
    assert component_name(PurePosixPath("css.js")) is None
    assert component_name(PurePosixPath("Button.test.tsx")) is None
    assert component_name(PurePosixPath("Button.stories.tsx")) is None


@pytest.mark.parametrize("line, ext, kinds", [
    ('<button aria-label="Close">', ".js", {"semantics", "structure"}),
    ('root.addEventListener("keydown", onKey);', ".js", {"interaction"}),
    ("timer = setInterval(next, 6000);", ".js", {"timing"}),
    ('<div className="card" onClick={open}>', ".tsx", {"style", "interaction", "structure"}),
    ('<label htmlFor="q">Search</label>', ".jsx", {"semantics", "structure", "content"}),
    ('<img src="tent.svg" alt="">', ".html", {"media", "semantics", "structure"}),
    ('import { Button } from "./Button.js";', ".js", {"structure"}),
    ('title: "Free shipping on all orders",', ".js", {"content"}),
    ("const total = a + b;", ".js", {"structure"}),
    ("// a comment", ".js", set()),
])
def test_line_kinds(line, ext, kinds):
    assert line_kinds(line, ext) == kinds


def test_file_kinds_by_extension():
    assert file_kinds("a/Button.module.css", ["color: red"]) == ["style"]
    assert file_kinds("img/tent.png", [], binary=True) == ["media"]
    assert file_kinds("README.md", ["hello"]) == ["content"]


def test_react_typescript_vue_repo(tmp_path):
    repo = tmp_path / "react"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _write(repo, {
        "src/pages/Cart.tsx": 'import React from "react";\nimport { Button } from "@/components/Button";\n'
                              'import type { Item } from "../types";\nconst Modal = React.lazy(() => import("../components/Modal"));\n'
                              "export default function Cart() { return <Button/>; }\n",
        "src/pages/Home.jsx": 'import Card from "../components/Card.vue";\nexport { Banner } from "../components/Banner";\n',
        "src/components/Button.tsx": 'import styles from "./Button.module.css";\nimport { cx } from "./cx";\n'
                                     "export const Button = () => <button className={styles.b}/>;\n",
        "src/components/Button.module.css": ".b { color: #333; }\n",
        "src/components/Modal/index.tsx": 'import { Button } from "../Button";\nexport default () => <div role="dialog"><Button/></div>;\n',
        "src/components/Card.vue": '<template><div class="card"/></template>\n<script>\nimport { Button } from "./Button";\n</script>\n',
        "src/components/Banner.ts": "export const Banner = 1;\n",
        "src/components/cx.ts": "export const cx = (...a) => a.join(' ');\n",
        "src/types.ts": "export type Item = {};\n",
    })
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "init")
    _write(repo, {"src/components/Button.tsx": 'import styles from "./Button.module.css";\nimport { cx } from "./cx";\n'
                                               "export const Button = () => <button className={styles.b} onKeyDown={k}/>;\n"})
    _git(repo, "commit", "-q", "-am", "keyboard")
    cfg = Config(pages=["src/pages/*.tsx", "src/pages/*.jsx"], aliases={"@/": "src/"})
    conn = relate.connect(":memory:")
    info = ingest(conn, repo, cfg)
    s = info["scan"]
    assert set(s.pages) == {"Cart", "Home"}
    assert s.pages["Cart"].renders == {"Button", "Modal"}
    assert "src/types.ts" in s.pages["Cart"].files  # helper, not a component
    assert s.pages["Home"].renders == {"Card", "Banner"}
    assert s.components["Button"] == {"src/components/Button.tsx", "src/components/Button.module.css"}
    assert "cx" not in s.components
    assert s.uses == {"Modal": {"Button"}, "Card": {"Button"}}
    assert info["history"][1].touched == {"src/components/Button.tsx": ["style", "structure", "interaction"]}
    conn.close()

    # A layout component rendered around every page.
    conn = relate.connect(":memory:")
    cfg.every_page = ["Banner"]
    s = ingest(conn, repo, cfg)["scan"]
    assert all("Banner" in p.renders for p in s.pages.values())
    conn.close()
    cfg.every_page = ["Nope"]
    with pytest.raises(RepoError, match="unknown components: Nope"):
        ingest(relate.connect(":memory:"), repo, cfg)


def test_not_a_git_repo(tmp_path):
    conn = relate.connect(":memory:")
    with pytest.raises(RepoError, match="not a git repository"):
        ingest(conn, tmp_path, Config())
    conn.close()
