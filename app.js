'use strict';
// NX2 Compat: is this game playable with this emulator, on this hardware ? Read from data/stats.json, which counts the
// reports of every source every 2 hours; the verdict is worked out by verdict.js, the same file as in NX2 Launcher.

// --- Languages: English first, French when the browser asks for it ---
const FR = {
  'Which Switch 2 emulator runs each game, on your hardware': 'Quel émulateur Switch 2 fait tourner chaque jeu, sur ton matériel',
  'Counted every 2 hours from the reports of every source. Only numbers are kept here, never the text of a report. Nothing here links to games, keys or firmware.': 'Compté toutes les 2 heures à partir des rapports de toutes les sources. Seuls des nombres sont gardés ici, jamais le texte d\'un rapport. Rien ici ne mène à des jeux, des clés ou un firmware.',
  'Search a game': 'Rechercher un jeu', 'No game matches your search.': 'Aucun jeu ne correspond à ta recherche.',
  'Your card': 'Ta carte', 'Your system': 'Ton système', 'Any': 'Toutes', 'Any system': 'Tous',
  'Playable': 'Jouable', 'Not sure yet': 'Pas encore sûr', 'Too few reports': 'Trop peu de rapports', 'Does not work': 'Ne marche pas', 'No report': 'Aucun rapport',
  'Playable or perfect': 'Jouable ou parfait', 'report': 'rapport', 'reports': 'rapports',
  'Hardware': 'Matériel', 'every machine': 'tous les matériels', 'Latest build': 'Dernier build', 'Playable per build': 'Jouables par build',
  'No data for this game.': 'Pas de données pour ce jeu.', 'All games': 'Tous les jeux', 'Sources': 'Sources', 'Updated': 'Mis à jour',
  'Source': 'Source', 'Read': 'Lus', 'Used': 'Utilisés', 'Not reachable at the last update': 'Injoignable à la dernière mise à jour',
  'Lichii report site': 'Site de rapports Lichii', 'Eglantine wiki': 'Wiki Eglantine', 'wichforks reports': 'Rapports wichforks', 'Players (NX2 Launcher)': 'Joueurs (NX2 Launcher)',
  'How it is worked out': 'Comment c\'est calculé', 'today': 'aujourd\'hui', 'yesterday': 'hier',
  'This game is not in the reports yet.': 'Ce jeu n\'est pas encore dans les rapports.',
};
let LANG = 'en';
try { LANG = localStorage.getItem('lang') || ((navigator.language || '').startsWith('fr') ? 'fr' : 'en'); } catch (e) { LANG = (navigator.language || '').startsWith('fr') ? 'fr' : 'en'; }
const t = s => (LANG === 'fr' && FR[s]) || s;
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const $ = id => document.getElementById(id);
const pct = x => Math.round(100 * x);
const plural = n => `${n} ${t(n === 1 ? 'report' : 'reports')}`;
const safeUrl = u => /^https:\/\/(github\.com|lichii\.zortos\.me)\//.test(u || '') ? u : '';

// --- Data and hardware ---
let DATA = null;
const HW = { gpu: '', os: '' };
try { HW.gpu = localStorage.getItem('gpu') || ''; HW.os = localStorage.getItem('os') || ''; } catch (e) { /* blocked */ }
if (!HW.os) HW.os = /Android/.test(navigator.userAgent) ? 'Android' : /Win/.test(navigator.platform) ? 'Windows' : /Mac/.test(navigator.platform) ? 'macOS' : /Linux/.test(navigator.platform) ? 'Linux' : '';

