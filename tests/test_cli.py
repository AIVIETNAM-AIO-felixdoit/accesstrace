"""CLI tests (issue #3): one command to a first result, and clear errors."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import relate

from accesstrace.cli import main

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    if not (ROOT / "demo" / "history.py").exists():
        pytest.skip("demo/history.py (issue #5) is not in this checkout")
    tmp = tmp_path_factory.mktemp("cli")
    cfg = tmp / "accesstrace.toml"
    manual = (tmp / "manual").as_posix()
    cfg.write_text(f'[evidence]\nmanual = "{manual}"\nautomated = "{(tmp / "automated").as_posix()}"\n', encoding="utf-8")
    store = tmp / "acr.rl"
    base = ["--config", str(cfg), "--store", str(store), "--no-color"]
    assert main(base + ["demo", "--reports", str(tmp / "reports"), "--no-web"]) == 0
    return tmp, base, store


def test_demo_writes_store_and_reports(built):
    tmp, _, store = built
    assert store.is_file()
    html = (tmp / "reports" / "acr.html").read_text(encoding="utf-8")
    md = (tmp / "reports" / "acr.md").read_text(encoding="utf-8")
    assert '<html lang="en">' in html and "<caption>" in html and 'scope="col"' in html
    assert "Does not hold" in md and "Needs Re-verification" in md


def test_status_at_release_holds(built, capsys):
    _, base, _ = built
    assert main(base + ["status", "--at", "v1.2", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["claim"] == "Holds"
    assert len(data["criteria"]) == 55


def test_impact_of_modal_commit(built, capsys):
    _, base, _ = built
    assert main(base + ["impact", "HEAD~1..HEAD", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    changed = {c["sc"]: c["after"] for c in data["status_changes"]}
    assert changed["2.1.2"] == "Needs Re-verification" and changed["2.4.3"] == "Needs Re-verification"
    assert set(data["retest_manual"]) == {"cart", "checkout"}
    assert data["changed"][0]["path"] == "src/components/Modal.js"


def test_impact_of_readme_commit_is_empty(built, capsys):
    _, base, _ = built
    assert main(base + ["impact", "HEAD~2", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["stale"] == [] and data["status_changes"] == []


def test_pr_comment(built, capsys):
    _, base, _ = built
    assert main(base + ["pr-comment", "HEAD~1..HEAD"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("### AccessTrace")
    assert "| 2.1.2 No Keyboard Trap | Supports | **Needs Re-verification** |" in out


def test_record_turns_criteria_green_and_saves_the_file(built, capsys):
    tmp, base, store = built
    assert main(base + ["record", "--page", "cart", "--page", "checkout", "--criterion", "2.1.2",
                        "--criterion", "2.4.3", "--result", "pass", "--tester", "Test Runner (demo)",
                        "--notes", "Keyboard re-test"]) == 0
    out = capsys.readouterr().out
    assert "2.1.2: Needs Re-verification -> Supports" in out
    saved = json.loads((tmp / "manual" / "M12.json").read_text(encoding="utf-8"))
    assert saved["pages"] == ["cart", "checkout"] and len(saved["commit"]) == 40
    conn = relate.connect(str(store), read_only=True)
    bookmark = conn.execute("MATCH (e:Evidence {id: 'M12'}) RETURN e.bookmark AS b").single()["b"]
    conn.close()
    assert bookmark and bookmark.startswith("relate:")


def test_errors_are_short_and_exit_2(tmp_path, capsys):
    assert main(["--store", str(tmp_path / "none.rl"), "status"]) == 2
    assert "store not found" in capsys.readouterr().err
    assert main(["--store", str(tmp_path / "x.rl"), "build", "--repo", str(tmp_path)]) == 2
    assert "not a git repository" in capsys.readouterr().err
    assert main(["--config", str(tmp_path / "missing.toml"), "status"]) == 2
    assert "config file not found" in capsys.readouterr().err


def test_locked_store(built, capsys):
    _, base, store = built
    holder = relate.connect(str(store))
    try:
        assert main(base + ["status"]) == 2
        assert "open in another process" in capsys.readouterr().err
    finally:
        holder.close()
