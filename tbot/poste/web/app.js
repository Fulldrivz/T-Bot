import {$, icons, renderSnapshot, renderSessions, renderRecords, exportOrders} from './views.js';
import {initChart, drawChart, setInterval as chartInterval} from './chart.js';
import {quoteStatus, displaySnapshot} from './freshness.js';
import {initComparison, openComparison, updateComparison} from './comparison.js';

const state = {sessions: [], selected: null, snapshot: null, events: [], tab: 'positions',
  token: null, capabilities: {}, online: false, busy: false, refreshing: false,
  pending: null, epoch: 0, ticks: 0, eventCursor: 0, connectionNotice: false, listReceivedAt: null};

function stored(key, fallback = null) {
  try { return JSON.parse(sessionStorage.getItem(key)) ?? fallback; }
  catch { return fallback; }
}

function persist(key, value) {
  try { sessionStorage.setItem(key, JSON.stringify(value)); } catch { /* Storage is optional. */ }
}

function notice(message, error = false, connection = false) {
  state.connectionNotice = connection;
  $('notice').hidden = !message;
  $('notice').classList.toggle('error', error);
  $('notice-text').textContent = message;
  $('retry').hidden = !state.pending;
  if ($('session-dialog').open && error) {
    $('form-error').textContent = message;
    $('form-error').hidden = false;
  }
}

async function api(path, options = {}) {
  const headers = options.body ? {'Content-Type': 'application/json', 'X-CSRF-Token': state.token} : {};
  const response = await fetch(`/api${path}`, {credentials: 'same-origin', cache: 'no-store',
    signal: AbortSignal.timeout(10000), ...options, headers});
  let data;
  try { data = await response.json(); } catch { throw new Error('Réponse du serveur illisible.'); }
  if (!response.ok) {
    const error = new Error(data.error?.message || `Erreur HTTP ${response.status}`);
    error.status = response.status;
    error.code = data.error?.code;
    throw error;
  }
  return data;
}

function controls() {
  const s = state.snapshot, blocked = state.busy || !!state.pending || !state.online;
  const active = s?.lifecycle === 'running';
  $('run').disabled = blocked || !s || !['ready', 'running', 'paused'].includes(s.lifecycle);
  $('run').querySelector('span').textContent = active ? 'Suspendre' : s?.lifecycle === 'paused' ? 'Reprendre' : 'Démarrer';
  const runIcon = $('run').querySelector('svg, i'), placeholder = document.createElement('i');
  placeholder.dataset.lucide = active ? 'pause' : 'play';
  if (runIcon) runIcon.replaceWith(placeholder);
  $('stop').disabled = blocked || !s || ['ended', 'draining'].includes(s.lifecycle);
  $('duplicate').disabled = blocked || !s;
  $('buy').disabled = blocked || !active || quoteStatus(s) !== 'fresh' || s?.config.account_mode !== 'manual';
  $('focus-order').disabled = !s || s.config.account_mode !== 'manual';
  $('export').disabled = !s?.orders.length;
  $('create').disabled = blocked || !state.capabilities.manual;
  $('retry').disabled = state.busy || !state.online;
  $('compare-sessions').disabled = state.busy;
  for (const id of ['new-session', 'new-small', 'new-mobile']) $(id).disabled = blocked;
  for (const id of ['order-sl', 'order-tp', 'notional']) $(id).disabled = s?.config.account_mode === 'bot';
  $('connection-label').textContent = state.online ? 'Connexion locale active' : 'Connexion interrompue';
  document.querySelector('.status-dot').classList.toggle('off', !state.online);
  icons();
}

function render() {
  updateComparison(state.sessions, state.online, state.listReceivedAt);
  const snapshot = displaySnapshot(state.snapshot, Date.now(), state.online);
  if (snapshot) { renderSnapshot(snapshot); drawChart(snapshot); }
  renderRecords(state.tab, snapshot, state.events, id => mutate('close', {decision_id: id}),
    state.busy || !!state.pending || !state.online);
  controls();
}

