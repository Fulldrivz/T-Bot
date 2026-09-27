import {displaySnapshot} from './freshness.js';

export const MAX_COMPARED = 4;

export function comparisonRows(sessions, selected, now = Date.now(), online = true) {
  const ids = [...new Set(selected)].slice(0, MAX_COMPARED);
  return ids.flatMap(id => {
    const original = sessions.find(s => s.id === id);
    if (!original) return [];
    const s = displaySnapshot(original, now, online);
    const {initial_capital: capital} = s.config, {equity, valuation_status: valuation} = s.account;
    const valid = online && valuation === 'fresh' && Number.isFinite(capital) && capital > 0 && Number.isFinite(equity);
    const result = valid ? (equity / capital - 1) * 100 : null;
    return [{...s, return_pct: Number.isFinite(result) ? result : null}];
  });
}

export function comparisonWarnings(rows) {
  if (rows.length < 2) return [];
  const differ = key => new Set(rows.map(s => s.config[key])).size > 1;
  const notes = [];
  if (differ('feed_mode')) notes.push('Sources de marché différentes');
  if (differ('instrument')) notes.push('Instruments différents');
  if (differ('account_currency')) notes.push('Devises différentes');
  if (differ('created_at_ms')) notes.push('Dates de création différentes');
  if (rows.every(s => s.config.feed_mode === 'synthetic') && differ('seed')) notes.push('Graines synthétiques différentes');
  if (['fee_bps', 'slippage_bps', 'delai_ms', 'ttl_ms'].some(differ)) notes.push('Hypothèses d’exécution différentes');
  return notes;
}
