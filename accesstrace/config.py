"""Settings from `accesstrace.toml`, with defaults that fit the demo storefront.

Every key is optional. A minimal file for another repository:

    [repo]
    components = ["src/components"]
    pages = ["*.html"]

Lookup order: `--config PATH`, then `accesstrace.toml` in the current
folder, then `accesstrace.toml` at the root of the scanned repository.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib

CONFIG_NAME = "accesstrace.toml"


class ConfigError(Exception):
    pass


@dataclass
class Config:
    # [repo]
    components: list[str] = field(default_factory=lambda: ["src/components"])
    pages: list[str] = field(default_factory=lambda: ["*.html"])
    aliases: dict[str, str] = field(default_factory=dict)
    shared_styles: str = "GlobalStyles"
    every_page: list[str] = field(default_factory=list)  # layout components rendered around every page
    ignore: list[str] = field(default_factory=lambda: ["node_modules", "dist", "build", ".git", ".next", "coverage"])
    max_commits: int = 500
    # [claim]
    claim_id: str = "wcag22aa"
    claim_title: str = "Fernway Outfitters conforms to WCAG 2.2 Level AA"
    # [store]
    store: str = "store/acr.rl"
    # [evidence]
    manual: str = "demo/evidence/manual"
    automated: str = "demo/evidence/automated"
    source: Path | None = None


def load(path: str | Path | None = None, repo: str | Path | None = None) -> Config:
    candidates: list[Path] = []
    if path:
        p = Path(path)
        if not p.is_file():
            raise ConfigError(f"config file not found: {p}")
        candidates = [p]
    else:
        candidates = [Path.cwd() / CONFIG_NAME]
        if repo:
            candidates.append(Path(repo) / CONFIG_NAME)
    for p in candidates:
        if p.is_file():
            return _from_file(p)
    return Config()


def _from_file(p: Path) -> Config:
    try:
        data = tomllib.loads(p.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{p}: {e}") from e
    cfg = Config(source=p)
    repo = data.get("repo", {})
    for key in ("components", "pages", "ignore", "every_page"):
        if key in repo:
            v = repo[key]
            if isinstance(v, str):
                v = [v]
            if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
                raise ConfigError(f"{p}: [repo].{key} must be a list of strings")
            setattr(cfg, key, v)
    if "aliases" in repo:
        if not isinstance(repo["aliases"], dict):
            raise ConfigError(f"{p}: [repo].aliases must be a table, e.g. {{ \"@/\" = \"src/\" }}")
        cfg.aliases = {str(k): str(v) for k, v in repo["aliases"].items()}
    if "shared_styles" in repo:
        cfg.shared_styles = str(repo["shared_styles"])
    if "max_commits" in repo:
        cfg.max_commits = int(repo["max_commits"])
    claim = data.get("claim", {})
    cfg.claim_id = str(claim.get("id", cfg.claim_id))
    cfg.claim_title = str(claim.get("title", cfg.claim_title))
    cfg.store = str(data.get("store", {}).get("path", cfg.store))
    ev = data.get("evidence", {})
    cfg.manual = str(ev.get("manual", cfg.manual))
    cfg.automated = str(ev.get("automated", cfg.automated))
    return cfg