async function loadEvents(id) {
  const result = await api(`/sessions/${id}/events?after=${state.eventCursor}&limit=100`);
  if (id === state.selected) {
    const merged = new Map([...state.events, ...result.events].map(e => [e.id, e]));
    state.events = [...merged.values()].sort((a, b) => a.id - b.id).slice(-200);
    state.eventCursor = result.next_cursor;
  }
}

function accept(snapshot) {
  state.snapshot = snapshot; state.selected = snapshot.id;
  persist('tbot-selected', snapshot.id);
  const i = state.sessions.findIndex(s => s.id === snapshot.id);
  if (i < 0) state.sessions.push(snapshot); else state.sessions[i] = snapshot;
  renderSessions(state.sessions, state.selected, choose);
}

function orderDefaults(snapshot) {
  $('order-sl').value = snapshot.config.stop_loss_pct * 100;
  $('order-tp').value = snapshot.config.take_profit_pct * 100;
  $('notional').value = Math.min(100, snapshot.config.initial_capital * snapshot.config.max_position_pct).toFixed(2);
}

async function choose(id) {
  if (state.busy) return;
  const epoch = ++state.epoch;
  try {
    const snapshot = await api(`/sessions/${id}/snapshot`);
    if (epoch !== state.epoch) return;
    accept(snapshot); state.events = []; state.eventCursor = 0; state.online = true;
    orderDefaults(snapshot); render(); await loadEvents(id); render();
  } catch (error) { notice(error.message, true); }
}

async function refresh() {
  if (state.refreshing || state.busy) return;
  state.refreshing = true;
  const epoch = state.epoch, id = state.selected;
  try {
    if (!state.token) {
      const bootstrap = await api('/bootstrap');
      state.token = bootstrap.csrf_token; configure(bootstrap.capabilities);
    }
    if (id) {
      const snapshot = await api(`/sessions/${id}/snapshot`);
      if (epoch === state.epoch && id === state.selected) {
        accept(snapshot);
        if (state.tab === 'events') await loadEvents(id);
      }
    }
    if (++state.ticks % 5 === 0 || !id || $('compare-dialog').open) {
      const result = await api('/sessions');
      if (epoch === state.epoch) {
        state.sessions = result.sessions;
        state.listReceivedAt = Date.now();
        renderSessions(state.sessions, state.selected, choose);
        if (!state.selected && state.sessions.length) {
          const selected = stored('tbot-selected');
          await choose(state.sessions.find(s => s.id === selected)?.id || state.sessions[0].id);
        }
      }
    }
    state.online = true;
    if (state.connectionNotice) {
      notice(state.pending ? 'Une commande attend confirmation. Réessayer conserve son identifiant.' : '', !!state.pending);
    }
  } catch (error) {
    state.online = false;
    notice(`Connexion au poste interrompue : ${error.message}`, true, true);
  } finally { state.refreshing = false; render(); }
}

async function sendPending() {
  if (!state.pending || state.busy) return;
  state.busy = true; state.epoch++; controls();
  const pending = state.pending;
  try {
    const result = await api(pending.path, {method: 'POST', body: JSON.stringify(pending.payload)});
    const snapshot = result.snapshot || result;
    if (!snapshot.id || !snapshot.config || !snapshot.feed || !snapshot.account ||
        !Array.isArray(snapshot.positions) || !Array.isArray(snapshot.orders)) {
      throw new Error('Instantané incomplet.');
    }
    state.pending = null; persist('tbot-pending', null); state.online = true;
    if (snapshot.id !== state.selected) { state.events = []; state.eventCursor = 0; }
    accept(snapshot);
    if (pending.path === '/sessions') { $('session-dialog').close(); orderDefaults(snapshot); }
    notice(result.command?.status === 'refused' ? result.command.reason || 'Ordre refusé.' : '');
    try { await loadEvents(snapshot.id); } catch { /* The acknowledged command stays acknowledged. */ }
  } catch (error) {
    // Only an explicit client rejection guarantees that this command was not applied.
    if (error.status === 403 && error.code === 'csrf_refused') {
      try {
        const b = await api('/bootstrap'); state.token = b.csrf_token;
        notice('Session serveur renouvelée. Réessayer conserve la commande initiale.', true);
      } catch { state.online = false; notice('Connexion interrompue. Commande conservée.', true); }
    } else if (error.status && error.status < 500) {
      state.pending = null; persist('tbot-pending', null);
      notice(error.code === 'revision_conflict' ? 'État modifié depuis le dernier affichage. Vérifier les valeurs puis renouveler la commande.' : error.message, true);
      if (error.code === 'revision_conflict') window.setTimeout(refresh, 0);
    } else {
      notice('Réponse non confirmée. Le statut de la commande est inconnu ; réessayer conserve son identifiant.', true);
    }
  } finally { state.busy = false; render(); }
}

