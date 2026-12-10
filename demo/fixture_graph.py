"""Temporary sample graph for the browser view (issue #9).

It follows the graph model in the design doc so the web view can be built
before the repository scanner (#1), the demo history (#5) and the real
evidence (#6, #7) land. Once `store/acr.rl` exists, export that instead:

    python -m accesstrace.export_web --store store/acr.rl

Everything here is sample data. Testers are fictional and marked "(demo)".
"""
from __future__ import annotations

import json
from pathlib import Path

import relate

ROOT = Path(__file__).resolve().parents[1]
WCAG = json.loads((ROOT / "accesstrace" / "data" / "wcag22.json").read_text(encoding="utf-8"))

PAGES = {
    "home": ("index.html", "Home", ["Header", "Footer", "Carousel", "ProductCard"]),
    "products": ("products.html", "All gear", ["Header", "Footer", "ProductCard"]),
    "product": ("product.html", "Ridgeline 2P Tent", ["Header", "Footer", "Button", "Rating", "Toast"]),
    "cart": ("cart.html", "Your cart", ["Header", "Footer", "Button", "Modal"]),
    "checkout": ("checkout.html", "Checkout", ["Header", "Footer", "Button", "FormField", "Modal"]),
    "account": ("account.html", "Sign in", ["Header", "Footer", "Button", "FormField"]),
}
USES = {
    "Header": ["SkipLink", "NavMenu", "SearchBox"],
    "SearchBox": ["Button"],
    "ProductCard": ["Button", "Rating"],
    "Carousel": ["Button"],
    "Modal": ["Button"],
}
COMPONENT_FILES = {
    "Header": ["src/components/Header.js"],
    "SkipLink": ["src/components/SkipLink.js"],
    "NavMenu": ["src/components/NavMenu.js"],
    "SearchBox": ["src/components/SearchBox.js"],
    "Footer": ["src/components/Footer.js"],
    "Button": ["src/components/Button.js", "src/components/Button.css"],
    "ProductCard": ["src/components/ProductCard.js"],
    "Rating": ["src/components/Rating.js"],
    "Carousel": ["src/components/Carousel.js", "src/components/Carousel.css"],
    "Modal": ["src/components/Modal.js", "src/components/Modal.css"],
    "FormField": ["src/components/FormField.js", "src/components/FormField.css"],
    "Toast": ["src/components/Toast.js"],
    "GlobalStyles": ["src/styles/base.css"],
}
ALL_KINDS = list(WCAG["change_kinds"].keys())

# (seq, message, tag, {path: kinds})
COMMITS = [
    (1, "Initial storefront", None, None),  # touches every file, all kinds
    (2, "Add product reviews", None, {
        "src/components/Rating.js": ["semantics", "structure", "content"],
        "src/components/ProductCard.js": ["structure", "content"],
    }),
    (3, "Accessibility fixes from audit", None, {
        "src/components/SkipLink.js": ["interaction", "style"],
        "src/components/FormField.js": ["semantics", "interaction"],
    }),
    (4, "Release 1.2", "v1.2", {"CHANGELOG.md": ["content"]}),
    (5, "Update README", None, {"README.md": ["content"]}),
    (6, "Rebrand: new primary colour", None, {"src/components/Button.css": ["style"]}),
    (7, "Close modal on outside click", None, {"src/components/Modal.js": ["interaction"]}),
]

ALL_PAGES = list(PAGES)
AXE_CRITERIA = ["1.1.1", "1.3.1", "1.3.5", "1.4.3", "2.4.2", "2.4.4", "2.5.8", "3.1.1", "4.1.2"]

