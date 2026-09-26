const positive = value => Number.isFinite(value) && value > 0;

export function quoteAge(snapshot, now = Date.now()) {
  const received = snapshot?.feed?.received_at_ms;
  if (!Number.isSafeInteger(received) || received < 0 || !Number.isFinite(now)) return null;
  return now >= received ? now - received : null;
}

export function quoteStatus(snapshot, now = Date.now(), online = true) {
  if (!online || !snapshot) return 'disconnected';
  if (snapshot.lifecycle === 'ended') return 'stopped';
  const feed = snapshot.feed, cadence = snapshot.config?.cadence_cotations_ms;
  const age = quoteAge(snapshot, now);
  if (age === null || !positive(cadence) || !positive(feed?.bid) ||
      !positive(feed?.ask) || feed.bid > feed.ask) return 'disconnected';
  if (feed.status !== 'fresh') return feed.status === 'stale' ? 'stale' : 'disconnected';
  return age <= 2 * cadence ? 'fresh' : 'stale';
}

export function displaySnapshot(snapshot, now = Date.now(), online = true) {
  if (!snapshot) return null;
  const status = quoteStatus(snapshot, now, online);
  const positions = snapshot.positions.map(p => {
    const age = Number.isSafeInteger(p.mark_ts_ms) ? now - p.mark_ts_ms : null;
    const unavailable = p.valuation_status === 'unavailable' || age === null || age < 0;
    const stale = status !== 'fresh' || age > 2 * snapshot.config.cadence_cotations_ms;
    return {...p, valuation_status: unavailable ? 'unavailable' : stale ? 'stale' : p.valuation_status};
  });
  let valuation = snapshot.account.valuation_status;
  if (positions.some(p => p.valuation_status === 'unavailable')) valuation = 'unavailable';
  else if (positions.some(p => p.valuation_status === 'stale')) valuation = 'stale';
  return {...snapshot, feed: {...snapshot.feed, status}, positions,
    account: {...snapshot.account, valuation_status: valuation}};
}
