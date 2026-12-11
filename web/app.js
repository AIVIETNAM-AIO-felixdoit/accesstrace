import init, { RelateDb } from "./vendor/relate/relate.js";
import { computeStatus, STATUS } from "./status.js";

const NS = "http://www.w3.org/2000/svg";
const ST = {
  [STATUS.SUPPORTS]: "pass", [STATUS.PARTIAL]: "fail", [STATUS.FAILS]: "fail",
  [STATUS.STALE]: "stale", [STATUS.NA]: "na", [STATUS.NONE]: "none",
};
const MARK = { pass: "✓", stale: "!", fail: "✕", na: "–", none: "?" };
const CLAIM_CLASS = { "Holds": "holds", "At risk": "risk", "Does not hold": "fails", "Incomplete": "none" };
const METHOD = { automated: "axe", manual: "manual", "assistive-tech": "AT", review: "review" };
const COLS = ["file", "comp", "page", "ev", "crit", "claim"];
const DELAY = { file: 0, comp: 380, page: 760, ev: 1140, crit: 1520, claim: 1900 };
const W = 1180;

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const svg = (tag, attrs = {}, parent) => {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  if (parent) parent.appendChild(el);
  return el;
};

let run, meta, M, L, statusNow = null, head = null, selected = null, playing = null;
const statusCache = new Map();
const nodesEl = new Map();   // key -> <g>
const edgesEl = [];          // {from, to, el}
const columns = Object.fromEntries(COLS.map((c) => [c, []]));
const focusIdx = Object.fromEntries(COLS.map((c) => [c, 0]));

boot().catch((err) => {
  console.error(err);
  $("graph").innerHTML = `<p class="loading">Could not start the graph: ${esc(err.message)}</p>`;
});

// Loading message: the WASM download is the slow part, so it shows real progress.
function loadStep(text, fraction) {
  const step = document.getElementById("load-step"), fill = document.getElementById("load-fill");
  if (step && text) step.textContent = text;
  if (fill && fraction != null) fill.style.width = `${Math.round(fraction * 100)}%`;
}
const nextPaint = () => new Promise((r) => requestAnimationFrame(() => setTimeout(r, 0)));