# id, seq, method, tester, pages, examined components, supports, refutes, notes
EVIDENCE = [
    *[(f"axe-{p}-v1.2", 4, "automated", "axe-core (automated)", [p], [], AXE_CRITERIA, [],
       "Automated scan with the WCAG 2.2 A/AA rule set. No violations.") for p in ALL_PAGES],
    *[(f"axe-{p}-c6", 6, "automated", "axe-core (automated)", [p], [],
       [c for c in AXE_CRITERIA if c != "1.4.3"], ["1.4.3"],
       "Re-scan after the rebrand. color-contrast fails on every Button.") for p in ALL_PAGES],
    ("M1", 4, "manual", "Lan Pham (demo)", ["cart", "checkout"], [],
     ["2.1.1", "2.1.2", "2.4.3", "2.4.7", "2.4.11"], [],
     "Keyboard only. Opened Shipping options and Order summary dialogs: focus moves in, Tab stays inside, Escape closes, focus returns to the opener."),
    ("M2", 4, "assistive-tech", "Sam Okafor (demo)", ["product"], [],
     ["1.1.1", "1.3.1", "2.5.3", "4.1.2", "4.1.3"], [],
     "NVDA with Firefox. Rating is read as 'Rated 5 out of 5'; Add to cart announces the status message."),
    ("M3", 4, "manual", "Lan Pham (demo)", ALL_PAGES, [],
     ["1.4.1", "1.4.3", "1.4.11"], [],
     "Contrast checked with a colour picker, including hover and focus states. Text at least 4.5:1, focus ring and borders at least 3:1."),
    ("M4", 4, "manual", "Sam Okafor (demo)", ALL_PAGES, [],
     ["1.3.4", "1.4.4", "1.4.10", "1.4.12"], [],
     "Zoom to 400%, 320 px viewport, text-spacing bookmarklet. No loss of content, no horizontal scrolling."),
    ("M5", 4, "manual", "Lan Pham (demo)", ["checkout", "account"], ["FormField"],
     ["1.3.5", "3.3.1", "3.3.2", "3.3.3", "3.3.7"], [],
     "Submitted empty and invalid forms. Errors are named in text, linked with aria-describedby, and focus moves to the first error."),
    ("M6", 4, "manual", "Sam Okafor (demo)", ALL_PAGES, [],
     ["1.3.1", "1.3.2", "2.4.1", "2.4.2", "2.4.6", "3.1.1", "3.1.2"], [],
     "Headings outline, landmarks, page titles, skip link and reading order checked on every page."),
    ("M7", 4, "manual", "Lan Pham (demo)", ALL_PAGES, ["Header", "Footer", "NavMenu"],
     ["2.4.5", "3.2.3", "3.2.4", "3.2.6"], [],
     "Navigation, search and the help link appear in the same place and order on every page."),
    ("M8", 4, "manual", "Sam Okafor (demo)", ["home"], ["Carousel"],
     ["2.2.1", "2.2.2", "2.3.1"], [],
     "Carousel advances every 6 s and has a visible Pause button that is reachable by keyboard. Nothing flashes."),
    ("M9", 4, "manual", "Lan Pham (demo)", ["account"], ["FormField"],
     ["3.3.8"], [],
     "Sign-in allows paste and password managers; no cognitive test."),
    ("M10", 4, "manual", "Sam Okafor (demo)", ["checkout"], ["Modal", "FormField"],
     ["3.2.1", "3.2.2", "3.3.4"], [],
     "Order summary can be reviewed before placing the order. Focus and input do not change context on their own."),
    ("M11", 4, "manual", "Lan Pham (demo)", ALL_PAGES, [],
     ["1.3.3", "1.4.5", "1.4.13", "2.1.4", "2.5.2"], [],
     "No instructions rely on shape or position, no images of text, no content that appears on hover, no single-key shortcuts, buttons act on release."),
]
NOT_APPLICABLE = (["1.2.1", "1.2.2", "1.2.3", "1.2.4", "1.2.5", "1.4.2", "2.5.1", "2.5.4", "2.5.7"],
                  "The store has no audio, video, multipoint or path gestures, motion actuation or dragging.")
FINDINGS = [  # (evidence id, rule, impact, criterion, component, help)
    *[(f"axe-{p}-c6", "color-contrast", "serious", "1.4.3", "Button",
       "Elements must meet minimum color contrast ratio thresholds") for p in ALL_PAGES],
]