const VK = { works: ['Playable', 'works'], mixed: ['Not sure yet', 'mixed'], few: ['Too few reports', 'few'], fails: ['Does not work', 'fails'], unknown: ['No report', 'few'] };
const list = g => Verdict.forGame(DATA, g, HW, {});
const chip = x => `<span class="chip"><i class="dot ${VK[x.verdict][1]}"></i>${esc(x.name)} ${x.n ? pct(x.share) + ' %' : '?'}</span>`;
function hwText(x) {
  if (x.level === 'all') return t('every machine');
  return esc(x.level === 'card+system' ? `${HW.gpu} + ${HW.os}` : x.level === 'card' ? HW.gpu : HW.os);
}
function rowHtml(x) {
  const v = VK[x.verdict], sep = LANG === 'fr' ? ' : ' : ': ';
  return `<div class="emrow"><p><i class="dot ${v[1]}"></i><b>${esc(x.name)}</b> <span class="pill ${v[1]}">${esc(t(v[0]))}</span></p>
    <p class="meta">${x.n ? `${esc(t('Playable or perfect'))}${sep}${pct(x.share)} % (${pct(x.low)}–${pct(x.high)} %) · ${plural(x.n)}` : esc(t('No report'))}</p>
    <p class="meta">${esc(t('Hardware'))}${sep}${hwText(x)}${x.build ? ` · ${esc(t('Latest build'))} ${esc(x.build)}` : ''}</p>
    ${x.builds.length ? `<p class="meta">${esc(t('Playable per build'))}${sep}${x.builds.map(b => `${esc(b.build)} : ${b.good}/${b.n}`).join(' · ')}</p>` : ''}</div>`;
}
function hwHtml() {
  const seg = (id, label, opts) => `<label class="meta">${esc(t(label))}</label><div class="seg" id="${id}">${opts.map(([k, l]) => `<button data-k="${k}" class="${HW[id] === k ? 'on' : ''}">${esc(t(l))}</button>`).join('')}</div>`;
  return `<div class="tools">${seg('gpu', 'Your card', [['', 'Any'], ['NVIDIA', 'NVIDIA'], ['AMD', 'AMD'], ['Intel', 'Intel']])}${seg('os', 'Your system', [['', 'Any system'], ['Windows', 'Windows'], ['Linux', 'Linux'], ['Android', 'Android'], ['macOS', 'macOS']])}</div>`;
}

