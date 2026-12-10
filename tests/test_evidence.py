"""End-to-end ingestion of manual and automated (axe-core) evidence."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
import relate

from accesstrace.config import Config
from accesstrace.graph import EvidenceError
from accesstrace.ingest_evidence import automated_records, ingest_evidence, main
from accesstrace.ingest_repo import ingest
from accesstrace.status import Claim, Status, compute, resolve_ref

ROOT = Path(__file__).resolve().parents[1]


def _evidence_cfg() -> Config:
    return Config(
        manual=str(ROOT / "demo" / "evidence" / "manual"),
        automated=str(ROOT / "demo" / "evidence" / "automated"),
    )


@pytest.fixture(scope="module")
def store():
    subprocess.run([sys.executable, str(ROOT / "demo" / "history.py")], check=True, capture_output=True)
    conn = relate.connect(":memory:")
    cfg = _evidence_cfg()
    ingest(conn, ROOT / ".demo-work", cfg)
    ingest_evidence(conn, cfg)
    yield conn
    conn.close()


def test_v12_claim_holds(store):
    assert compute(store, resolve_ref(store, "v1.2")).claim == Claim.HOLDS


def test_commit_6_contrast_failure_and_finding(store):
    r6 = compute(store, 6).by_sc()
    assert r6["1.4.3"].status == Status.FAILS
    rows = list(
        store.execute(
            "MATCH (f:Finding {rule: 'color-contrast'})-[:IN]->(:Component {name: 'Button'}), "
            "(f)-[:VIOLATES]->(:Criterion {sc: '1.4.3'}) "
            "RETURN f.id AS id"
        )
    )
    assert len(rows) >= 1


def test_commit_1_searchbox_label_not_supports(store):
    r1 = compute(store, 1).by_sc()
    assert r1["1.3.1"].status != Status.SUPPORTS or r1["4.1.2"].status != Status.SUPPORTS


def test_fulltext_indexes(store):
    notes_ids = [
        r["id"]
        for r in store.execute(
            "CALL db.index.fulltext.queryNodes('evidence_notes', 'Escape') YIELD node RETURN node.id AS id"
        )
    ]
    assert "M1" in notes_ids

    help_ids = [
        r["id"]
        for r in store.execute(
            "CALL db.index.fulltext.queryNodes('finding_help', 'contrast') YIELD node RETURN node.id AS id"
        )
    ]
    assert len(help_ids) >= 1


def test_reingest_rolls_back_on_duplicate_id(store):
    before = store.execute("MATCH (e:Evidence) RETURN count(e) AS n").single()["n"]
    with pytest.raises(EvidenceError):
        ingest_evidence(store, _evidence_cfg())
    after = store.execute("MATCH (e:Evidence) RETURN count(e) AS n").single()["n"]
    assert after == before


def test_unknown_route_and_cli_error(store, tmp_path):
    bad = tmp_path / "c1-bad.json"
    bad.write_text('{"commit": "HEAD", "axe_version": "4.14.1", "pages": {"missing.html": {"violations": [], "passed_criteria": ["1.1.1"]}}}')
    with pytest.raises(EvidenceError, match="unknown page route: missing.html"):
        automated_records(store, bad)

    cfg_file = tmp_path / "accesstrace.toml"
    cfg_file.write_text(f'[evidence]\nmanual = "{(tmp_path / "m").as_posix()}"\nautomated = "{tmp_path.as_posix()}"\n')
    assert main(["--store", ":memory:", "--config", str(cfg_file)]) == 1
