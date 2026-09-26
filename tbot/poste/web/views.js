export const $ = id => document.getElementById(id);
export const number = (value, digits = 2) => value == null || !Number.isFinite(value) ? '-' :
  new Intl.NumberFormat('fr-FR', {minimumFractionDigits: digits, maximumFractionDigits: digits}).format(value);
export const time = ms => ms == null ? '-' : new Date(ms).toLocaleString('fr-FR', {
  timeZone: 'UTC', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit'});
export const labels = {ready: 'Prête', preparing: 'Préparation', running: 'En cours',
  paused: 'Suspendue', draining: 'Clôture en cours', ended: 'Terminée', error: 'Incident',
  pending: 'En attente', filled: 'Exécuté', expired: 'Expiré', refused: 'Refusé',
  cancelled: 'Annulé', open: 'Ouverte', exit_requested: 'Sortie demandée',
  unresolved: 'Non résolue', manual: 'Manuel', strategy: 'Stratégie', candidate: 'Candidate',
  entry: 'Achat', exit: 'Vente', fresh: 'Flux actif', stale: 'Cotation datée', disconnected: 'Déconnecté', stopped:'Flux arrêté'};

export function icons() { window.lucide?.createIcons(); }
export function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (className) node.className = className;
  return node;
}
export function icon(name) { const node = element('i'); node.dataset.lucide = name; return node; }

function amount(id, value, pnl = false) {
  const node = $(id);
  node.textContent = `${pnl && value > 0 ? '+' : ''}${number(value)}`;
  node.classList.toggle('positive', pnl && value > 0);
  node.classList.toggle('negative', pnl && value < 0);
}

export function renderSnapshot(s) {
  const c = s.config, f = s.feed, a = s.account;
  $('session-title').textContent = s.name;
  $('session-mode').textContent = c.account_mode === 'manual' ? 'Compte manuel' : 'Compte bot';
  $('lifecycle').textContent = labels[s.lifecycle] || s.lifecycle;
  $('lifecycle').className = `badge ${s.lifecycle === 'running' ? 'green' : 'neutral'}`;
  for (const [id, key] of [['cash','cash'], ['equity','equity'], ['realized','realized_pnl'], ['unrealized','unrealized_pnl']]) {
    amount(id, a[key], ['realized','unrealized'].includes(id));
  }
  amount('initial', c.initial_capital);
  $('valuation').hidden = !a.valuation_status || a.valuation_status === 'fresh';
  $('valuation').textContent = a.valuation_status === 'stale' ? 'Datée' : 'Indisponible';
  $('instrument').textContent = c.instrument.replace(/USDT$/, ' / USDT');
  $('market-label').textContent = c.feed_mode === 'synthetic' ? 'Marché synthétique' : 'Binance spot';
  amount('bid', f.bid); amount('ask', f.ask);
  $('fee').textContent = `${number(c.fee_bps, 1)} bps`;
  $('slippage').textContent = `${number(c.slippage_bps, 1)} bps`;
  $('position-limit').textContent = `${number(c.max_position_pct * 100, 0)} %`;
  $('risk-limit').textContent = `${number(c.risk_pct * 100)} %`;
  $('drawdown').textContent = a.drawdown_pct == null ? '-' : `${number(a.drawdown_pct * 100)} %`;
  $('detail-mode').textContent = c.account_mode === 'manual' ? 'Manuel' : 'Automatique';
  $('detail-source').textContent = c.feed_mode === 'synthetic' ? 'Synthétique' : 'Binance public';
  $('source-label').textContent = c.feed_mode === 'synthetic' ? 'DONNÉES SYNTHÉTIQUES' : 'COURS PUBLICS / PAPER';
  $('detail-version').textContent = s.active_policy_version || s.versions?.at(-1)?.id || '-';
  $('feed-badge').textContent = labels[f.status] || f.status;
  $('feed-badge').dataset.status = f.status;
  $('feed-badge').className = `badge ${f.status === 'fresh' ? 'green' : f.status === 'stale' ? 'amber' : 'neutral'}`;
  $('quote-age').textContent = f.received_at_ms == null ? 'Aucune cotation' : `Cotation ${time(f.received_at_ms)} UTC`;
  $('position-count').textContent = s.positions.length;
  $('incident').hidden = !s.incidents.length;
  if (s.incidents.length) $('incident').querySelector('span').textContent = s.incidents.at(-1).message || s.incidents.at(-1).type || 'Incident de session';
}

let sessionRenderKey = '';
export function renderSessions(sessions, selected, choose) {
  const key = JSON.stringify([selected, sessions.map(s =>
    [s.id, s.name, s.config.account_mode, s.config.instrument, s.lifecycle])]);
  if (key === sessionRenderKey) return;
  sessionRenderKey = key;
  const root = $('session-list'); root.replaceChildren();
  if (!sessions.length) root.append(element('p', 'Aucune session', 'muted'));
  for (const s of sessions) {
    const button = element('button', null, `session-item${s.id === selected ? ' active' : ''}`);
    button.setAttribute('aria-current', s.id === selected ? 'true' : 'false');
    button.title = s.name;
    button.append(icon(s.config.account_mode === 'manual' ? 'mouse-pointer-2' : 'bot'));
    const detail = element('span');
    detail.append(element('b', s.name), element('small', `${s.config.instrument} · ${labels[s.lifecycle] || s.lifecycle}`));
    button.append(detail); button.addEventListener('click', () => choose(s.id)); root.append(button);
  }
  icons();
}

export function empty(text) {
  const box = element('div', null, 'empty-state');
  box.append(icon('inbox'), element('p', text)); return box;
}

function table(headers, rows) {
  const node = element('table'), head = element('thead'), tr = element('tr'), body = element('tbody');
  for (const h of headers) tr.append(element('th', h)); head.append(tr); node.append(head, body);
  rows.forEach(row => {
    const line = element('tr');
    row.forEach(value => {
      const cell = element('td');
      if (value instanceof Node) cell.append(value); else cell.textContent = value == null ? '-' : value;
      line.append(cell);
    }); body.append(line);
  }); return node;
}

export function renderRecords(tab, s, events, onClose, busy) {
  const focusedPosition = document.activeElement?.dataset.position;
  const root = $('records-content'); root.replaceChildren();
  root.setAttribute('aria-labelledby', `tab-${tab}`);
  if (!s) { root.append(empty('Aucune session')); icons(); return; }
  if (tab === 'positions') {
    if (!s.positions.length) root.append(empty('Aucune position ouverte'));
    else root.append(table(['Instrument', 'Quantité', 'Entrée', 'Stop / objectif', 'PnL latent', 'État', ''], s.positions.map(p => {
      const close = element('button', 'Clôturer', 'table-close');
      close.dataset.position = p.decision_id;
      close.disabled = busy || p.status === 'exit_requested' || s.lifecycle === 'ended';
      close.addEventListener('click', () => onClose(p.decision_id));
      return [p.pair, number(p.qty, 6), number(p.entry_px), `${number(p.stop_px)} / ${number(p.take_profit_px)}`,
        element('span', number(p.unrealized_pnl), p.unrealized_pnl > 0 ? 'positive' : p.unrealized_pnl < 0 ? 'negative' : ''),
        `${labels[p.status] || p.status}${p.valuation_status === 'stale' ? ' · valeur datée' : p.valuation_status === 'unavailable' ? ' · non valorisée' : ''}`, close];
    })));
  } else if (tab === 'orders') {
    if (!s.orders.length) root.append(empty('Aucun ordre'));
    else root.append(table(['Date UTC', 'Ordre', 'Quantité', 'Prix', 'État', 'Motif'], [...s.orders].reverse().map(o =>
      [time(o.created_ms), `${labels[o.kind] || o.kind} ${o.pair}`, number(o.qty, 6), number(o.fill_px), labels[o.status] || o.status, o.reason])));
  } else if (tab === 'events') {
    if (!events.length) root.append(empty('Aucun événement'));
    else root.append(table(['Date UTC', 'Type', 'Décision / événement'], [...events].reverse().map(e =>
      [time(e.ts_ms), element('span', e.type, 'event-type'), e.message || JSON.stringify(e.details ?? {})])));
  } else {
    if (!s.versions.length) root.append(empty('Aucune version de stratégie active'));
    else root.append(table(['Version', 'Date UTC', 'Statut'], s.versions.map(v =>
      [v.id, time(v.created_at_ms ?? v.declared_at_ms), v.status || v.name || '-'])));
  }
  icons();
  if (focusedPosition) [...root.querySelectorAll('[data-position]')]
    .find(b => b.dataset.position === focusedPosition)?.focus({preventScroll: true});
}

export function ordersCSV(snapshot) {
  const fields = ['request_id', 'decision_id', 'created_ms', 'filled_ms', 'pair', 'kind',
    'status', 'qty', 'fill_px', 'reason', 'origin', 'quote_id'];
  const escape = value => {
    let text = String(value ?? '');
    if (typeof value === 'string' && /^[=+\-@\t\r]/.test(text)) text = `'${text}`;
    return `"${text.replaceAll('"', '""')}"`;
  };
  const lines = [fields.join(','), ...snapshot.orders.map(o => fields.map(f => escape(o[f])).join(','))];
  return `\ufeff${lines.join('\r\n')}`;
}

export function exportOrders(snapshot) {
  const url = URL.createObjectURL(new Blob([ordersCSV(snapshot)], {type: 'text/csv;charset=utf-8'}));
  const a = element('a'); a.href = url; a.download = `tbot-${snapshot.id}-ordres.csv`;
  document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000);
}
