"""Open and build the Relate store (`store/acr.rl`)."""
from __future__ import annotations

import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

import relate

from . import graph
from .config import Config
from .ingest_repo import ingest

ROOT = Path(__file__).resolve().parents[1]


class StoreError(Exception):
    pass


def open_store(path: str | Path, *, read_only: bool = True) -> relate.Connection:
    p = Path(path)
    if not p.exists():
        raise StoreError(f"store not found: {p}. Run `accesstrace demo`, or `accesstrace build --repo PATH`, first.")
    try:
        return relate.connect(str(p), read_only=read_only)
    except relate.OperationalError as e:
        if "lock" in str(e).lower():
            raise StoreError(f"{p} is open in another process (an MCP server, `relate serve` or another accesstrace "
                             f"command). A Relate file can be opened by one process at a time; close it and retry.") from e
        raise StoreError(f"cannot open {p}: {e}") from e


def repo_label(repo: Path) -> str:
    """The repository path as stored in the graph: relative when possible, never a home folder."""
    try:
        rel = os.path.relpath(repo.resolve(), Path.cwd().resolve())
    except ValueError:  # another drive on Windows
        return repo.name
    return repo.name if rel.startswith("..") else rel.replace("\\", "/")


def load_evidence(conn: relate.Connection, cfg: Config, *, sample_fallback: bool = False) -> dict:
    """Load the evidence folders in one transaction and stamp each record with its bookmark."""
    try:
        from . import ingest_evidence  # issue #7, when it lands
    except ImportError:
        ingest_evidence = None
    if ingest_evidence is not None and hasattr(ingest_evidence, "load_all"):
        ids = ingest_evidence.load_all(conn, cfg)
        if ids or not sample_fallback:
            return {"source": "accesstrace.ingest_evidence", "ids": ids, "skipped": [], "bookmark": None}

    skipped: list[str] = []
    conn.autocommit = False
    try:
        ids = graph.load_evidence_dir(conn, cfg.manual)
        ids += graph.load_evidence_dir(conn, cfg.automated, skip_unknown=True, skipped=skipped)
        source = "files"
        if not ids and sample_fallback:
            import sys
            sys.path.insert(0, str(ROOT))
            from demo.sample_evidence import sample_records
            ids = [graph.add_evidence(conn, r)["id"] for r in sample_records()]
            source = "sample"
        bookmark = conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.autocommit = True
    if bookmark:
        conn.execute("MATCH (e:Evidence) WHERE e.bookmark IS NULL SET e.bookmark = $b", {"b": bookmark})
    return {"source": source, "ids": ids, "skipped": skipped, "bookmark": bookmark}


def build_store(repo: str | Path, store: str | Path, cfg: Config, *, evidence: bool = True,
                sample_fallback: bool = False) -> dict:
    """Rebuild the store from the repository and the evidence files.

    The new store is written next to the old one and swapped in at the end,
    so a failed build leaves the previous store untouched.
    """
    target = Path(store)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Relate picks the single-file format from the .rl suffix, so the temporary store keeps it.
    tmp = target.with_name(target.stem + ".building" + (target.suffix or ".rl"))
    if tmp.is_dir():
        shutil.rmtree(tmp)
    elif tmp.exists():
        tmp.unlink()
    if target.is_dir():
        raise StoreError(f"{target} is a directory store; this build writes a single .rl file. Remove it or pick "
                         f"another --store path.")
    conn = relate.connect(str(tmp))
    try:
        info = ingest(conn, repo, cfg)
        conn.execute("CREATE (:Meta {repo: $r, built: $b, tool: 'accesstrace 0.1.0', mode: 'single file'})",
                     {"r": repo_label(Path(repo)), "b": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
        info["evidence"] = load_evidence(conn, cfg, sample_fallback=sample_fallback) if evidence else \
            {"source": "none", "ids": [], "skipped": [], "bookmark": None}
    except BaseException:
        conn.close()
        tmp.unlink(missing_ok=True)
        raise
    conn.close()
    try:
        os.replace(tmp, target)
    except PermissionError as e:
        tmp.unlink(missing_ok=True)
        raise StoreError(f"{target} is open in another process; close it and run the build again") from e
    info["store"] = str(target)
    return info


def meta(conn: relate.Connection) -> dict:
    row = conn.execute("MATCH (m:Meta) RETURN m.repo AS repo, m.built AS built LIMIT 1").single()
    return dict(row) if row else {}
