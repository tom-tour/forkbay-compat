// Tests of verdict.js. Run: node tools/test_verdict.js
const test = require('node:test');
const assert = require('node:assert');
const V = require('../verdict.js');

const method = { buildDecay: 0.7, ageStep: 7, minReports: 5, worksLow: 0.6, failsHigh: 0.35 };
// cells: [emulator, build, card, system, day, good, mid, bad]
const doc = cells => ({
  generated: '2026-12-03T10:00Z', method,
  emulators: { lichii: { name: 'Lichii', platforms: ['Windows', 'Linux'], builds: ['457', '410', '386', '300'] },
               droid: { name: 'Droid', platforms: ['Android'], builds: [] } },
  games: { mkw: { name: 'Mario Kart World', ids: ['0400C3F00006E000'], cells } },
});
const game = d => d.games.mkw;
const hw = { gpu: 'NVIDIA', os: 'Windows', build: '' };

test('builds are read as stats.json writes them and as emulators name them', () => {
  assert.deepStrictEqual(V.buildKey('457'), [457]);
  assert.deepStrictEqual(V.buildKey('2'), [2]);
  assert.deepStrictEqual(V.buildKey('Lichii build 457'), [457]);
  assert.deepStrictEqual(V.buildKey('v5.8.4'), [5, 8, 4]);
  assert.deepStrictEqual(V.buildKey('daily-20261109'), [20261109]);
  assert.ok(V.buildKey('daily-20261120')[0] > V.buildKey('Eglantine daily 20261109')[0]);
  assert.strictEqual(V.buildKey('nightly'), null);
});

test('enough good reports on the latest builds: playable', () => {
  const d = doc([['lichii', '457', 'NVIDIA', 'Windows', '', 6, 0, 0], ['lichii', '410', 'NVIDIA', 'Windows', '', 4, 0, 0]]);
  const r = V.judge(d, game(d), 'lichii', hw);
  assert.strictEqual(r.verdict, 'works');
  assert.strictEqual(r.level, 'card+system');
  assert.strictEqual(r.build, '457');
});

test('a build that fixed the game is not held back by older ones', () => {
  const d = doc([['lichii', '300', 'NVIDIA', 'Windows', '', 0, 0, 12], ['lichii', '457', 'NVIDIA', 'Windows', '', 5, 0, 0], ['lichii', '410', 'NVIDIA', 'Windows', '', 3, 0, 0]]);
  assert.notStrictEqual(V.judge(d, game(d), 'lichii', hw).verdict, 'fails');
  // On the old build itself, it does not work.
  assert.strictEqual(V.judge(d, game(d), 'lichii', { ...hw, build: 'build 300' }).verdict, 'fails');
});

test('the narrowest hardware with enough reports is used', () => {
  const d = doc([['lichii', '457', 'AMD', 'Linux', '', 0, 0, 8], ['lichii', '457', 'NVIDIA', 'Windows', '', 2, 0, 0]]);
  const nv = V.judge(d, game(d), 'lichii', hw);
  assert.strictEqual(nv.level, 'all');
  const amd = V.judge(d, game(d), 'lichii', { gpu: 'AMD', os: 'Linux', build: '' });
  assert.strictEqual(amd.level, 'card+system');
  assert.strictEqual(amd.verdict, 'fails');
});

test('few reports or none: no verdict', () => {
  const d = doc([['lichii', '457', 'NVIDIA', 'Windows', '', 2, 0, 0]]);
  assert.strictEqual(V.judge(d, game(d), 'lichii', hw).verdict, 'few');
  assert.strictEqual(V.judge(d, game(d), 'orchid', hw).verdict, 'unknown');
});

test('a report without a build counts less as it gets older', () => {
  const fresh = doc([['lichii', '', 'NVIDIA', 'Windows', '2026-12-02', 6, 0, 0]]);
  const old = doc([['lichii', '', 'NVIDIA', 'Windows', '2026-10-10', 6, 0, 0]]);
  assert.strictEqual(V.judge(fresh, game(fresh), 'lichii', hw).verdict, 'works');
  assert.ok(V.judge(old, game(old), 'lichii', hw).nEff === 6);   // the same weight for all of them: as many reports
});

test('only the emulators that run on the system are listed, the trusted ones first', () => {
  const d = doc([['lichii', '457', 'NVIDIA', 'Windows', '', 8, 0, 0], ['droid', '', 'NVIDIA', 'Android', '2026-12-01', 5, 0, 0]]);
  assert.deepStrictEqual(V.forGame(d, game(d), hw, {}).map(x => x.fork), ['lichii']);
});

test('a game is found by its program id or its name', () => {
  const d = doc([]);
  assert.strictEqual(V.findGame(d, ['0400c3f00006e000'], 'x').slug, 'mkw');
  assert.strictEqual(V.findGame(d, [], 'Mario Kart World (v1.2)').slug, 'mkw');
  assert.strictEqual(V.findGame(d, [], 'Star Fox'), null);
});