// --- Pages ---
let Q = '';
const games = () => Object.entries(DATA.games).map(([slug, g]) => ({ slug, ...g, n: g.cells.reduce((s, c) => s + c[5] + c[6] + c[7], 0) }));
function renderList() {
  const q = Q.trim().toLowerCase();
  const shown = games().filter(g => !q || g.name.toLowerCase().includes(q)).sort((a, b) => b.n - a.n);
  return `${hwHtml()}<div class="tools"><input type="text" id="q" placeholder="${esc(t('Search a game'))}" value="${esc(Q)}"></div>
    <div class="grid">${shown.map(g => { const l = list(g); return `<a class="game" href="#/game/${esc(g.slug)}"><b>${esc(g.name)}</b><div class="chips">${l.length ? l.slice(0, 4).map(chip).join('') + (l.length > 4 ? `<span class="chip">+${l.length - 4}</span>` : '') : `<span class="meta">${esc(t('No report'))}</span>`}</div></a>`; }).join('') || `<p class="empty">${esc(t('No game matches your search.'))}</p>`}</div>`;
}
function renderGame(g) {
  if (!g) return `<a class="back" href="#/">← ${esc(t('All games'))}</a><div class="card">${esc(t('This game is not in the reports yet.'))}</div>`;
  const l = list(g);
  return `<a class="back" href="#/">← ${esc(t('All games'))}</a><h1>${esc(g.name)}</h1>${hwHtml()}<div class="card">${l.length ? l.map(rowHtml).join('') : esc(t('No data for this game.'))}</div>`;
}
function renderSources() {
  const m = DATA.method, fr = LANG === 'fr';
  const rows = Object.values(DATA.sources).map(s => `<tr><td>${safeUrl(s.url) ? `<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(t(s.name))}</a>` : esc(t(s.name))}${s.error ? ` <span class="pill fails">${esc(t('Not reachable at the last update'))}</span>` : ''}</td><td>${s.read}</td><td>${s.used}</td></tr>`).join('');
  const how = fr
    ? `Chaque rapport devient la même ligne : jeu, émulateur, build, marque de carte graphique, système et résultat. Un rapport par personne et par build, sur les ${DATA.days} derniers jours. Pour un build, celui-ci compte plein et chaque build voisin compte ${pct(1 - m.buildDecay)} % de moins (deux fois plus pour un build plus récent, dont les corrections manquent au tien). La part de résultats jouables ou parfaits est donnée avec sa fourchette à 95 %. « Jouable » quand même le bas de la fourchette dépasse ${pct(m.worksLow)} %, « Ne marche pas » quand le haut reste sous ${pct(m.failsHigh)} %, dans les deux cas à partir de ${m.minReports} rapports. Le matériel le plus précis qui a assez de rapports est utilisé : carte et système, puis carte, puis système, puis tous les matériels.`
    : `Every report becomes the same line: game, emulator, build, graphics card maker, system and result. One report per person and build, over the last ${DATA.days} days. For a build, that build counts in full and each build next to it counts ${pct(1 - m.buildDecay)} % less (twice as much for a later build, whose fixes yours lacks). The share of playable or perfect results comes with its 95 % range. "Playable" when even the low end of the range is above ${pct(m.worksLow)} %, "Does not work" when the high end stays under ${pct(m.failsHigh)} %, both from ${m.minReports} reports. The narrowest hardware with enough reports is used: card and system, then card, then system, then every machine.`;
  return `<a class="back" href="#/">← ${esc(t('All games'))}</a><h1>${esc(t('Sources'))}</h1><div class="card"><table class="tbl"><tr><th>${esc(t('Source'))}</th><th>${esc(t('Read'))}</th><th>${esc(t('Used'))}</th></tr>${rows}</table></div><h3>${esc(t('How it is worked out'))}</h3><div class="card"><p class="small">${esc(how)}</p></div>`;
}
function ago(ms) {
  const d = Math.floor((Date.now() - ms) / 864e5);
  if (d <= 0) { const h = Math.floor((Date.now() - ms) / 36e5); return h <= 0 ? t('today') : LANG === 'fr' ? `il y a ${h} h` : `${h} h ago`; }
  if (d === 1) return t('yesterday');
  return LANG === 'fr' ? `il y a ${d} jours` : `${d} days ago`;
}
function route() {
  if (!DATA) return;
  const h = location.hash;
  const m = h.match(/^#\/game\/([a-z0-9-]+)$/), f = h.match(/^#\/find\/([0-9A-Fa-f]{16}|-)\/(.*)$/);
  $('view').innerHTML = h === '#/sources' ? renderSources()
    : m ? renderGame(DATA.games[m[1]] ? { slug: m[1], ...DATA.games[m[1]] } : null)
    : f ? renderGame(Verdict.findGame(DATA, f[1] === '-' ? [] : [f[1]], decodeURIComponent(f[2])))
    : renderList();
  const up = Date.parse(DATA.generated || '');
  $('updated').innerHTML = up ? `${esc(t('Updated'))} ${esc(ago(up))} · <a href="#/sources">${esc(t('Sources'))}</a>` : '';
}
function applyLang() {
  document.documentElement.lang = LANG;
  document.querySelectorAll('[data-t]').forEach(el => { el.textContent = t(el.dataset.t); });
  document.querySelectorAll('#lang button').forEach(b => b.classList.toggle('on', b.dataset.l === LANG));
}

document.addEventListener('input', e => {
  if (e.target.id !== 'q') return;
  Q = e.target.value;
  const at = e.target.selectionStart;
  route();
  const q = $('q');
  q.focus();
  q.setSelectionRange(at, at);
});
document.addEventListener('click', e => {
  const b = e.target.closest('#gpu button, #os button');
  if (b) { const k = b.parentElement.id; HW[k] = b.dataset.k; try { localStorage.setItem(k, HW[k]); } catch (x) { /* blocked */ } route(); }
  const l = e.target.closest('#lang button');
  if (l) { LANG = l.dataset.l; try { localStorage.setItem('lang', LANG); } catch (x) { /* blocked */ } applyLang(); route(); }
});
window.addEventListener('hashchange', () => { route(); window.scrollTo(0, 0); });
applyLang();
fetch('data/stats.json', { cache: 'no-cache' }).then(r => r.json()).then(d => { DATA = d; route(); })
  .catch(() => { $('view').innerHTML = '<div class="card">data/stats.json ?</div>'; });