async function fetchWithProgress(url, onProgress) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${url}: HTTP ${res.status}`);
  const total = Number(res.headers.get("content-length")) || 0;
  if (!res.body || !total) return res.arrayBuffer();
  const reader = res.body.getReader(), chunks = [];
  let got = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value); got += value.length;
    onProgress(Math.min(1, got / total));
  }
  const out = new Uint8Array(got);
  let o = 0;
  for (const c of chunks) { out.set(c, o); o += c.length; }
  return out.buffer;
}

async function boot() {
  const dataP = Promise.all([
    fetch("data/graph.cypher").then((r) => r.text()),
    fetch("data/meta.json").then((r) => r.json()),
  ]);
  const wasm = await fetchWithProgress(new URL("./vendor/relate/relate_bg.wasm", import.meta.url), (f) =>
    loadStep(`Downloading Relate WebAssembly: ${Math.round(f * 100)}% of about 9.5 MB…`, f * 0.7));
  loadStep("Starting Relate WebAssembly…", 0.72);
  await nextPaint();
  await init({ module_or_path: wasm });
  const db = new RelateDb();
  const [script, metaJson] = await dataP;
  meta = metaJson;
  loadStep(`Loading the graph into Relate: ${meta.nodes} nodes, ${meta.relationships} relationships…`, 0.8);
  await nextPaint();
  const failed = db.executeScript(script, null).map(JSON.parse).find((e) => e.error);
  if (failed) throw new Error(failed.error.message || JSON.stringify(failed.error));
  run = (q, p = {}) => {
    const r = JSON.parse(db.execute(q, JSON.stringify(p)));
    if (r.error) throw new Error(r.error.message || JSON.stringify(r.error));
    return r.rows;
  };
  loadStep("Computing the conformance report at every commit…", 0.92);
  await nextPaint();
  M = loadModel();
  L = computeLayout();
  drawGraph();
  buildTimeline();
  $("sample").hidden = !meta.sampleEvidence;
  const params = new URLSearchParams(location.search);
  const seqs = meta.commits.map((c) => c.seq);
  const at = Number(params.get("at"));
  setHead(seqs.includes(at) ? at : seqs.at(-1), false);
  if (params.has("play")) setTimeout(play, 1200);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") select(null); });
}

/* ---------------- model ---------------- */

function loadModel() {
  const pages = run("MATCH (p:Page) RETURN p.name AS name, p.title AS title, p.route AS route");
  const comps = run("MATCH (c:Component) RETURN c.name AS name");
  const uses = run("MATCH (a:Component)-[:USES]->(b:Component) RETURN a.name AS a, b.name AS b");
  const renders = run("MATCH (p:Page)-[:RENDERS]->(c:Component) RETURN p.name AS page, c.name AS comp");
  const files = run("MATCH (f:File) OPTIONAL MATCH (f)-[:DEFINES]->(t) RETURN f.path AS path, labels(t) AS labels, t.name AS target");
  const evidence = run("MATCH (e:Evidence)-[:OBSERVED_AT]->(c:Commit) RETURN e.id AS id, e.method AS method, e.tester AS tester, e.notes AS notes, c.seq AS seq, c.short AS short");
  const covers = run("MATCH (e:Evidence)-[:COVERS]->(p:Page) RETURN e.id AS ev, p.name AS page");
  const examined = run("MATCH (e:Evidence)-[:EXAMINED]->(c:Component) RETURN e.id AS ev, c.name AS comp");
  const proves = run("MATCH (e:Evidence)-[r:SUPPORTS|REFUTES|NOT_APPLICABLE]->(s:Criterion) RETURN e.id AS ev, type(r) AS verdict, s.sc AS sc");
  const findings = run("MATCH (e:Evidence)-[:FOUND]->(f:Finding)-[:IN]->(c:Component), (f)-[:VIOLATES]->(s:Criterion) RETURN e.id AS ev, f.rule AS rule, f.help AS help, f.impact AS impact, c.name AS comp, s.sc AS sc");
  const criteria = run("MATCH (:ConformanceClaim)-[:REQUIRES]->(s:Criterion) RETURN s.sc AS sc, s.name AS name, s.level AS level, s.affected_by AS affectedBy");
  const claim = run("MATCH (k:ConformanceClaim) RETURN k.title AS title").at(0) ?? { title: "Conformance claim" };

  const scKey = (sc) => sc.split(".").map((n) => n.padStart(3, "0")).join(".");
  criteria.sort((a, b) => scKey(a.sc).localeCompare(scKey(b.sc)));

  const usesOf = groupBy(uses, "a", "b");
  const rendersOf = groupBy(renders, "page", "comp");
  // every component a page reaches, with the path that reaches it
  const reach = {};
  for (const p of pages) {
    const paths = new Map();
    const queue = (rendersOf[p.name] || []).map((c) => [c, [c]]);
    while (queue.length) {
      const [c, path] = queue.shift();
      if (paths.has(c)) continue;
      paths.set(c, path);
      for (const k of usesOf[c] || []) queue.push([k, [...path, k]]);
    }
    reach[p.name] = paths;
  }
  const examinedOf = groupBy(examined, "ev", "comp");
  const coversOf = groupBy(covers, "ev", "page");
  const provesOf = {};
  for (const r of proves) (provesOf[r.ev] ||= []).push(r);
  // One node per manual record; automated scans are one node per page that shows the newest scan.
  const evNodes = [], nodeOfEv = {};
  for (const e of [...evidence].sort((a, b) => a.seq - b.seq)) {
    const page = (coversOf[e.id] || [])[0];
    const gid = e.method === "automated" && page ? `axe-${page}` : e.id;
    let n = evNodes.find((x) => x.gid === gid);
    if (!n) evNodes.push((n = { gid, key: `e:${gid}`, method: e.method, group: gid !== e.id, page, members: [] }));
    n.members.push(e);
    nodeOfEv[e.id] = n.key;
  }
  for (const n of evNodes) {
    n.pages = [...new Set(n.members.flatMap((e) => coversOf[e.id] || []))];
    n.examined = [...new Set(n.members.flatMap((e) => examinedOf[e.id] || []))];
    n.scs = [...new Set(n.members.flatMap((e) => (provesOf[e.id] || []).map((r) => r.sc)))];
  }
  return { pages, comps, uses, usesOf, renders, rendersOf, reach, files, evidence, evNodes, nodeOfEv, coversOf, examinedOf, provesOf, findings, criteria, claim };
}

function groupBy(rows, k, v) {
  const out = {};
  for (const r of rows) (out[r[k]] ||= []).push(r[v]);
  return out;
}

/* ---------------- layout ---------------- */

function computeLayout() {
  const pageIdx = Object.fromEntries(M.pages.map((p, i) => [p.name, i]));
  const avg = (xs) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : 99);
  const compScore = (name) => avg(M.pages.filter((p) => M.reach[p.name].has(name)).map((p) => pageIdx[p.name]));
  const comps = [...M.comps].sort((a, b) => compScore(a.name) - compScore(b.name) || a.name.localeCompare(b.name));
  const evs = [...M.evNodes].sort((a, b) =>
    avg(a.pages.map((p) => pageIdx[p])) - avg(b.pages.map((p) => pageIdx[p])) ||
    Number(b.group) - Number(a.group) || a.members[0].seq - b.members[0].seq || a.gid.localeCompare(b.gid));

  const top = 54, avail = 640, H = top + avail + 26;
  const spread = (n, max) => {
    const step = Math.min(max, avail / Math.max(n, 1));
    const start = top + (avail - step * n) / 2 + step / 2;
    return (i) => start + i * step;
  };
  const pos = {};
  const yc = spread(comps.length, 46), yp = spread(M.pages.length, 96), ye = spread(evs.length, 30);
  comps.forEach((c, i) => (pos[`c:${c.name}`] = { x: 248, y: yc(i), w: 124, h: 22 }));
  M.pages.forEach((p, i) => (pos[`p:${p.name}`] = { x: 432, y: yp(i), w: 128, h: 34 }));
  evs.forEach((e, i) => (pos[e.key] = { x: 616, y: ye(i), w: 132, h: 20 }));

  const targetY = (f) => {
    if (!f.target) return 1e6;
    const isPage = (f.labels || []).includes("Page");
    return pos[`${isPage ? "p" : "c"}:${f.target}`]?.y ?? 1e6;
  };
  const files = [...M.files].sort((a, b) => targetY(a) - targetY(b) || a.path.localeCompare(b.path));
  const yf = spread(files.length, 22);
  files.forEach((f, i) => (pos[`f:${f.path}`] = { x: 14, y: yf(i), w: 186, h: 16 }));

  const cols = 5, tw = 40, th = 24, gap = 5;
  const rows = Math.ceil(M.criteria.length / cols);
  const gx = 800, gy = top + (avail - rows * (th + gap)) / 2;
  M.criteria.forEach((c, i) => {
    pos[`s:${c.sc}`] = { x: gx + (i % cols) * (tw + gap), y: gy + Math.floor(i / cols) * (th + gap) + th / 2, w: tw, h: th };
  });
  pos.claim = { x: 1028, y: top + avail / 2, w: 146, h: 92 };
  return { H, pos, comps, evs, files, grid: { gx, gy, gw: cols * (tw + gap) - gap, gh: rows * (th + gap) - gap } };
}

/* ---------------- drawing ---------------- */

function drawGraph() {
  const root = svg("svg", { viewBox: `0 0 ${W} ${L.H}`, role: "group", "aria-label": "Dependency graph from files to the conformance claim" });
  const titles = [["Files", 14], ["Components", 248], ["Pages", 432], ["Evidence", 616], ["WCAG 2.2 criteria", 800], ["Claim", 1040]];
  for (const [t, x] of titles) svg("text", { x, y: 30, class: "col-title" }, root).textContent = t;
  const gEdges = svg("g", { "aria-hidden": "true" }, root);
  const gNodes = svg("g", {}, root);
  const P = L.pos;
  const right = (k) => [P[k].x + P[k].w, P[k].y];
  const left = (k) => [P[k].x, P[k].y];

  const edge = (from, to, a, b, extra = {}) => {
    const [x1, y1] = a, [x2, y2] = b, mx = (x1 + x2) / 2;
    const el = svg("path", { d: `M${x1} ${y1}C${mx} ${y1},${mx} ${y2},${x2} ${y2}`, class: "edge", ...extra }, gEdges);
    edgesEl.push({ from, to, el });
  };
  for (const f of M.files) {
    if (!f.target) continue;
    const t = (f.labels || []).includes("Page") ? `p:${f.target}` : `c:${f.target}`;
    edge(`f:${f.path}`, t, right(`f:${f.path}`), left(t));
  }
  for (const u of M.uses) {
    const a = P[`c:${u.a}`], b = P[`c:${u.b}`], bend = 236 - Math.min(40, Math.abs(a.y - b.y) / 6);
    const el = svg("path", { d: `M${a.x} ${a.y}C${bend} ${a.y},${bend} ${b.y},${b.x} ${b.y}`, class: "edge" }, gEdges);
    edgesEl.push({ from: `c:${u.b}`, to: `c:${u.a}`, el });
  }
  for (const r of M.renders) edge(`c:${r.comp}`, `p:${r.page}`, right(`c:${r.comp}`), left(`p:${r.page}`));
  for (const n of M.evNodes) {
    for (const p of n.pages) edge(`p:${p}`, n.key, right(`p:${p}`), left(n.key));
    for (const c of n.examined) edge(`c:${c}`, n.key, right(`c:${c}`), left(n.key), { "stroke-dasharray": "3 3" });
    for (const sc of n.scs) edge(n.key, `s:${sc}`, right(n.key), left(`s:${sc}`));
  }
  const g = L.grid;
  edge("grid", "claim", [g.gx + g.gw + 4, g.gy + g.gh / 2], left("claim"));

  // nodes
  for (const f of L.files) {
    const k = `f:${f.path}`, p = P[k];
    const n = node(gNodes, k, "file", `File ${f.path}`);
    svg("rect", { class: "box", x: p.x, y: p.y - 8, width: p.w, height: 16, rx: 3, fill: "transparent", stroke: "transparent" }, n);
    const parts = f.path.split("/");
    const t = svg("text", { x: p.x + 4, y: p.y + 4, class: "mono" }, n);
    t.innerHTML = `<tspan fill="#8a8578">${esc(parts.slice(0, -1).join("/"))}${parts.length > 1 ? "/" : ""}</tspan>${esc(parts.at(-1))}`;
  }
  for (const c of L.comps) {
    const k = `c:${c.name}`, p = P[k];
    const n = node(gNodes, k, "comp", `Component ${c.name}`);
    svg("rect", { class: "box", x: p.x, y: p.y - p.h / 2, width: p.w, height: p.h, rx: 5 }, n);
    svg("text", { x: p.x + 8, y: p.y + 4 }, n).textContent = c.name;
  }
  for (const pg of M.pages) {
    const k = `p:${pg.name}`, p = P[k];
    const n = node(gNodes, k, "page", `Page ${pg.title}`);
    svg("rect", { class: "box", x: p.x, y: p.y - p.h / 2, width: p.w, height: p.h, rx: 6 }, n);
    svg("text", { x: p.x + 8, y: p.y - 2, "font-weight": 600 }, n).textContent = trunc(pg.title, 17);
    svg("text", { x: p.x + 8, y: p.y + 11, class: "mono", fill: "#6b6658" }, n).textContent = pg.route;
  }
  for (const e of L.evs) {
    const k = e.key, p = P[k];
    const n = node(gNodes, k, "ev", e.group ? `Automated scans of ${e.page}` : `Evidence ${e.gid}, ${e.method}`);
    svg("rect", { class: "box", x: p.x, y: p.y - p.h / 2, width: p.w, height: p.h, rx: 4 }, n);
    svg("circle", { cx: p.x + 11, cy: p.y, r: 6.5, class: "dot st-none" }, n);
    svg("text", { x: p.x + 11, y: p.y + 3.5, class: "badge", "text-anchor": "middle" }, n).textContent = "";
    svg("text", { x: p.x + 23, y: p.y + 4, class: "mono" }, n).textContent = trunc(e.group ? e.page : e.gid, 14);
    svg("text", { x: p.x + p.w - 6, y: p.y + 4, "text-anchor": "end", fill: "#6b6658", "font-size": 10 }, n).textContent = METHOD[e.method] || e.method;
  }
  for (const c of M.criteria) {
    const k = `s:${c.sc}`, p = P[k];
    const n = node(gNodes, k, "crit", `${c.sc} ${c.name}`);
    n.classList.add("tile");
    svg("rect", { class: "box st-none", x: p.x, y: p.y - p.h / 2, width: p.w, height: p.h, rx: 4 }, n);
    svg("text", { x: p.x + p.w / 2, y: p.y + 4, "text-anchor": "middle", ...(c.sc.length > 5 ? { style: "font-size:9.5px;letter-spacing:-0.03em" } : {}) }, n).textContent = c.sc;
    svg("title", {}, n).textContent = `${c.sc} ${c.name} (Level ${c.level})`;
  }
  const pc = P.claim;
  const cn = node(gNodes, "claim", "claim", "Conformance claim");
  cn.classList.add("claim-node");
  svg("rect", { class: "box", x: pc.x, y: pc.y - pc.h / 2, width: pc.w, height: pc.h, rx: 8 }, cn);
  svg("text", { x: pc.x + pc.w / 2, y: pc.y - 22, "text-anchor": "middle", "font-size": 10.5, fill: "#6b6658" }, cn).textContent = "WCAG 2.2 AA";
  svg("text", { x: pc.x + pc.w / 2, y: pc.y + 4, "text-anchor": "middle", class: "big", id: "claim-node-text" }, cn).textContent = "";
  svg("text", { x: pc.x + pc.w / 2, y: pc.y + 26, "text-anchor": "middle", "font-size": 10.5, fill: "#6b6658", id: "claim-node-sub" }, cn).textContent = "";

  $("graph").replaceChildren(root);
  for (const c of COLS) columns[c].forEach((n, i) => n.setAttribute("tabindex", i === 0 ? "0" : "-1"));
}

function node(parent, key, col, label) {
  const g = svg("g", { class: "node", role: "button", "aria-label": label, "data-key": key }, parent);
  g.addEventListener("click", () => select(key));
  g.addEventListener("keydown", (e) => onNodeKey(e, key, col));
  g.addEventListener("focus", () => { focusIdx[col] = columns[col].indexOf(g); });
  nodesEl.set(key, g);
  columns[col].push(g);
  return g;
}

function onNodeKey(e, key, col) {
  const list = columns[col], i = list.indexOf(nodesEl.get(key));
  const move = (el) => { if (!el) return; list.forEach((n) => n.setAttribute("tabindex", "-1")); el.setAttribute("tabindex", "0"); el.focus(); };
  if (e.key === "Enter" || e.key === " ") { e.preventDefault(); select(key); return; }
  if (e.key === "ArrowDown") { e.preventDefault(); move(list[Math.min(i + 1, list.length - 1)]); }
  else if (e.key === "ArrowUp") { e.preventDefault(); move(list[Math.max(i - 1, 0)]); }
  else if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
    e.preventDefault();
    const c = COLS[COLS.indexOf(col) + (e.key === "ArrowRight" ? 1 : -1)];
    if (!c) return;
    const target = columns[c][Math.min(focusIdx[c], columns[c].length - 1)];
    columns[c].forEach((n) => n.setAttribute("tabindex", "-1"));
    target.setAttribute("tabindex", "0");
    target.focus();
  }
}

const trunc = (s, n) => (s.length > n ? s.slice(0, n - 1) + "…" : s);

/* ---------------- status ---------------- */

function statusAt(seq) {
  if (!statusCache.has(seq)) statusCache.set(seq, computeStatus(run, seq));
  return statusCache.get(seq);
}

function setHead(seq, animate = true) {
  const prevStatus = statusNow;
  head = seq;
  statusNow = statusAt(seq);
  const prevSeq = meta.commits.filter((c) => c.seq < seq).map((c) => c.seq).at(-1);
  const before = prevSeq ? statusAt(prevSeq) : null;

  $("range").value = String(meta.commits.findIndex((c) => c.seq === seq) + 1);
  document.querySelectorAll("#commits button").forEach((b) => b.setAttribute("aria-current", String(Number(b.dataset.seq) === seq)));

  paintStatus(statusNow, prevStatus, animate);
  paintPropagation(seq, animate);
  renderCommitCard(seq, before);
  renderCounts();
  renderAcr();
  if (selected) renderDetail(selected);
}

// The record a node stands for at the current head: for grouped scans, the newest one so far.
function activeEvidence(n) {
  return n.members.filter((e) => e.seq <= head).at(-1) ?? n.members[0];
}

function nodeState(n) {
  return evidenceState(activeEvidence(n).id);
}

function evidenceState(id) {
  const e = M.evidence.find((x) => x.id === id);
  if (e.seq > head) return "future";
  const states = statusNow.criteria.flatMap((c) => c.evidence.filter((x) => x.id === id).map((x) => x.state));
  if (states.includes("fail")) return "fail";
  if (states.includes("stale")) return "stale";
  if (states.length && states.every((s) => s === "na")) return "na";
  if (states.length) return "pass";
  return "superseded"; // a newer record of the same kind replaced it
}

function paintStatus(s, prev, animate) {
  for (const c of s.criteria) {
    const n = nodesEl.get(`s:${c.sc}`), cls = ST[c.status];
    const rect = n.querySelector("rect");
    rect.setAttribute("class", `box st-${cls}`);
    n.setAttribute("aria-label", `${c.sc} ${c.name}: ${c.status}`);
    const was = prev?.criteria.find((x) => x.sc === c.sc)?.status;
    if (animate && was && was !== c.status) {
      setTimeout(() => { n.classList.remove("flip"); void n.getBBox(); n.classList.add("flip"); }, DELAY.crit);
      rect.style.transitionDelay = `${DELAY.crit}ms`;
    } else rect.style.transitionDelay = "0ms";
  }
  for (const ev of M.evNodes) {
    const e = activeEvidence(ev), n = nodesEl.get(ev.key), st = nodeState(ev);
    n.classList.toggle("future", st === "future");
    const dot = n.querySelector(".dot"), badge = n.querySelector(".badge");
    const cls = { future: "none", superseded: "na" }[st] || st;
    dot.setAttribute("class", `dot st-${cls}`);
    dot.style.transitionDelay = animate ? `${DELAY.ev}ms` : "0ms";
    badge.textContent = st === "future" ? "" : st === "superseded" ? "·" : MARK[cls];
    const label = st === "future" ? "not recorded yet at this commit" : st === "superseded" ? "replaced by a newer record" : { pass: "holds", stale: "stale", fail: "fails", na: "not applicable" }[st];
    n.setAttribute("aria-label", ev.group ? `Automated scans of ${ev.page}: newest ${st === "future" ? "not run yet" : `${e.id}, ${label}`}` : `Evidence ${e.id}, ${e.method}, ${label}`);
  }
  const claimCls = CLAIM_CLASS[s.claim];
  const stamp = $("claim-stamp");
  const changed = prev && prev.claim !== s.claim;
  const apply = () => {
    $("claim").className = `claim claim--${claimCls}`;
    stamp.textContent = s.claim;
    $("claim-node-text").textContent = s.claim;
    $("claim-node-text").setAttribute("fill", `var(--${{ holds: "pass", risk: "stale", fails: "fail", none: "none" }[claimCls]})`);
    $("claim-node-sub").textContent = `${s.counts[STATUS.SUPPORTS]} of ${s.criteria.length} supported`;
    nodesEl.get("claim").querySelector("rect").setAttribute("stroke", `var(--${{ holds: "pass", risk: "stale", fails: "fail", none: "none" }[claimCls]})`);
    if (changed) { stamp.classList.add("pulse"); setTimeout(() => stamp.classList.remove("pulse"), 600); }
  };
  if (animate && changed) setTimeout(apply, DELAY.claim); else apply();
}

function paintPropagation(seq, animate) {
  const commit = meta.commits.find((c) => c.seq === seq);
  const touched = new Set((commit?.files || []).map((f) => f.path));
  const hot = new Set();
  const hotEdges = new Set();
  const link = (a, b) => { hot.add(a); hot.add(b); hotEdges.add(`${a}>${b}`); };

  for (const c of statusNow.criteria) {
    for (const e of c.evidence) {
      if (e.state === "stale" && e.reason?.commits.includes(seq)) {
        const files = e.reason.files.filter((f) => touched.has(f));
        if (!files.length) continue;
        const scopeRoots = M.examinedOf[e.id] ? null : e.page;
        for (const f of files) {
          const file = M.files.find((x) => x.path === f);
          if (!file?.target) continue;
          const isPage = (file.labels || []).includes("Page");
          const tKey = `${isPage ? "p" : "c"}:${file.target}`;
          link(`f:${f}`, tKey);
          if (isPage) { link(tKey, M.nodeOfEv[e.id]); }
          else if (scopeRoots) {
            const path = M.reach[e.page]?.get(file.target);
            if (!path) continue;
            const chain = [...path].reverse(); // touched component ... rendered component
            for (let i = 0; i < chain.length - 1; i++) link(`c:${chain[i]}`, `c:${chain[i + 1]}`);
            link(`c:${chain.at(-1)}`, `p:${e.page}`);
            link(`p:${e.page}`, M.nodeOfEv[e.id]);
          } else {
            for (const root of M.examinedOf[e.id]) {
              const path = bfs(root, file.target);
              if (!path) continue;
              const chain = [...path].reverse();
              for (let i = 0; i < chain.length - 1; i++) link(`c:${chain[i]}`, `c:${chain[i + 1]}`);
              link(`c:${root}`, M.nodeOfEv[e.id]);
            }
          }
          link(M.nodeOfEv[e.id], `s:${c.sc}`);
        }
      }
      if (e.state === "fail" && e.seq === seq) {
        for (const f of M.findings.filter((x) => x.ev === e.id && x.sc === c.sc)) {
          const path = M.reach[e.page]?.get(f.comp);
          if (path) {
            const chain = [...path].reverse();
            for (let i = 0; i < chain.length - 1; i++) link(`c:${chain[i]}`, `c:${chain[i + 1]}`);
            link(`c:${chain.at(-1)}`, `p:${e.page}`);
          }
          for (const file of M.files.filter((x) => x.target === f.comp && touched.has(x.path))) link(`f:${file.path}`, `c:${f.comp}`);
          link(`p:${e.page}`, M.nodeOfEv[e.id]);
          link(M.nodeOfEv[e.id], `s:${c.sc}`);
        }
      }
    }
  }
  if (hot.size) { hot.add("claim"); hotEdges.add("grid>claim"); }
  for (const f of touched) hot.add(`f:${f}`);

  for (const [key, el] of nodesEl) {
    const col = key === "claim" ? "claim" : { f: "file", c: "comp", p: "page", e: "ev", s: "crit" }[key[0]];
    const on = hot.has(key);
    el.classList.remove("hot");
    if (on) {
      if (animate) setTimeout(() => el.classList.add("hot"), DELAY[col]);
      else el.classList.add("hot");
    }
  }
  for (const ed of edgesEl) {
    const on = hotEdges.has(`${ed.from}>${ed.to}`);
    const col = ed.to === "claim" ? "claim" : { f: "file", c: "comp", p: "page", e: "ev", s: "crit" }[ed.to[0]];
    ed.el.classList.remove("hot");
    ed.el.style.transitionDelay = animate && on ? `${DELAY[col] - 200}ms` : "0ms";
    if (on) ed.el.classList.add("hot");
  }
}

function bfs(from, to) {
  const queue = [[from, [from]]], seen = new Set();
  while (queue.length) {
    const [c, path] = queue.shift();
    if (c === to) return path;
    if (seen.has(c)) continue;
    seen.add(c);
    for (const k of M.usesOf[c] || []) queue.push([k, [...path, k]]);
  }
  return null;
}

/* ---------------- panel ---------------- */

const pill = (status) => `<span class="pill st-${ST[status] || status}">${esc(status)}</span>`;
const commitLabel = (seq) => { const c = meta.commits.find((x) => x.seq === seq); return c ? `${c.short}${c.tag ? ` (${c.tag})` : ""}` : `#${seq}`; };

