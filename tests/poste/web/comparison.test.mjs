import test from 'node:test';
import assert from 'node:assert/strict';
import {comparisonRows, comparisonWarnings} from '../../../tbot/poste/web/comparison-model.js';

const now = 1790000000000;
const sample = (id = 'one') => ({id, name:id, lifecycle:'running',
  config:{initial_capital:1000, cadence_cotations_ms:5000, created_at_ms:now - 3600000,
    instrument:'BTCUSDT', account_currency:'USDT', feed_mode:'synthetic', fee_bps:10, slippage_bps:5},
  feed:{received_at_ms:now, bid:100, ask:101, status:'fresh'},
  account:{cash:900, equity:990, realized_pnl:-3, unrealized_pnl:-7, valuation_status:'fresh'},
  positions:[{mark_ts_ms:now, valuation_status:'fresh'}]});

test('compares capital-relative account return without replacing accounting values', () => {
  const a = sample(), b = sample('two');
  b.config.initial_capital = 10000; b.account.equity = 9900;
  const originals = structuredClone([a, b]);
  const rows = comparisonRows([a, b], ['two', 'one'], now);
  assert.equal(rows[0].id, 'two');
  assert.ok(Math.abs(rows[0].return_pct + 1) < 1e-10);
  assert.equal(rows[0].return_pct, rows[1].return_pct);
  assert.equal(rows[1].account.realized_pnl, -3);
  assert.equal(rows[1].account.unrealized_pnl, -7);
  assert.deepEqual([a, b], originals);
});

test('invalid denominators and missing equity stay unavailable, not zero', () => {
  for (const value of [null, undefined, NaN, Infinity, 0, -1, '1000']) {
    const s = sample(); s.config.initial_capital = value;
    assert.equal(comparisonRows([s], [s.id], now)[0].return_pct, null);
  }
  for (const value of [null, undefined, NaN, Infinity, '990']) {
    const s = sample(); s.account.equity = value;
    assert.equal(comparisonRows([s], [s.id], now)[0].return_pct, null);
  }
  const s = sample(); s.account.equity = 0;
  assert.equal(comparisonRows([s], [s.id], now)[0].return_pct, -100);
});

test('expired quotes and missing marks cannot show a current percentage', () => {
  const s = sample();
  assert.equal(comparisonRows([s], [s.id], now + 10001)[0].return_pct, null);
  const dated = comparisonRows([s], [s.id], now + 10001)[0];
  assert.equal(dated.account.valuation_status, 'stale');
  assert.equal(dated.account.equity, 990);
  s.positions[0].mark_ts_ms = null;
  assert.equal(comparisonRows([s], [s.id], now)[0].return_pct, null);
});

test('offline or unavailable account is not eligible for a current return', () => {
  const s = sample();
  assert.equal(comparisonRows([s], [s.id], now, false)[0].return_pct, null);
  s.account.valuation_status = 'unavailable';
  assert.equal(comparisonRows([s], [s.id], now)[0].return_pct, null);
});

test('closed cash-only account keeps final return without an active quote', () => {
  const s = sample(); s.positions = []; s.lifecycle = 'ended';
  s.feed.received_at_ms = null;
  assert.ok(Math.abs(comparisonRows([s], [s.id], now)[0].return_pct + 1) < 1e-10);
});

test('selection is unique, bounded, in user order and tolerates removed sessions', () => {
  const sessions = ['a','b','c','d','e'].map(sample);
  assert.deepEqual(comparisonRows(sessions, ['b','b','a','d','c','e'], now).map(s => s.id), ['b','a','d','c']);
  assert.deepEqual(comparisonRows(sessions, ['gone','b'], now).map(s => s.id), ['b']);
  assert.deepEqual(comparisonRows(sessions, [], now), []);
});

test('different sources, currencies, instruments, creation dates and costs are explicit', () => {
  const a = sample(), b = sample('two');
  assert.deepEqual(comparisonWarnings([a, b]), []);
  assert.deepEqual(comparisonWarnings([a]), []);
  for (const [key, value] of Object.entries({feed_mode:'binance', account_currency:'EUR',
    instrument:'ETHUSDT', created_at_ms:now, fee_bps:20, slippage_bps:9, delai_ms:100, seed:32})) {
    const changed = structuredClone(b); changed.config[key] = value;
    assert.equal(comparisonWarnings([a, changed]).length, 1, key);
  }
});
