import {$, element, icon, icons, labels, number} from './views.js';
import {comparisonRows, comparisonWarnings, MAX_COMPARED} from './comparison-model.js';

let selected = [], sessions = [], online = false, receivedAt = null, initialized = false;
let view = 'results', pickerKey = '', tableKey = '', onChoose;
const pct = value => Number.isFinite(value) ? `${number(value)} %` : '-';
const fraction = value => pct(Number.isFinite(value) ? value * 100 : null);
const source = s => s.config.feed_mode === 'synthetic' ? 'Synthétique' : s.config.feed_mode === 'binance' ? 'Binance public' : '-';
const money = (s, value) => `${number(value)} ${s.config.account_currency}`;
const clockFormat = new Intl.DateTimeFormat('fr-FR', {timeZone:'UTC', dateStyle:'short', timeStyle:'medium'});
const stamp = ms => Number.isSafeInteger(ms) && ms >= 0 && ms <= 8640000000000000 ? `${clockFormat.format(ms)} UTC` : '-';
const valuation = s => ({fresh:'', stale:' · datée', unavailable:' · indisponible'}[s.account.valuation_status] ?? ' · indisponible');

const results = [
  ['État', s => labels[s.lifecycle] || s.lifecycle],
  ['Création', s => stamp(s.config.created_at_ms)],
  ['Dernière cotation', s => stamp(s.feed.received_at_ms)],
  ['Capital initial', s => money(s, s.config.initial_capital)],
  ['Valeur du compte', s => money(s, s.account.equity) + valuation(s)],
  ['PnL réalisé', s => money(s, s.account.realized_pnl)],
  ['PnL latent', s => money(s, s.account.unrealized_pnl) + valuation(s)],
  ['Rendement depuis création', s => pct(s.return_pct)],
  ['Drawdown', s => fraction(s.account.drawdown_pct) + valuation(s)],
  ['Positions ouvertes', s => String(s.positions.length)],
];
const parameters = [
  ['Mode', s => s.config.account_mode === 'manual' ? 'Manuel' : 'Bot'],
  ['Version', s => s.active_policy_version || s.versions?.at(-1)?.id || '-'],
  ['Capital initial', s => money(s, s.config.initial_capital)],
  ['Risque / trade', s => fraction(s.config.risk_pct)],
  ['Plafond / position', s => fraction(s.config.max_position_pct)],
  ['Plafond portefeuille', s => fraction(s.config.max_portfolio_pct)],
  ['Stop-loss par défaut', s => fraction(s.config.stop_loss_pct)],
  ['Take-profit par défaut', s => fraction(s.config.take_profit_pct)],
  ['Frais / côté', s => `${number(s.config.fee_bps, 1)} bps`],
  ['Slippage simulé', s => `${number(s.config.slippage_bps, 1)} bps`],
  ['Délai simulé', s => `${number(s.config.delai_ms, 0)} ms`],
  ['Validité d’un ordre', s => `${number(s.config.ttl_ms, 0)} ms`],
  ['Graine synthétique', s => s.config.feed_mode === 'synthetic' ? number(s.config.seed, 0) : '-'],
];

function renderPicker() {
  const key = JSON.stringify(sessions.map(s => [s.id, s.name]));
  if (key !== pickerKey) {
    const focused = document.activeElement?.dataset.compareId;
    const root = $('compare-picker'); root.replaceChildren();
    for (const s of sessions) {
      const label = element('label'), input = element('input');
      input.type = 'checkbox'; input.dataset.compareId = s.id;
      input.addEventListener('change', () => {
        selected = input.checked ? [...selected, s.id].slice(0, MAX_COMPARED) : selected.filter(id => id !== s.id);
        renderComparison();
      });
      label.append(input, element('span', s.name)); root.append(label);
    }
    pickerKey = key;
    [...root.querySelectorAll('input')].find(i => i.dataset.compareId === focused)?.focus();
  }
  for (const input of $('compare-picker').querySelectorAll('input')) {
    input.checked = selected.includes(input.dataset.compareId);
    input.disabled = !input.checked && selected.length >= MAX_COMPARED;
  }
  $('compare-count').textContent = `${selected.length} / ${MAX_COMPARED}`;
}

function renderTable(rows) {
  const fields = view === 'results' ? results : parameters;
  const cells = fields.map(([label, value]) => [label, ...rows.map(value)]);
  const key = JSON.stringify([view, rows.map(s => [s.id, s.name, source(s), s.config.instrument]), cells]);
  if (key === tableKey) return;
  const focused = document.activeElement?.dataset.openSession;
  const root = $('compare-table'), scroll = {top:root.scrollTop, left:root.scrollLeft};
  root.replaceChildren(); tableKey = key;
  if (!rows.length) { root.append(element('p', sessions.length ? 'Aucune session sélectionnée' : 'Aucune session', 'compare-empty')); return; }
  const table = element('table'), caption = element('caption', view === 'results' ? 'Résultats descriptifs' : 'Paramètres des sessions');
  const head = element('thead'), header = element('tr'), corner = element('th', 'Session');
  corner.scope = 'col'; header.append(corner);
  for (const s of rows) {
    const cell = element('th'), button = element('button', s.name, 'compare-open');
    cell.scope = 'col'; button.dataset.openSession = s.id;
    button.title = `Ouvrir ${s.name}`; button.setAttribute('aria-label', button.title);
    button.append(icon('arrow-up-right'));
    button.addEventListener('click', () => { $('compare-dialog').close(); onChoose(s.id); });
    cell.append(button, element('small', `${s.config.instrument} · ${source(s)}`)); header.append(cell);
  }
  head.append(header); const body = element('tbody');
  for (const [label, ...values] of cells) {
    const row = element('tr'), heading = element('th', label); heading.scope = 'row'; row.append(heading);
    values.forEach(value => row.append(element('td', value))); body.append(row);
  }
  table.append(caption, head, body); root.append(table); root.scrollTo(scroll); icons();
  [...root.querySelectorAll('button')].find(b => b.dataset.openSession === focused)?.focus({preventScroll:true});
}

function renderComparison() {
  if (!$('compare-dialog').open) return;
  selected = selected.filter(id => sessions.some(s => s.id === id));
  renderPicker();
  const rows = comparisonRows(sessions, selected, Date.now(), online);
  const warnings = comparisonWarnings(rows);
  $('compare-warning').textContent = warnings.join(' · ');
  $('compare-warning').hidden = !warnings.length;
  $('compare-status').textContent = `${online ? 'Relevé' : 'Hors ligne · dernier relevé'} : ${stamp(receivedAt)}`;
  $('compare-status').classList.toggle('negative', !online);
  renderTable(rows);
}

export function updateComparison(next, connected, listReceivedAt) {
  sessions = next; online = connected; receivedAt = listReceivedAt;
  renderComparison();
}

export function initComparison(choose) {
  onChoose = choose;
  $('close-compare').addEventListener('click', () => $('compare-dialog').close());
  for (const button of document.querySelectorAll('[data-compare-view]')) {
    button.addEventListener('click', () => {
      view = button.dataset.compareView;
      $('compare-table').scrollTop = 0;
      document.querySelectorAll('[data-compare-view]').forEach(b => {
        b.classList.toggle('selected', b === button); b.setAttribute('aria-pressed', String(b === button));
      });
      renderComparison();
    });
  }
}

export function openComparison(currentId) {
  if (!initialized) {
    selected = [...new Set([currentId, ...sessions.map(s => s.id)].filter(Boolean))].slice(0, 2);
    initialized = true;
  }
  $('compare-dialog').showModal(); renderComparison();
}