function renderCommitCard(seq, before) {
  const c = meta.commits.find((x) => x.seq === seq);
  const s = statusNow;
  const files = (c.files || []).map((f) => `<li><code>${esc(f.path)}</code> <span class="muted">${esc((f.kinds || []).join(", "))}</span></li>`).join("");
  let effect = "";
  if (before) {
    const changed = s.criteria.filter((x) => before.criteria.find((y) => y.sc === x.sc)?.status !== x.status);
    const newlyStale = s.staleEvidence.filter((id) => !before.staleEvidence.includes(id));
    effect = `<h3>Effect of this commit</h3>`;
    if (before.claim !== s.claim) effect += `<p>Claim: <b>${esc(before.claim)}</b> → <b>${esc(s.claim)}</b></p>`;
    if (!changed.length) effect += `<p>No criterion changed status. Nothing to retest.</p>`;
    else effect += `<ul>${changed.slice(0, 12).map((x) => `<li><b>${x.sc}</b> ${esc(x.name)}: ${pill(x.status)}</li>`).join("")}${changed.length > 12 ? `<li>and ${changed.length - 12} more</li>` : ""}</ul>`;
    if (newlyStale.length) effect += `<p class="muted">Evidence that went stale: ${newlyStale.map((id) => `<code>${esc(id)}</code>`).join(", ")}</p>`;
  }
  $("commit-card").innerHTML = `
    <h2>Commit ${esc(commitLabel(seq))}</h2>
    <p>${esc(c.message)}</p>
    ${c.files?.length ? `<h3>Touched</h3><ul>${files}</ul>` : c.touched ? `<p class="muted">Touched ${c.touched} files (initial import).</p>` : ""}
    ${effect}`;
}

