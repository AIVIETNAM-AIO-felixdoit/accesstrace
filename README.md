<!-- Banner: docs/banner.png, added together with the Devpost thumbnail -->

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

*Planned. Each line gets a concrete example and a screenshot once it works.*

- Impact of a change: `accesstrace impact HEAD~1..HEAD` lists the evidence a commit invalidated, the criteria affected and the pages to retest.
- Living ACR: `accesstrace report` generates a VPAT-style report whose statuses follow the code, with the evidence behind every line.
- Time travel: the ACR as it stood at any past commit.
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

## Scope: what is real and what is sample data

| Part | Real or sample |
| --- | --- |
| WCAG 2.2 A and AA criteria | Real (55 success criteria) |
| Demo app, Fernway Outfitters | Fictional store built for this project: 6 pages, 12 components and a shared stylesheet, plain HTML and ES modules so every commit can be scanned without a build step |
| Run on a real open-source React project | Real repository and real commits, change impact only, no manual evidence (coming) |
| Demo commit history | Generated by a script with fixed authors and dates, so commit hashes are the same on every machine |
| axe-core results | Real scans of every demo commit, committed in `demo/evidence/automated/` (`python -m accesstrace.scan`, needs Playwright Chromium) |
| Manual test records | Sample records with fictional testers, marked "(demo)" |

## Setup and run

*Coming with the first working build: prerequisites, install, and one command (`accesstrace demo`) that reaches a first result.*

## Where the data lives

`store/acr.rl` (coming).

## Results

*Coming: how many pieces of evidence and criteria each demo commit invalidates, compared with re-running everything after every change.*

## Error handling

*Coming.*

## Limitations

- Change kinds are guessed from the diff with patterns, so some changes will be classified wrong.
- Component discovery expects one component per file under a components folder. It will read `.js`, `.jsx`, `.ts`, `.tsx` and `.vue` imports; other layouts need settings in `accesstrace.toml`.

## Third-party libraries and licenses

| Library or asset | Use | License |
| --- | --- | --- |
| [Relate](https://github.com/relatedb/relate) (`relate-db`, `@relate/relate-wasm`) | Embedded graph database | Apache-2.0 |
| [axe-core](https://github.com/dequelabs/axe-core) 4.14.1, vendored unmodified in `accesstrace/vendor/axe-core/` | Automated accessibility scans | MPL-2.0 |

AccessTrace is licensed under the [Apache License 2.0](LICENSE).