async function mutate(action, payload = {}) {
  if (!state.snapshot || state.busy || state.pending) return;
  state.pending = {path: `/sessions/${state.selected}/${action}`, payload: {
    request_id: crypto.randomUUID(), expected_revision: state.snapshot.revision, ...payload}};
  persist('tbot-pending', state.pending);
  await sendPending();
}

function openSession(duplicate = false) {
  if (state.pending || state.busy) return;
  $('session-form').reset(); $('form-error').hidden = true;
  if (duplicate && state.snapshot) {
    $('session-name').value = `${state.snapshot.name} - copie`.slice(0, 64);
    for (const [key, value] of Object.entries(state.snapshot.config)) {
      const field = $('session-form').elements.namedItem(key);
      if (field) field.value = key.endsWith('_pct') ? value * 100 : value;
    }
  }
  $('session-dialog').showModal(); $('session-name').focus();
}

function configure(capabilities) {
  state.capabilities = capabilities;
  const fill = (id, values, labels) => {
    $(id).replaceChildren();
    values.forEach(value => $(id).add(new Option(labels[value] || value, value)));
  };
  fill('new-instrument', capabilities.instruments || ['BTCUSDT'], {BTCUSDT:'BTC / USDT', ETHUSDT:'ETH / USDT'});
  fill('new-source', capabilities.feeds || ['synthetic'], {synthetic:'Synthétiques (hors ligne)', binance:'Binance public (direct)'});
  fill('new-mode', capabilities.bot ? ['manual','bot'] : ['manual'], {manual:'Manuelles', bot:'Stratégie automatique'});
  if (capabilities.qa_preview) {
    $('preview-banner').hidden = false;
    document.title = 'T-Bot | Validation UI (donnees fictives)';
  }
}

function bindTabs() {
  document.querySelectorAll('[data-tab]').forEach(button => {
    button.addEventListener('click', async () => {
      state.tab = button.dataset.tab;
      document.querySelectorAll('[data-tab]').forEach(b => {
        b.classList.toggle('selected', b === button); b.setAttribute('aria-selected', String(b === button));
      });
      render();
      if (state.tab === 'events' && state.selected) {
        try { await loadEvents(state.selected); render(); } catch (e) { notice(e.message, true); }
      }
    });
    button.addEventListener('keydown', e => {
      if (!['ArrowRight','ArrowLeft','Home','End'].includes(e.key)) return;
      e.preventDefault(); const tabs = [...document.querySelectorAll('[data-tab]')];
      let i = tabs.indexOf(button) + (e.key === 'ArrowRight' ? 1 : -1);
      if (e.key === 'Home') i = 0; if (e.key === 'End') i = tabs.length - 1;
      const target = tabs[(i + tabs.length) % tabs.length]; target.focus(); target.click();
    });
  });
}