function renderCounts() {
  const order = [STATUS.SUPPORTS, STATUS.STALE, STATUS.FAILS, STATUS.PARTIAL, STATUS.NA, STATUS.NONE];
  $("counts").innerHTML = order.filter((k) => k !== STATUS.PARTIAL || statusNow.counts[k])
    .map((k) => `<li><span class="sw sw--${ST[k]}" aria-hidden="true">${MARK[ST[k]]}</span><b>${statusNow.counts[k]}</b> ${esc(k)}</li>`).join("");
}

function select(key) {
  selected = key;
  for (const [k, el] of nodesEl) el.classList.toggle("sel", k === key);
  for (const ed of edgesEl) {
    const on = key && (ed.from === key || ed.to === key);
    ed.el.classList.toggle("sel", Boolean(on));
    ed.el.classList.toggle("dim", Boolean(key && !on));
  }
  if (key) renderDetail(key);
  else $("detail-card").innerHTML = `<h2>Details</h2><p class="muted">Select any file, component, page, piece of evidence or criterion to see why it has its status.</p>`;
}

function reasonText(r) {
  const when = r.commits.map(commitLabel).join(", ");
  return `${when} changed ${r.files.map((f) => `<code>${esc(f)}</code>`).join(", ")} (${esc(r.kinds.join(", "))}) in ${r.via.map(esc).join(", ")}`;
}

