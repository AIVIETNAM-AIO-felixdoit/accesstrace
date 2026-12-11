![AccessTrace: an embossed dependency tree runs from a commit to a grid of accessibility criteria; most are stamped with a green check, a few turn amber for re-verification and one is a red X](docs/banner.jpg)

# AccessTrace

**A living accessibility conformance report: every commit tells you which accessibility evidence went stale and which "Supports" claims in your ACR are no longer proven.**

![Status](https://img.shields.io/badge/status-work%20in%20progress-orange)
![Built with Relate](https://img.shields.io/badge/built%20with-Relate%20by%20Neo4j-018bff)
![WCAG 2.2 AA](https://img.shields.io/badge/WCAG-2.2%20AA-1f5c4a)
![Python](https://img.shields.io/badge/python-3.10%2B-3776ab)
![License](https://img.shields.io/badge/license-Apache--2.0-blue)

- **[Live demo](https://aivietnam-aio-felixdoit.github.io/accesstrace/web/)**: graph view in the browser on Relate WebAssembly, nothing to install. Currently runs on the sample graph; the real store replaces it as parts land.
- **2-minute video**: the full loop from commit to stale evidence to re-verification (coming)
- Built during the **Relate by Neo4j Hackathon** (Devpost, November to December 2026). New project, started during the contest.

## For judges

| Judging criterion | Where to look |
| --- | --- |
| Relate and connected context (30) | [How it uses Relate](#how-it-uses-relate), [How it works](#how-it-works) |
| Functionality and completeness (25) | [Features](#features), [Scope](#scope-what-is-real-and-what-is-sample-data), [Results](#results) |
| Usefulness (20) | [Use case](#use-case) |
| Documentation and reproducibility (15) | [Setup and run](#setup-and-run), [Where the data lives](#where-the-data-lives) |
| Creativity (10) | [Use case](#use-case), [How it works](#how-it-works) |

## Use case

Teams that sell software to governments and large companies publish an Accessibility Conformance Report (ACR, usually built on the VPAT template). It states, criterion by criterion, whether the product meets WCAG 2.2 AA. The report is written once, after an audit. The code changes every day.

Automated checkers such as axe-core find only part of the issues. Keyboard behaviour, focus order and screen reader output still need a person to test them. Nobody can say whether last month's manual test still holds for today's code, so the ACR quietly drifts out of date.

The relationships that matter: which pages render which components, which files define them, which commits touched those files, what each test examined and at which commit, and which WCAG criterion each test proves.

**Who benefits:** accessibility engineers, frontend leads, and whoever signs the ACR that goes to customers.

## Features

- Impact of a change: `accesstrace impact HEAD~1..HEAD` lists the evidence a commit invalidated, the criteria affected and the pages to retest, by hand or by re-scan. `--working-tree` does the same before you commit.
- Living ACR: `accesstrace report` generates a VPAT-style report whose statuses follow the code, with the evidence behind every line.
- Time travel: `accesstrace status --at v1.2` or `report --at REF` shows the ACR as it stood at any past commit.
- Recording a retest: `accesstrace record` checks every name against the graph, so a typo in a page or criterion is refused instead of silently stored.
- Browser graph view on Relate WebAssembly, with a commit timeline you can drag.
- Works beyond the demo: the repository scanner reads React, TypeScript and Vue imports, shown on a real open-source React project.
- Real axe-core scans mapped back to components through `data-component` attributes.
- Pull request comment through a GitHub Action.
- MCP server so a coding agent can ask "what must be retested if I change Modal?" before it edits code.

## How it works

```mermaid
flowchart BT
  Commit -- "TOUCHED (kinds)" --> File
  File -- DEFINES --> Component
  File -- DEFINES --> Page
  Page -- RENDERS --> Component
  Component -- USES --> Component
  Evidence -- COVERS --> Page
  Evidence -- EXAMINED --> Component
  Evidence -- OBSERVED_AT --> Commit
  Evidence -- "SUPPORTS / REFUTES" --> Criterion
  Evidence -- FOUND --> Finding
  Finding -- VIOLATES --> Criterion
  Finding -- IN --> Component
  ConformanceClaim -- REQUIRES --> Criterion
```

A piece of evidence goes stale when three things are true:

1. A commit landed after the commit the evidence was observed at.
2. That commit touched a file of a component inside the scope the evidence examined, following `RENDERS` and `USES` down from the page.
3. The kind of change (style, semantics, structure, interaction, content, media, timing) can affect the criterion the evidence proves. A button colour change invalidates the contrast check (1.4.3) but not the alt-text check (1.1.1). The mapping lives in [`accesstrace/data/wcag22.json`](accesstrace/data/wcag22.json).

Each criterion then gets a VPAT status (Supports, Partially Supports, Does Not Support, Not Applicable, Not Evaluated) plus one new status, **Needs Re-verification**. The conformance claim holds only when every criterion is Supports or Not Applicable.

## How it uses Relate

- **Mode:** single file, `store/acr.rl`.
- **Why this mode:** an ACR is a document you publish. One file can be committed next to the code, opened by anyone, and handed over with the report as evidence that can be checked again.
- **What the graph models:** the argument behind the ACR, from the conformance claim down through WCAG criteria and test evidence to the pages, components, files and commits that evidence depends on.

| Relate capability | Used for |
| --- | --- |
| Embedded Python (`relate-db`) | The whole CLI: ingest and query in process |
| Cypher variable-length traversals | Commit to file to component to page to evidence to criterion |
| Transactions and bookmarks | Each batch of evidence is written atomically; its bookmark is stored as provenance |
| Full-text index | Finding earlier notes and findings similar to a stale piece of evidence |
| WebAssembly build | The browser graph view and live demo |
| MCP | Coding agents query the graph before changing code |

## MCP server

Install the MCP extra:

```bash
pip install -e ".[mcp]"
```

Register the server in Claude Code:

```bash
claude mcp add accesstrace -- python -m accesstrace.mcp_server --store store/acr.rl
```

Or add it to `.cursor/mcp.json` in Cursor:

```json
{
  "mcpServers": {
    "accesstrace": {
      "command": "python",
      "args": ["-m", "accesstrace.mcp_server", "--store", "store/acr.rl"]
    }
  }
}
```

| Tool | What it does |
| --- | --- |
| `impact_of_change` | Compute invalidated evidence and criteria for a commit `ref` or changed `paths` |
| `criterion_status` | Return VPAT status, page states, evidence, and claim for a WCAG criterion at `at` |
| `pages_to_retest` | List pages and criteria to retest if `component` changes (filter with `kinds`) |
| `read_cypher` | Run a read-only Cypher query against the store (up to 200 rows) |

Example: ask *"What must be retested if I change Modal?"* The agent calls `pages_to_retest("Modal", ["interaction"])` and gets manual retests on `cart` (`1.4.13, 2.1.1, 2.1.2, 2.1.4, 2.4.3, 2.4.7, 2.4.11, 2.5.2`) and `checkout` (`1.4.13, 2.1.1, 2.1.2, 2.1.4, 2.4.3, 2.4.7, 2.4.11, 2.5.2, 3.2.1, 3.2.2, 3.3.4`).

If you have the Relate CLI installed, you can also use Relate's built-in MCP server:

```bash
relate serve --mcp stdio --database store/acr.rl --read-only
```

Note: only one process can open a `.rl` file at a time. Close the MCP server before running `accesstrace build` or `accesstrace record`.

## Pull request comments

[`.github/workflows/accesstrace.yml`](.github/workflows/accesstrace.yml) runs on pull requests touching `demo/app-base/**`. It builds `.demo-work` with `accesstrace demo --no-web`, applies the PR diff to `.demo-work`, runs `accesstrace pr-comment --working-tree --repo .demo-work`, and posts the Markdown impact summary as a PR comment.

## Scope: what is real and what is sample data

| Part | Real or sample |
| --- | --- |
| WCAG 2.2 A and AA criteria | Real (55 success criteria) |
| Demo app, Fernway Outfitters | Fictional store built for this project: 6 pages, 12 components and a shared stylesheet, plain HTML and ES modules so every commit can be scanned without a build step |
| Run on a real open-source React project | Real repository and real commits, change impact only, no manual evidence: see [Beyond the demo](#beyond-the-demo-a-real-react-project) |
| Demo commit history | Generated by a script with fixed authors and dates, so commit hashes are the same on every machine |
| axe-core results | Real scans of every demo commit, committed in `demo/evidence/automated/` (`python -m accesstrace.scan`, needs Playwright Chromium) |
| Manual test records | Sample records with fictional testers, marked "(demo)" |

## Setup and run

**Prerequisites:** Python 3.10 or newer and git. No API key, no server, no account. Tested on Windows 11 with Python 3.12 and `relate-db` 1.6.0.

```bash
git clone https://github.com/AIVIETNAM-AIO-felixdoit/accesstrace
cd accesstrace
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -e ".[test]"
accesstrace demo
```

`accesstrace demo` is the one command to a first result. It builds the demo repository in `.demo-work/` with fixed authors and dates (so the commit hashes match the ones below on every machine), scans it into `store/acr.rl`, loads the evidence, replays every commit, prints the criteria that need work, writes `reports/acr.html` and `reports/acr.md`, and exports the graph for the browser view.

Then try:

```bash
accesstrace impact HEAD~1..HEAD          # what the last commit invalidated
accesstrace status --at v1.2             # the report as it stood at the audit
accesstrace record --page cart --page checkout --criterion 2.1.2 --criterion 2.4.3 --result pass --tester "Your Name"
accesstrace report --out reports/acr.html
accesstrace pr-comment HEAD~1..HEAD      # Markdown for a pull request comment
```

| Command | What it does |
| --- | --- |
| `accesstrace demo` | Demo repository, graph, evidence, replay, ACR and web data in one go |
| `accesstrace build --repo PATH` | Scan any git repository and its history into the store (settings in `accesstrace.toml`) |
| `accesstrace status [--at REF] [--open] [--json]` | The 55 criteria at HEAD or at any commit: `HEAD~2`, `v1.2`, a hash |
| `accesstrace impact [A..B \| REF] [--json]` | Changed files, the components and pages they reach, the evidence that went stale, status changes, what to retest by hand and what to re-scan |
| `accesstrace impact --working-tree` | The same for uncommitted changes, computed on a copy of the store |
| `accesstrace record ...` | Record a manual test; the record is checked, written in one transaction with its Relate bookmark, and saved as JSON |
| `accesstrace report [--at REF] [--out FILE]` | VPAT-style ACR in HTML and Markdown |
| `accesstrace pr-comment [A..B]` | Markdown summary for a pull request |
| `accesstrace export-web` | Graph for the browser view in `web/data/` |

Tests: `pytest` (49 tests, about 20 seconds; the MCP tests need `pip install -e ".[mcp]"`).

To scan another repository, copy [`accesstrace.toml`](accesstrace.toml), set the component folders and page files, and run `accesstrace build --repo PATH`.

## Where the data lives

| Path | What |
| --- | --- |
| [`store/acr.rl`](store/acr.rl) | The Relate store, one file, built at the last demo commit. Open it with `relate.connect("store/acr.rl", read_only=True)` from Python or with the Relate CLI. |
| [`reports/acr.html`](reports/acr.html), [`reports/acr.md`](reports/acr.md) | The ACR generated from that store |
| [`web/data/graph.cypher`](web/data/graph.cypher) | The same graph as a Cypher script for the WebAssembly view |
| `demo/evidence/manual/*.json`, `demo/evidence/automated/` | Evidence records (one JSON per manual test); `accesstrace record` adds files here |
| [`accesstrace/data/wcag22.json`](accesstrace/data/wcag22.json) | The 55 WCAG 2.2 A/AA criteria and the kinds of change that can affect each |

`accesstrace demo` loads these files; the store and reports in this repository are built from them. If the folders are empty it falls back to the sample evidence in [`demo/sample_evidence.py`](demo/sample_evidence.py) and says so.

## Results

Replaying the demo history (`accesstrace demo`). "Manual checks to redo" counts page × criterion pairs out of the 170 that manual and assistive-technology tests covered at the v1.2 audit.

| Commit | Change | Manual checks to redo | Automated re-scans | Criteria that changed | Claim |
| --- | --- | --- | --- | --- | --- |
| `96f6c73` Release 1.2 | audit | | | | Holds |
| `93f1a74` Update README | `README.md` | 0 of 170 | none | 0 | Holds |
| `a3332b2` Rebrand: new primary colour | `Button.css` (style) | 58 of 170 | done at this commit: color-contrast fails on Button | 11 | Does not hold |
| `03edc27` Close modal on outside click | `Modal.js` (interaction) | 19 of 170, only on Cart and Checkout | none: axe ran at this commit and finds nothing new | 8 | Does not hold |

Without the graph, a team either re-runs all 170 manual checks after every change or trusts an ACR that no longer matches the code. The README commit changes nothing, which shows the tool does not raise false alarms; the Modal commit is the case automated tools miss: axe reports nothing, but the keyboard test of the dialog no longer proves 2.1.2 and 2.4.3.

These numbers come from the real axe-core scans of every demo commit and the 11 manual records at v1.2 (fictional testers, see [Scope](#scope-what-is-real-and-what-is-sample-data)).

### Beyond the demo: a real React project

The scanner also runs on [RealWorld React/Redux](https://github.com/gothinkster/react-redux-realworld-example-app) (MIT, commit `ee72eba`). It has no accessibility evidence, so this shows change impact only: commit → file → component → page. Its code is not copied into this repository; the settings are in [`examples/realworld/accesstrace.toml`](examples/realworld/accesstrace.toml).

```bash
git clone https://github.com/gothinkster/react-redux-realworld-example-app ../realworld
accesstrace --config examples/realworld/accesstrace.toml --store examples/realworld/realworld.rl build --repo ../realworld --no-evidence
accesstrace --store examples/realworld/realworld.rl impact 16e498f
```

Result: 8 pages, 24 components, 36 first-parent commits. Commit `16e498f` ("fix warnings", merged PR #53) changes 15 component files; the graph shows, for example, that `Comment.js` [style, semantics, structure, media] reaches only the Article page, while `ArticlePreview.js` reaches Home, Profile and ProfileFavorites, and `Header.js` reaches all 8 pages through the app shell (`every_page = ["Header"]`).

## Error handling

Every error is one line on stderr and exit code 2.

| Error | Cause | What to do |
| --- | --- | --- |
| `store not found: store/acr.rl` | No store built yet | Run `accesstrace demo` or `accesstrace build --repo PATH` |
| `store/acr.rl is open in another process` | A Relate file can be opened by one process at a time (an MCP server, `relate serve`, another command) | Close the other process and retry. A build that fails this way leaves the old store untouched |
| `not a git repository: PATH` | `--repo` is not a git work tree | Point `--repo` at a repository, or run `python demo/history.py` for the demo |
| `no pages found in PATH` | `[repo].pages` in `accesstrace.toml` matches nothing | Set the page pattern, e.g. `pages = ["src/pages/*.tsx"]` |
| `config file not found` | `--config` points to a missing file | Fix the path or drop `--config` |
| `unknown page: basket. Known pages: ...` | `record` or an evidence file names a page, component, criterion or commit the graph does not have | Use one of the names listed; nothing is written |
| `HEAD~9 goes past the first commit`, `unknown commit` | A ref that is not in the store | Use a tag, a hash, `HEAD~n`, or a git ref of the scanned repository; rebuild if the repository moved on |

## Limitations

- Change kinds are guessed from the diff with patterns, so some changes will be classified wrong. A changed line of plain logic that matches no pattern counts as `structure`, so the tool errs towards asking for a retest rather than staying silent.
- Component discovery expects one component per file under a components folder. It reads `.js`, `.jsx`, `.ts`, `.tsx` and `.vue` imports, `import()`, `export ... from`, `<script src>` and `<link href>`; components loaded by computed paths are not seen. Other layouts need settings in `accesstrace.toml`.
- Pages, components and their relationships are read at the current HEAD; replaying an older commit uses today's structure with that commit's evidence.
- History is read along the first parent (`git log --first-parent`), so a merged branch counts as one change.
- Traversals follow `RENDERS` and `USES` at most 6 levels deep.
- A "not applicable" note expires only when media or structure changes.

## Third-party libraries and licenses

| Library or asset | Use | License |
| --- | --- | --- |
| [Relate](https://github.com/relatedb/relate) (`relate-db`, `@relate/relate-wasm`) | Embedded graph database | Apache-2.0 |
| [axe-core](https://github.com/dequelabs/axe-core) 4.14.1, vendored unmodified in `accesstrace/vendor/axe-core/` | Automated accessibility scans | MPL-2.0 |

AccessTrace is licensed under the [Apache License 2.0](LICENSE).
