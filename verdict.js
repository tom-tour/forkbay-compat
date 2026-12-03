// Is this game playable with this build of this emulator, on this hardware ?
// Worked out from the counts of data/stats.json. The same file is in NX2 Compat (verdict.js) and in NX2 Launcher
// (ui/js/verdict.js): change both together.
const Verdict = (() => {
  // A build as something to order: its number ("build 457", "457"), its day ("daily-20261109", Eglantine), or its version
  // ("v5.8.4"). null when there is none of them.
  function buildKey(text) {
    const s = String(text || '').trim();
    if (/^\d+(\.\d+){0,2}$/.test(s)) return s.split('.').map(Number);   // as stats.json writes it
    let m = s.match(/(?:daily|nightly)[\s_-]*(20\d{6})\b/i);
    if (m) return [+m[1]];
    m = s.match(/build[\s_-]*(\d{1,5})/i) || s.match(/^\s*(\d{2,5})\s*$/);
    if (m) return [+m[1]];
    m = s.match(/\bv?(\d{1,4})\.(\d{1,4})(?:\.(\d{1,4}))?\b/i);
    return m ? [+m[1], +m[2], +(m[3] || 0)] : null;
  }
  function cmp(a, b) {
    for (let i = 0; i < Math.max(a.length, b.length); i++) {
      const d = (a[i] ?? -1) - (b[i] ?? -1);
      if (d) return d;
    }
    return 0;
  }
  const fold = s => String(s ?? '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, '');

  function wilson(k, n, z = 1.96) {
    if (!n) return [0, 0];
    const p = k / n, d = 1 + z * z / n;
    const c = (p + z * z / (2 * n)) / d;
    const h = z * Math.sqrt(Math.max(0, p * (1 - p) / n + z * z / (4 * n * n))) / d;
    return [Math.max(0, c - h), Math.min(1, c + h)];
  }

  // The game of stats.json: by its program id, else by its name.
  function findGame(doc, ids, name) {
    const games = Object.entries((doc && doc.games) || {});
    const want = (ids || []).map(x => String(x).toUpperCase());
    let hit = games.find(([, g]) => (g.ids || []).some(id => want.includes(id)));
    const ours = fold(name);
    if (!hit && ours.length >= 3) hit = games.find(([, g]) => { const t = fold(g.name); return t && (t === ours || ours.includes(t) || t.includes(ours)); });
    return hit ? { slug: hit[0], ...hit[1] } : null;
  }

  // How much a count weighs for the build looked at: 1 for that build, buildDecay less for each known build between them.
  // A report without a build weighs by its age.
  function weigher(doc, fork, target) {
    const m = doc.method, now = Date.parse(doc.generated || '') || Date.now();
    const known = (((doc.emulators || {})[fork] || {}).builds || []).map(buildKey).filter(Boolean);
    const rank = k => known.filter(b => cmp(b, k) > 0).length;
    const t = target ? rank(target) : 0;
    return c => {
      const k = buildKey(c[1]);
      // A later build than the one looked at counts half as much again: what it fixed is not in the older one.
      if (k) return known.length ? Math.pow(m.buildDecay, rank(k) < t ? 2 * (t - rank(k)) : rank(k) - t) : 1;
      const age = Math.max(0, (now - Date.parse(c[4] + 'T12:00:00Z')) / 864e5);
      return Math.pow(m.buildDecay, age / m.ageStep);
    };
  }

  function sum(cells, w, m) {
    let sw = 0, sw2 = 0, kw = 0, n = 0, good = 0, mid = 0, bad = 0;
    for (const c of cells) {
      const x = w(c), t = c[5] + c[6] + c[7];
      sw += x * t; sw2 += x * x * t; kw += x * c[5];
      n += t; good += c[5]; mid += c[6]; bad += c[7];
    }
    const share = sw ? kw / sw : 0, nEff = sw2 ? sw * sw / sw2 : 0;
    const [low, high] = wilson(share * nEff, nEff);
    const verdict = !n ? 'unknown' : nEff < m.minReports ? 'few' : low >= m.worksLow ? 'works' : high <= m.failsHigh ? 'fails' : 'mixed';
    return { verdict, share, low, high, n, nEff, good, mid, bad };
  }

  // One emulator for one game. hw: { gpu: 'NVIDIA', os: 'Windows', build: the player's build or '' }.
  // The narrowest hardware with enough reports is used: card and system, card, system, then every machine.
  function judge(doc, game, fork, hw) {
    const m = doc.method, cells = (game.cells || []).filter(c => c[0] === fork);
    const latest = ((doc.emulators || {})[fork] || {}).builds || [];
    const mine = buildKey(hw.build);
    const w = weigher(doc, fork, mine);
    const levels = [
      ['card+system', c => hw.gpu && hw.os && c[2] === hw.gpu && c[3] === hw.os],
      ['card', c => hw.gpu && c[2] === hw.gpu],
      ['system', c => hw.os && c[3] === hw.os],
      ['all', () => true],
    ];
    let pick = null;
    for (const [level, keep] of levels) {
      const sel = cells.filter(keep);
      if (!sel.length) continue;
      const r = { ...sum(sel, w, m), level, cells: sel };
      if (r.nEff >= m.minReports || level === 'all') { pick = r; break; }
    }
    pick = pick || { ...sum([], w, m), level: 'all', cells: [] };
    // The last builds reported, on that hardware.
    const per = {};
    for (const c of pick.cells) if (c[1]) { const b = per[c[1]] || (per[c[1]] = { build: c[1], good: 0, n: 0 }); b.good += c[5]; b.n += c[5] + c[6] + c[7]; }
    const builds = Object.values(per).sort((a, b) => cmp(buildKey(b.build), buildKey(a.build))).slice(0, 4);
    delete pick.cells;
    return { ...pick, fork, name: ((doc.emulators || {})[fork] || {}).name || fork, build: mine ? hw.build : latest[0] || '', mine: !!mine, builds };
  }

  const ORDER = { works: 0, mixed: 1, few: 2, fails: 3, unknown: 4 };
  // Every emulator counted for a game that runs on this system, the most trusted first.
  // builds: { emulator id: the player's build } for the ones the player has.
  function forGame(doc, game, hw, builds) {
    const platform = { Windows: 'Windows', Linux: 'Linux', Android: 'Android', macOS: 'macOS' }[hw.os];
    const forks = [...new Set((game.cells || []).map(c => c[0]))].filter(f => {
      const p = ((doc.emulators || {})[f] || {}).platforms;
      return !platform || !p || p.some(x => x === platform || (platform === 'Linux' && x === 'Steam Deck'));
    });
    return forks.map(f => judge(doc, game, f, { ...hw, build: (builds || {})[f] || '' }))
      .sort((a, b) => ORDER[a.verdict] - ORDER[b.verdict] || b.low - a.low || b.n - a.n);
  }

  return { buildKey, wilson, findGame, judge, forGame };
})();
if (typeof module !== 'undefined') module.exports = Verdict;