function renderDetail(key) {
  const card = $("detail-card");
  let [kind, id] = key === "claim" ? ["claim", ""] : [key[0], key.slice(2)];
  let html = "";
  if (kind === "s") {
    const c = statusNow.criteria.find((x) => x.sc === id);
    html = `<h2>${esc(c.sc)} ${esc(c.name)}</h2><p>Level ${esc(c.level)} · ${pill(c.status)}</p>
      <p class="muted">Changes that can invalidate its evidence: ${esc(c.affectedBy.join(", "))}</p>`;
    const byEv = {};
    for (const e of c.evidence) (byEv[e.id] ||= []).push(e);
    html += `<h3>Evidence at ${esc(commitLabel(head))}</h3>`;
    if (!c.evidence.length) html += `<p>No evidence yet.</p>`;
    for (const [eid, rows] of Object.entries(byEv)) {
      const st = rows.some((r) => r.state === "fail") ? "fail" : rows.some((r) => r.state === "stale") ? "stale" : rows[0].state;
      const pages = rows.map((r) => r.page).join(", ");
      html += `<div class="why ${st === "fail" ? "fail" : ""}"><b><code>${esc(eid)}</code></b> ${esc(rows[0].method)} · ${MARK[st]} ${esc(st)} · ${esc(pages)}`;
      const r = rows.find((x) => x.reason)?.reason;
      if (r) html += `<br><span class="muted">Stale because ${reasonText(r)}</span>`;
      const f = M.findings.filter((x) => x.ev === eid && x.sc === c.sc).at(0);
      if (f && st === "fail") html += `<br><span class="muted">${esc(f.rule)} in ${esc(f.comp)}: ${esc(f.help)}</span>`;
      html += `</div>`;
    }
  } else if (kind === "e") {
    const node = M.evNodes.find((x) => x.gid === id);
    const e = activeEvidence(node), st = evidenceState(e.id);
    id = e.id;
    html = (node.group ? `<p class="muted">Automated axe-core scans of ${esc(node.page)}: ${node.members.length} runs. Showing the newest one at ${esc(commitLabel(head))}.</p>` : "") +
      `<h2>Evidence <code>${esc(e.id)}</code></h2>
      <dl class="kv"><dt>Method</dt><dd>${esc(e.method)}</dd><dt>By</dt><dd>${esc(e.tester)}</dd>
      <dt>Observed at</dt><dd>${esc(commitLabel(e.seq))}</dd><dt>Status</dt><dd>${esc({ future: "not recorded yet at this commit", superseded: "replaced by a newer record", pass: "holds", stale: "stale: needs re-verification", fail: "fails", na: "not applicable" }[st] || st)}</dd>
      <dt>Pages</dt><dd>${esc((M.coversOf[id] || []).join(", "))}</dd>
      ${M.examinedOf[id] ? `<dt>Examined</dt><dd>${esc(M.examinedOf[id].join(", "))}</dd>` : ""}</dl>
      <p>${esc(e.notes)}</p>
      <h3>Proves</h3><p>${(M.provesOf[id] || []).map((r) => `<code>${esc(r.sc)}</code>${r.verdict === "REFUTES" ? " ✕" : r.verdict === "NOT_APPLICABLE" ? " –" : ""}`).join(" ")}</p>`;
    const reasons = statusNow.criteria.flatMap((c) => c.evidence.filter((x) => x.id === id && x.reason).map((x) => ({ sc: c.sc, ...x })));
    if (reasons.length) {
      html += `<h3>Why it is stale</h3>`;
      const seen = new Set();
      for (const r of reasons) {
        const t = reasonText(r.reason);
        if (seen.has(t)) continue;
        seen.add(t);
        html += `<div class="why">${t}</div>`;
      }
    }
  } else if (kind === "c") {
    const files = M.files.filter((f) => f.target === id && !(f.labels || []).includes("Page")).map((f) => f.path);
    const pages = M.pages.filter((p) => M.reach[p.name].has(id)).map((p) => p.title);
    html = `<h2>Component ${esc(id)}</h2><dl class="kv"><dt>Files</dt><dd>${files.map((f) => `<code>${esc(f)}</code>`).join("<br>")}</dd>
      <dt>Uses</dt><dd>${esc((M.usesOf[id] || []).join(", ") || "nothing")}</dd>
      <dt>Shown on</dt><dd>${esc(pages.join(", ") || "no page")}</dd></dl>
      <p class="muted">A change here can invalidate evidence on ${pages.length} page${pages.length === 1 ? "" : "s"}.</p>`;
  } else if (kind === "p") {
    const p = M.pages.find((x) => x.name === id);
    const comps = [...M.reach[id].keys()];
    html = `<h2>${esc(p.title)}</h2><p><code>${esc(p.route)}</code></p><h3>Renders</h3><p>${esc(comps.join(", "))}</p>
      <h3>Evidence covering it</h3><p>${M.evNodes.filter((n) => n.pages.includes(id)).map((n) => n.group ? `axe-core scans (${n.members.length} runs)` : `<code>${esc(n.gid)}</code>`).join(" ")}</p>`;
  } else if (kind === "f") {
    const f = M.files.find((x) => x.path === id);
    const hits = meta.commits.filter((c) => (c.files || []).some((x) => x.path === id));
    html = `<h2><code>${esc(id)}</code></h2><p>${f.target ? `Defines ${esc(f.target)}` : "Not part of any page or component, so changes here invalidate nothing."}</p>
      <h3>Commits that touched it</h3><ul>${hits.map((c) => `<li>${esc(commitLabel(c.seq))} ${esc(c.message)}</li>`).join("") || "<li>Only the initial import.</li>"}</ul>`;
  } else {
    html = `<h2>${esc(M.claim.title)}</h2><p>${pill(statusNow.claim === "Holds" ? STATUS.SUPPORTS : statusNow.claim === "At risk" ? STATUS.STALE : statusNow.claim === "Incomplete" ? STATUS.NONE : STATUS.FAILS).replace(/>[^<]+</, `>${esc(statusNow.claim)}<`)}</p>
      <p>Holds only when every one of the ${statusNow.criteria.length} criteria is Supports or Not Applicable.</p>
      <ul>${Object.entries(statusNow.counts).filter(([, n]) => n).map(([k, n]) => `<li>${n} ${esc(k)}</li>`).join("")}</ul>`;
  }
  card.innerHTML = html;
}