def build(conn: relate.Connection) -> None:
    conn.autocommit = False
    x = conn.execute
    x("CREATE (:ConformanceClaim {id: 'wcag22aa', title: 'Fernway Outfitters conforms to WCAG 2.2 Level AA', standard: 'WCAG 2.2', level: 'AA'})")
    for c in WCAG["criteria"]:
        x("MATCH (k:ConformanceClaim) CREATE (k)-[:REQUIRES]->(:Criterion {sc: $sc, name: $name, level: $level, affected_by: $ab})",
          {"sc": c["sc"], "name": c["name"], "level": c["level"], "ab": c["affected_by"]})
    for comp, files in COMPONENT_FILES.items():
        x("CREATE (:Component {name: $n})", {"n": comp})
        for f in files:
            x("MATCH (c:Component {name: $n}) CREATE (:File {path: $p})-[:DEFINES]->(c)", {"n": comp, "p": f})
    for parent, kids in USES.items():
        for k in kids:
            x("MATCH (a:Component {name: $a}), (b:Component {name: $b}) CREATE (a)-[:USES]->(b)", {"a": parent, "b": k})
    for name, (route, title, comps) in PAGES.items():
        x("CREATE (p:Page {name: $n, route: $r, title: $t})", {"n": name, "r": route, "t": title})
        for f in (route, f"src/pages/{name}.js"):
            x("MATCH (p:Page {name: $n}) CREATE (:File {path: $f})-[:DEFINES]->(p)", {"n": name, "f": f})
        for c in comps + ["GlobalStyles"]:
            x("MATCH (p:Page {name: $n}), (c:Component {name: $c}) CREATE (p)-[:RENDERS]->(c)", {"n": name, "c": c})
    for path in ("CHANGELOG.md", "README.md"):
        x("CREATE (:File {path: $p})", {"p": path})
    for seq, msg, tag, touched in COMMITS:
        x("CREATE (:Commit {seq: $s, sha: $sha, short: $short, message: $m, tag: $tag, author: 'Fernway dev (demo)'})",
          {"s": seq, "sha": f"fixture{seq:033d}", "short": f"c{seq}", "m": msg, "tag": tag})
        if seq > 1:
            x("MATCH (a:Commit {seq: $s}), (b:Commit {seq: $p}) CREATE (a)-[:PARENT]->(b)", {"s": seq, "p": seq - 1})
        if touched is None:
            x("MATCH (c:Commit {seq: $s}), (f:File) CREATE (c)-[:TOUCHED {kinds: $k}]->(f)", {"s": seq, "k": ALL_KINDS})
        else:
            for path, kinds in touched.items():
                x("MATCH (c:Commit {seq: $s}), (f:File {path: $p}) CREATE (c)-[:TOUCHED {kinds: $k}]->(f)",
                  {"s": seq, "p": path, "k": kinds})
    for eid, seq, method, tester, pages, examined, sup, ref, notes in EVIDENCE:
        x("MATCH (c:Commit {seq: $s}) CREATE (e:Evidence {id: $id, method: $m, tester: $t, notes: $n, sample: true})-[:OBSERVED_AT]->(c)",
          {"s": seq, "id": eid, "m": method, "t": tester, "n": notes})
        for p in pages:
            x("MATCH (e:Evidence {id: $id}), (p:Page {name: $p}) CREATE (e)-[:COVERS]->(p)", {"id": eid, "p": p})
        for c in examined:
            x("MATCH (e:Evidence {id: $id}), (c:Component {name: $c}) CREATE (e)-[:EXAMINED]->(c)", {"id": eid, "c": c})
        for sc in sup:
            x("MATCH (e:Evidence {id: $id}), (k:Criterion {sc: $sc}) CREATE (e)-[:SUPPORTS]->(k)", {"id": eid, "sc": sc})
        for sc in ref:
            x("MATCH (e:Evidence {id: $id}), (k:Criterion {sc: $sc}) CREATE (e)-[:REFUTES]->(k)", {"id": eid, "sc": sc})
    na_ids, na_note = NOT_APPLICABLE
    x("MATCH (c:Commit {seq: 4}) CREATE (e:Evidence {id: 'NA-1', method: 'review', tester: 'Lan Pham (demo)', notes: $n, sample: true})-[:OBSERVED_AT]->(c)",
      {"n": na_note})
    for p in ALL_PAGES:
        x("MATCH (e:Evidence {id: 'NA-1'}), (p:Page {name: $p}) CREATE (e)-[:COVERS]->(p)", {"p": p})
    for sc in na_ids:
        x("MATCH (e:Evidence {id: 'NA-1'}), (k:Criterion {sc: $sc}) CREATE (e)-[:NOT_APPLICABLE]->(k)", {"sc": sc})
    for i, (eid, rule, impact, sc, comp, help_) in enumerate(FINDINGS):
        x("MATCH (e:Evidence {id: $id}), (k:Criterion {sc: $sc}), (c:Component {name: $c}) "
          "CREATE (e)-[:FOUND]->(f:Finding {id: $fid, rule: $r, impact: $i, help: $h})-[:VIOLATES]->(k), (f)-[:IN]->(c)",
          {"id": eid, "sc": sc, "c": comp, "fid": f"F{i + 1}", "r": rule, "i": impact, "h": help_})
    conn.commit()
    conn.autocommit = True
