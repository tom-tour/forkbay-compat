// The votes of NX2 Launcher players: "this game, with this build of this emulator, on this hardware, worked well,
// so-so or not at all". NX2 Compat counts them like the other sources (tools/stats.py).
//   POST /v1/vote    { voter, game, name, fork, build, gpu, os, result }   one vote, replacing the player's last one
//   POST /v1/forget  { voter }                                             every vote of that player is deleted
//   GET  /v1/votes.json                                                    the counts, never a single vote
// voter is a random id the launcher draws once; only its hash is kept. No address, no name, no exact card.

const KEEP_DAYS = 90;
const PER_VOTER = 40;       // votes per player and per day
const PER_ADDRESS = 120;    // writes per address and per day
const RESULTS = { good: 0, mid: 1, bad: 2 };
const GPUS = new Set(['', 'NVIDIA', 'AMD', 'Intel', 'Apple', 'Qualcomm', 'ARM']);
const SYSTEMS = new Set(['', 'Windows', 'Linux', 'macOS', 'Android']);

const json = (body, status = 200, extra = {}) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json; charset=utf-8', ...extra } });
const fail = (status, error) => json({ ok: false, error }, status);

async function sha(text) {
  const d = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return [...new Uint8Array(d)].map(b => b.toString(16).padStart(2, '0')).join('');
}
const today = () => new Date().toISOString().slice(0, 10);
const daysAgo = n => new Date(Date.now() - n * 864e5).toISOString().slice(0, 10);
const fold = s => String(s || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
const clean = (s, max) => String(s ?? '').replace(/[\u0000-\u001f\u007f]/g, '').replace(/\s+/g, ' ').trim().slice(0, max);

// Reads the body as JSON, small only.
async function body(req) {
  const text = await req.text();
  if (text.length > 2000) return null;
  try { const v = JSON.parse(text); return v && typeof v === 'object' ? v : null; } catch { return null; }
}

const voterOf = v => typeof v === 'string' && /^[A-Za-z0-9_-]{16,64}$/.test(v) ? sha('voter|' + v) : null;

// Counts one write of this address today; false past the limit.
async function allowed(env, req, day) {
  let salt = await env.DB.prepare('SELECT v FROM salt WHERE day = ?').bind(day).first('v');
  if (!salt) {
    const r = crypto.getRandomValues(new Uint8Array(24));
    await env.DB.prepare('INSERT OR IGNORE INTO salt (day, v) VALUES (?, ?)').bind(day, btoa(String.fromCharCode(...r))).run();
    salt = await env.DB.prepare('SELECT v FROM salt WHERE day = ?').bind(day).first('v');
  }
  const k = await sha(salt + '|' + (req.headers.get('cf-connecting-ip') || ''));
  const n = await env.DB.prepare('INSERT INTO hits (k, n, day) VALUES (?, 1, ?) ON CONFLICT(k) DO UPDATE SET n = n + 1 RETURNING n')
    .bind(k, day).first('n');
  return n <= PER_ADDRESS;
}

// What a vote says, checked; an error text when it cannot be counted.
export function parseVote(v) {
  if (!v) return 'body';
  const result = RESULTS[v.result];
  if (result === undefined) return 'result';
  const id = String(v.game || '').toUpperCase();
  if (id && !/^0[14]00[0-9A-F]{12}$/.test(id)) return 'game';
  const name = clean(v.name, 80);
  const game = id || fold(name);
  if (game.length < 3) return 'game';
  const fork = String(v.fork || '');
  if (!/^[a-z0-9][a-z0-9-]{1,39}$/.test(fork)) return 'fork';
  const build = clean(v.build, 40);
  const gpu = String(v.gpu || ''), os = String(v.os || '');
  if (!GPUS.has(gpu)) return 'gpu';
  if (!SYSTEMS.has(os)) return 'os';
  return { game, name, fork, build, gpu, os, result };
}

async function vote(req, env) {
  const v = await body(req);
  const voter = await voterOf(v && v.voter);
  if (!voter) return fail(400, 'voter');
  const p = parseVote(v);
  if (typeof p === 'string') return fail(400, p);
  const day = today();
  if (!(await allowed(env, req, day))) return fail(429, 'too many');
  const mine = await env.DB.prepare('SELECT COUNT(*) AS n FROM votes WHERE voter = ? AND day = ?').bind(voter, day).first('n');
  if (mine >= PER_VOTER) return fail(429, 'too many');
  await env.DB.prepare(`INSERT INTO votes (voter, game, name, fork, build, gpu, os, result, day) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(voter, game, fork, build) DO UPDATE SET name = excluded.name, gpu = excluded.gpu, os = excluded.os,
    result = excluded.result, day = excluded.day`)
    .bind(voter, p.game, p.name, p.fork, p.build, p.gpu, p.os, p.result, day).run();
  return json({ ok: true });
}

async function forget(req, env) {
  const v = await body(req);
  const voter = await voterOf(v && v.voter);
  if (!voter) return fail(400, 'voter');
  if (!(await allowed(env, req, today()))) return fail(429, 'too many');
  const r = await env.DB.prepare('DELETE FROM votes WHERE voter = ?').bind(voter).run();
  return json({ ok: true, deleted: r.meta.changes || 0 });
}

// The counts: per game, emulator, build, card maker, system and day.
async function counts(env) {
  const { results } = await env.DB.prepare(`SELECT game, MAX(name) AS name, fork, build, gpu, os, day,
      SUM(result = 0) AS good, SUM(result = 1) AS mid, SUM(result = 2) AS bad
    FROM votes WHERE day >= ? GROUP BY game, fork, build, gpu, os, day ORDER BY game, fork, build, gpu, os, day`)
    .bind(daysAgo(KEEP_DAYS)).all();
  return {
    v: 1, generated: new Date().toISOString().slice(0, 16) + 'Z',
    cols: ['game', 'name', 'fork', 'build', 'gpu', 'os', 'day', 'good', 'mid', 'bad'],
    rows: results.map(r => [r.game, r.name, r.fork, r.build, r.gpu, r.os, r.day, r.good, r.mid, r.bad]),
  };
}

export default {
  async fetch(req, env, ctx) {
    const url = new URL(req.url);
    try {
      if (req.method === 'POST' && url.pathname === '/v1/vote') return await vote(req, env);
      if (req.method === 'POST' && url.pathname === '/v1/forget') return await forget(req, env);
      if (req.method === 'GET' && url.pathname === '/v1/votes.json') {
        const cache = caches.default, key = new Request(url.origin + url.pathname);
        const hit = await cache.match(key);
        if (hit) return hit;
        const res = json(await counts(env), 200, { 'cache-control': 'public, max-age=600', 'access-control-allow-origin': '*' });
        ctx.waitUntil(cache.put(key, res.clone()));
        return res;
      }
      if (url.pathname === '/') return new Response('NX2 Launcher votes, counted by NX2 Compat: https://tom-tour.github.io/forkbay-compat/\n');
      return fail(404, 'not found');
    } catch (e) {
      console.error(e);
      return fail(500, 'error');
    }
  },
  // Old votes, the counts of past days and their salts go.
  async scheduled(event, env) {
    await env.DB.batch([
      env.DB.prepare('DELETE FROM votes WHERE day < ?').bind(daysAgo(KEEP_DAYS)),
      env.DB.prepare('DELETE FROM hits WHERE day < ?').bind(today()),
      env.DB.prepare('DELETE FROM salt WHERE day < ?').bind(today()),
    ]);
  },
};