/* ---------------- timeline ---------------- */

function buildTimeline() {
  const range = $("range");
  range.max = String(meta.commits.length);
  range.addEventListener("input", () => { stop(); setHead(meta.commits[Number(range.value) - 1].seq); });
  $("commits").innerHTML = meta.commits.map((c) => `<li><button type="button" data-seq="${c.seq}">
      <span class="sha">${esc(c.short)}</span>${c.tag ? `<span class="tag">${esc(c.tag)}</span>` : ""}
      <span class="msg">${esc(c.message)}</span></button></li>`).join("");
  $("commits").addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (b) { stop(); setHead(Number(b.dataset.seq)); }
  });
  $("play").addEventListener("click", () => (playing ? stop() : play()));
}

function play() {
  const tagged = meta.commits.find((c) => c.tag);
  const seqs = meta.commits.map((c) => c.seq).filter((s) => s >= (tagged?.seq ?? 1));
  let i = 0;
  $("play").setAttribute("aria-pressed", "true");
  $("play").textContent = "Stop";
  const step = () => {
    setHead(seqs[i], i > 0);
    i += 1;
    playing = i < seqs.length ? setTimeout(step, 4200) : (stop(), null);
  };
  step();
}

function stop() {
  if (playing) clearTimeout(playing);
  playing = null;
  $("play").setAttribute("aria-pressed", "false");
  $("play").textContent = "Replay the story";
}