function bindForms() {
  $('order-form').addEventListener('submit', e => {
    e.preventDefault(); controls(); if ($('buy').disabled) return;
    mutate('order', {notional: Number($('notional').value),
      stop_loss_pct: Number($('order-sl').value) / 100, take_profit_pct: Number($('order-tp').value) / 100});
  });
  $('session-form').addEventListener('submit', e => {
    e.preventDefault(); if (state.busy || state.pending || $('create').disabled) return;
    const values = Object.fromEntries(new FormData(e.currentTarget)), config = {account_currency:'USDT'};
    for (const [key, value] of Object.entries(values)) {
      if (key === 'name') continue;
      config[key] = ['instrument','feed_mode','account_mode'].includes(key) ? value : Number(value);
      if (key.endsWith('_pct')) config[key] /= 100;
    }
    state.pending = {path:'/sessions', payload:{request_id:crypto.randomUUID(),
      expected_revision:0, name:values.name.trim(), config}};
    persist('tbot-pending', state.pending); sendPending();
  });
}

function bind() {
  initComparison(choose);
  $('compare-sessions').addEventListener('click', () => { openComparison(state.selected); refresh(); });
  $('focus-order').addEventListener('click', () => {
    $('order-form').scrollIntoView({block:'center'}); $('notional').focus({preventScroll:true});
  });
  for (const id of ['new-session','new-small','new-mobile']) $(id).addEventListener('click', () => openSession());
  $('duplicate').addEventListener('click', () => openSession(true));
  $('close-dialog').addEventListener('click', () => $('session-dialog').close());
  $('dismiss').addEventListener('click', () => { if (!state.pending) notice(''); });
  $('retry').addEventListener('click', sendPending);
  $('run').addEventListener('click', () => mutate(state.snapshot.lifecycle === 'running' ? 'pause' : 'start'));
  $('stop').addEventListener('click', () => $('confirm-dialog').showModal());
  $('cancel-stop').addEventListener('click', () => $('confirm-dialog').close());
  $('confirm-stop').addEventListener('click', () => { $('confirm-dialog').close(); mutate('stop'); });
  $('export').addEventListener('click', () => exportOrders(state.snapshot));
  document.querySelectorAll('[data-allocation]').forEach(button => button.addEventListener('click', () => {
    if (state.snapshot) $('notional').value = Math.max(0, state.snapshot.account.cash * Number(button.dataset.allocation)).toFixed(2);
  }));
  document.querySelectorAll('[data-interval]').forEach(button => button.addEventListener('click', () => {
    document.querySelectorAll('[data-interval]').forEach(b => {
      b.classList.toggle('selected', b === button); b.setAttribute('aria-pressed', String(b === button));
    });
    chartInterval(Number(button.dataset.interval)); render();
  }));
  bindTabs(); bindForms();
}

async function start() {
  icons(); initChart(); bind(); state.pending = stored('tbot-pending');
  try {
    const bootstrap = await api('/bootstrap'); state.token = bootstrap.csrf_token;
    configure(bootstrap.capabilities); state.online = true;
    const result = await api('/sessions'); state.sessions = result.sessions; state.listReceivedAt = Date.now();
    renderSessions(state.sessions, state.selected, choose);
    const selected = stored('tbot-selected');
    if (state.sessions.length) await choose(state.sessions.find(s => s.id === selected)?.id || state.sessions[0].id);
    if (state.pending) notice('Une commande précédente attend confirmation. Réessayer conserve son identifiant.', true);
    else if (!state.sessions.length && state.capabilities.manual) openSession();
  } catch (error) { notice(`Poste indisponible : ${error.message}`, true, true); }
  render();
  window.setInterval(refresh, 2000);
  window.setInterval(() => {
    $('clock').textContent = `${new Date().toLocaleTimeString('fr-FR', {timeZone:'UTC'})} UTC`;
    const displayed = state.snapshot && quoteStatus(state.snapshot, Date.now(), state.online);
    updateComparison(state.sessions, state.online, state.listReceivedAt);
    if (displayed && $('feed-badge').dataset.status !== displayed) render();
  }, 1000);
}
start();
