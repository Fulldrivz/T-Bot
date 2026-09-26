import test from 'node:test';
import assert from 'node:assert/strict';
import {ordersCSV} from '../../../tbot/poste/web/views.js';

test('CSV preserves entry and exit command IDs and execution trace', () => {
  const orders = [{request_id:'entry-1', decision_id:'s|entry-1', created_ms:10,
    filled_ms:20, pair:'BTCUSDT', kind:'entry', status:'filled', qty:0.5,
    fill_px:100, reason:'budget', origin:'manual', quote_id:3},
  {request_id:'exit-1', decision_id:'s|entry-1', created_ms:30, filled_ms:40,
    pair:'BTCUSDT', kind:'exit', status:'filled', qty:0.5, fill_px:101,
    reason:'manual', origin:'manual', quote_id:5}];
  const before = structuredClone(orders);
  const lines = ordersCSV({orders}).split('\r\n');
  assert.equal(lines.length, 3);
  assert.equal(lines[0], '\ufeffrequest_id,decision_id,created_ms,filled_ms,pair,kind,status,qty,fill_px,reason,origin,quote_id');
  assert.equal(lines[1], '"entry-1","s|entry-1","10","20","BTCUSDT","entry","filled","0.5","100","budget","manual","3"');
  assert.equal(lines[2], '"exit-1","s|entry-1","30","40","BTCUSDT","exit","filled","0.5","101","manual","manual","5"');
  assert.deepEqual(orders, before);
});

test('CSV quotes separators and neutralizes formula prefixes without changing numeric values', () => {
  for (const prefix of ['=', '+', '-', '@', '\t', '\r']) {
    const csv = ordersCSV({orders:[{request_id:`${prefix}SUM(1,2)`,
      reason:'a,"b"', qty:-1, filled_ms:null}]});
    assert.ok(csv.includes(`"'${prefix}SUM(1,2)"`));
    assert.ok(csv.includes('"a,""b"""'));
    assert.ok(csv.includes('"-1"'));
    assert.ok(!csv.includes('null'));
  }
});

test('empty export still contains the trace headers', () => {
  const csv = ordersCSV({orders:[]});
  assert.ok(csv.startsWith('\ufeffrequest_id,decision_id,'));
  assert.equal(csv.split('\r\n').length, 1);
});