/* ---------------- report table ---------------- */

function renderAcr() {
  const rows = statusNow.criteria.map((c) => {
    const byEv = {};
    for (const e of c.evidence) (byEv[e.id] ||= []).push(e);
    const remarks = Object.entries(byEv).map(([id, rs]) => {
      const st = rs.some((r) => r.state === "fail") ? "fails" : rs.some((r) => r.state === "stale") ? "stale" : rs[0].state === "na" ? "not applicable" : "holds";
      const r = rs.find((x) => x.reason)?.reason;
      return `${esc(id)} (${esc(rs[0].method)}, ${rs.length} page${rs.length === 1 ? "" : "s"}): ${st}${r ? ` since ${esc(r.commits.map(commitLabel).join(", "))}` : ""}`;
    }).join("<br>");
    return `<tr><td><code>${esc(c.sc)}</code></td><td>${esc(c.name)}</td><td>${esc(c.level)}</td><td>${pill(c.status)}</td><td>${remarks || "—"}</td></tr>`;
  }).join("");
  $("acr").innerHTML = `<caption class="visually-hidden">Conformance report at ${esc(commitLabel(head))}</caption>
    <thead><tr><th scope="col">Criterion</th><th scope="col">Name</th><th scope="col">Level</th><th scope="col">Conformance</th><th scope="col">Remarks and evidence</th></tr></thead><tbody>${rows}</tbody>`;
}
