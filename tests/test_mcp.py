"""MCP server and PR-comment working-tree tests."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

pytest.importorskip("mcp")

from accesstrace import mcp_server
from accesstrace.cli import main

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def mcp_store(tmp_path_factory):
    if not (ROOT / "demo" / "history.py").exists():
        pytest.skip("demo/history.py is not in this checkout")
    tmp = tmp_path_factory.mktemp("mcp")
    cfg = tmp / "accesstrace.toml"
    cfg.write_text(
        f'[evidence]\nmanual = "{(tmp / "manual").as_posix()}"\n'
        f'automated = "{(tmp / "automated").as_posix()}"\n',
        encoding="utf-8",
    )
    store = tmp / "acr.rl"
    base = ["--config", str(cfg), "--store", str(store), "--no-color"]
    assert main(base + ["demo", "--reports", str(tmp / "reports"), "--no-web"]) == 0
    prev = mcp_server.STORE
    mcp_server.STORE = store
    try:
        yield tmp, base, store
    finally:
        mcp_server.STORE = prev


def test_pages_to_retest_modal_interaction(mcp_store):
    res = mcp_server.pages_to_retest("Modal", ["interaction"])
    retest = res["retest_manual"]
    assert set(retest) == {"cart", "checkout"}
    assert "2.1.2" in retest["cart"] and "2.4.3" in retest["cart"]
    assert "2.1.2" in retest["checkout"] and "2.4.3" in retest["checkout"]


def test_pages_to_retest_unknown_component(mcp_store):
    res = mcp_server.pages_to_retest("Nope")
    assert "error" in res


def test_criterion_status_at_tag_and_head(mcp_store):
    assert mcp_server.criterion_status("1.4.3", "v1.2")["status"] == "Supports"
    assert mcp_server.criterion_status("1.4.3", "HEAD")["status"] == "Does Not Support"


def test_impact_of_change_ref(mcp_store):
    res = mcp_server.impact_of_change(ref="HEAD~1..HEAD")
    assert res["markdown"].startswith("### AccessTrace")


def test_read_cypher_and_read_only_guard(mcp_store):
    rows = mcp_server.read_cypher("MATCH (p:Page) RETURN count(p) AS n")
    assert rows[0]["n"] == 6
    write_res = mcp_server.read_cypher("CREATE (:X)")
    assert isinstance(write_res, list) and "error" in write_res[0]


def test_pr_comment_working_tree(mcp_store, tmp_path, capsys):
    _, base, _ = mcp_store
    demo_copy = tmp_path / "demo-copy"
    shutil.copytree(ROOT / ".demo-work", demo_copy)
    modal = demo_copy / "src" / "components" / "Modal.js"
    modal.write_text(
        modal.read_text(encoding="utf-8") + '\ndocument.addEventListener("keydown", () => {});\n',
        encoding="utf-8",
    )
    capsys.readouterr()
    assert main(base + ["pr-comment", "--working-tree", "--repo", str(demo_copy)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("### AccessTrace")
    assert "2.1.2" in out
