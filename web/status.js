// Status engine for the browser view. Runs the same Cypher as the CLI against
// Relate WebAssembly. `run(query, params)` must return an array of row objects.

const PROVES = "SUPPORTS|REFUTES|NOT_APPLICABLE";

// Evidence goes stale when a later commit (up to `head`) touched a file of a
// component inside the scope the evidence examined, with a kind of change
// that can affect the criterion it proves. A "not applicable" note only goes
// stale when new media or structure arrives.
// Starts from the commits in range and walks up to the pages they reach, so only evidence on
// those pages is expanded. Starting from every evidence x criterion pair took ~3 s per commit.
export const Q_STALE_PAGE_SCOPE = `
MATCH (:Evidence)-[:OBSERVED_AT]->(m:Commit) WITH min(m.seq) AS first
MATCH (c:Commit)-[t:TOUCHED]->(f:File)-[:DEFINES]->(x)
WHERE c.seq > first AND c.seq <= $head
MATCH (p:Page)-[:RENDERS|USES*0..6]->(x)
WITH DISTINCT c, t, f, x, p
MATCH (e:Evidence)-[:COVERS]->(p), (e)-[:OBSERVED_AT]->(c0:Commit)
WHERE c.seq > c0.seq AND NOT (e)-[:EXAMINED]->()
MATCH (e)-[r:${PROVES}]->(sc:Criterion)
WITH e, sc, p, x, f, c, t,
     CASE type(r) WHEN 'NOT_APPLICABLE' THEN ['media', 'structure'] ELSE sc.affected_by END AS relevant
WHERE any(k IN t.kinds WHERE k IN relevant)
RETURN e.id AS evidence, sc.sc AS sc, p.name AS page,
       collect(DISTINCT c.seq) AS commits, collect(DISTINCT x.name) AS via,
       collect(DISTINCT f.path) AS files, collect(DISTINCT [k IN t.kinds WHERE k IN relevant]) AS kinds`;

export const Q_STALE_EXAMINED_SCOPE = `
MATCH (e:Evidence)-[:OBSERVED_AT]->(c0:Commit), (e)-[r:${PROVES}]->(sc:Criterion),
      (e)-[:COVERS]->(p:Page), (e)-[:EXAMINED]->(:Component)-[:USES*0..6]->(x)
MATCH (f:File)-[:DEFINES]->(x), (c:Commit)-[t:TOUCHED]->(f)
WITH e, c0, sc, p, x, r, f, c, t,
     CASE type(r) WHEN 'NOT_APPLICABLE' THEN ['media', 'structure'] ELSE sc.affected_by END AS relevant
WHERE c.seq > c0.seq AND c.seq <= $head AND any(k IN t.kinds WHERE k IN relevant)
RETURN e.id AS evidence, sc.sc AS sc, p.name AS page,
       collect(DISTINCT c.seq) AS commits, collect(DISTINCT x.name) AS via,
       collect(DISTINCT f.path) AS files, collect(DISTINCT [k IN t.kinds WHERE k IN relevant]) AS kinds`;

export const Q_EVIDENCE = `
MATCH (e:Evidence)-[:OBSERVED_AT]->(c0:Commit) WHERE c0.seq <= $head
MATCH (e)-[r:${PROVES}]->(sc:Criterion), (e)-[:COVERS]->(p:Page)
RETURN e.id AS evidence, e.method AS method, c0.seq AS seq, type(r) AS verdict, sc.sc AS sc, p.name AS page`;

export const Q_CRITERIA = `
MATCH (:ConformanceClaim)-[:REQUIRES]->(sc:Criterion)
RETURN sc.sc AS sc, sc.name AS name, sc.level AS level, sc.affected_by AS affectedBy`;

export const STATUS = {
  SUPPORTS: "Supports",
  PARTIAL: "Partially Supports",
  FAILS: "Does Not Support",
  STALE: "Needs Re-verification",
  NA: "Not Applicable",
  NONE: "Not Evaluated",
};

const RANK = { fail: 3, stale: 2, pass: 1, na: 0 };
const methodClass = (m) => (m === "automated" ? "automated" : "human");

export function computeStatus(run, head) {
  const staleRows = [...run(Q_STALE_PAGE_SCOPE, { head }), ...run(Q_STALE_EXAMINED_SCOPE, { head })];
  const stale = new Map(); // `${evidence}|${sc}|${page}` -> reason
  for (const r of staleRows) {
    const key = `${r.evidence}|${r.sc}|${r.page}`;
    const prev = stale.get(key);
    const kinds = [...new Set(r.kinds.flat())];
    if (!prev) stale.set(key, { commits: r.commits, via: r.via, files: r.files, kinds });
    else {
      prev.commits = [...new Set([...prev.commits, ...r.commits])];
      prev.via = [...new Set([...prev.via, ...r.via])];
      prev.files = [...new Set([...prev.files, ...r.files])];
      prev.kinds = [...new Set([...prev.kinds, ...kinds])];
    }
  }

  // Latest evidence per (criterion, page, automated|human). An automated
  // re-scan does not refresh a manual check, and the other way round.
  const latest = new Map();
  for (const e of run(Q_EVIDENCE, { head })) {
    const key = `${e.sc}|${e.page}|${methodClass(e.method)}`;
    const cur = latest.get(key);
    if (!cur || e.seq > cur.seq) latest.set(key, { seq: e.seq, items: [e] });
    else if (e.seq === cur.seq) cur.items.push(e);
  }

  const criteria = run(Q_CRITERIA, {}).map((c) => ({ ...c, pages: {}, evidence: [] }));
  const bySc = new Map(criteria.map((c) => [c.sc, c]));
  for (const [key, { items }] of latest) {
    const [sc, page] = key.split("|");
    const crit = bySc.get(sc);
    if (!crit) continue;
    for (const e of items) {
      const reason = stale.get(`${e.evidence}|${sc}|${page}`) || null;
      const state = e.verdict === "REFUTES" ? "fail" : e.verdict === "NOT_APPLICABLE" ? (reason ? "stale" : "na")
        : reason ? "stale" : "pass";
      crit.evidence.push({ id: e.evidence, method: e.method, seq: e.seq, page, state, reason });
      const prev = crit.pages[page];
      if (!prev || RANK[state] > RANK[prev]) crit.pages[page] = state;
    }
  }

  const counts = Object.fromEntries(Object.values(STATUS).map((s) => [s, 0]));
  for (const c of criteria) {
    const states = Object.values(c.pages);
    const applicable = states.filter((s) => s !== "na");
    if (!states.length) c.status = STATUS.NONE;
    else if (!applicable.length) c.status = STATUS.NA;
    else if (applicable.includes("fail")) c.status = applicable.every((s) => s === "fail") ? STATUS.FAILS : STATUS.PARTIAL;
    else if (applicable.includes("stale")) c.status = STATUS.STALE;
    else c.status = STATUS.SUPPORTS;
    counts[c.status] += 1;
  }

  let claim = "Holds";
  if (counts[STATUS.FAILS] || counts[STATUS.PARTIAL]) claim = "Does not hold";
  else if (counts[STATUS.STALE]) claim = "At risk";
  else if (counts[STATUS.NONE]) claim = "Incomplete";

  const staleEvidence = new Set(criteria.flatMap((c) => c.evidence.filter((e) => e.state === "stale").map((e) => e.id)));
  return { head, claim, counts, criteria, staleEvidence: [...staleEvidence] };
}
