import {test} from 'node:test';
import assert from 'node:assert/strict';
import {quoteAge, quoteStatus, displaySnapshot} from '../../../tbot/poste/web/freshness.js';

const now = 1790000000000;
const sample = () => ({lifecycle:'running', config:{cadence_cotations_ms:5000},
  feed:{received_at_ms:now, bid:100, ask:101, status:'fresh'},
  account:{equity:995, unrealized_pnl:-5, valuation_status:'fresh'},
  positions:[{mark_ts_ms:now, unrealized_pnl:-5, valuation_status:'fresh'}]});

test('fresh reception expires even if every snapshot repeats fresh', () => {
  const s = sample();
  assert.equal(quoteAge(s, now + 1000), 1000);
  assert.equal(quoteStatus(s, now + 10000), 'fresh');
  assert.equal(quoteStatus(s, now + 10001), 'stale');
});

test('missing, future or invalid reception cannot enable an order', () => {
  for (const received of [null, undefined, '1790000000000', NaN, Infinity, -1, now + 1]) {
    const s = sample(); s.feed.received_at_ms = received;
    assert.equal(quoteAge(s, now), null);
    assert.equal(quoteStatus(s, now), 'disconnected');
  }
});

test('invalid prices or cadence cannot be fresh', () => {
  for (const values of [{bid:0}, {ask:NaN}, {bid:102}, {ask:-1}, {bid:Infinity}]) {
    const s = sample(); Object.assign(s.feed, values);
    assert.equal(quoteStatus(s, now), 'disconnected');
  }
  for (const cadence of [undefined, 0, -1, NaN, Infinity]) {
    const s = sample(); s.config.cadence_cotations_ms = cadence;
    assert.equal(quoteStatus(s, now), 'disconnected');
  }
});

test('server incidents, local disconnection and ended sessions remain explicit', () => {
  const s = sample();
  assert.equal(quoteStatus(s, now, false), 'disconnected');
  for (const status of ['stale', 'disconnected']) {
    s.feed.status = status;
    assert.equal(quoteStatus(s, now), status);
  }
  s.lifecycle = 'ended'; s.feed.status = 'fresh';
  assert.equal(quoteStatus(s, now), 'stopped');
});

test('display marks aging without changing accounting numbers or the source snapshot', () => {
  const s = sample(), original = structuredClone(s);
  const view = displaySnapshot(s, now + 10001);
  assert.equal(view.feed.status, 'stale');
  assert.equal(view.account.valuation_status, 'stale');
  assert.equal(view.positions[0].valuation_status, 'stale');
  assert.equal(view.account.equity, 995);
  assert.equal(view.account.unrealized_pnl, -5);
  assert.deepEqual(s, original);
});

test('missing position marks stay unavailable while cash-only accounts need no mark', () => {
  const s = sample(); s.positions[0].mark_ts_ms = null;
  assert.equal(displaySnapshot(s, now).account.valuation_status, 'unavailable');
  s.positions = [];
  assert.equal(displaySnapshot(s, now + 60000).account.valuation_status, 'fresh');
});
