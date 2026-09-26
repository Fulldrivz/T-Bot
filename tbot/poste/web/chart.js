let chart, candles, volumes, quoteLine, selectedId;
let interval = 1;
let previous = [];
let hoveredTime = null;
const priceFormat = new Intl.NumberFormat('fr-FR', {maximumFractionDigits:2});

function renderLegend(bar) {
  const stamp = document.getElementById('candle-time');
  stamp.textContent = bar ? `${new Date(bar.time * 1000).toLocaleString('fr-FR', {
    timeZone:'UTC', month:'2-digit', day:'2-digit', hour:'2-digit', minute:'2-digit'})} UTC` : 'Aucune bougie';
  if (bar) stamp.dateTime = new Date(bar.time * 1000).toISOString();
  else stamp.removeAttribute('datetime');
  for (const key of ['open', 'high', 'low', 'close', 'volume']) {
    document.getElementById(`candle-${key}`).textContent =
      Number.isFinite(bar?.[key]) ? priceFormat.format(bar[key]) : '-';
  }
}

function groupBars(rows, minutes) {
  const grouped = new Map();
  rows.forEach(row => {
    const time = Math.floor(row.time / (minutes * 60)) * minutes * 60;
    const old = grouped.get(time);
    if (old) {
      old.high = Math.max(old.high, row.high);
      old.low = Math.min(old.low, row.low);
      old.close = row.close;
      old.volume += row.volume ?? 0;
    } else {
      grouped.set(time, {...row, time});
    }
  });
  return [...grouped.values()].sort((a, b) => a.time - b.time);
}

export function initChart() {
  if (!window.LightweightCharts) return;
  chart = window.LightweightCharts.createChart(document.getElementById('chart'), {
    autoSize: true,
    layout: {background: {color: '#ffffff'}, textColor: '#929b9d', fontSize: 10,
      fontFamily: '-apple-system, BlinkMacSystemFont, Segoe UI, sans-serif'},
    grid: {vertLines: {color: '#f4f6f6'}, horzLines: {color: '#f1f4f3'}},
    rightPriceScale: {borderColor: '#eef1f1', minimumWidth: 68},
    timeScale: {borderColor: '#eef1f1', timeVisible: true, secondsVisible: false},
    crosshair: {vertLine: {color: '#8da7a0'}, horzLine: {color: '#8da7a0'}},
    localization: {locale: 'fr-FR'},
  });
  candles = chart.addCandlestickSeries({upColor: '#1c9477', downColor: '#d1606b',
    wickUpColor: '#1c9477', wickDownColor: '#d1606b', borderVisible: false,
    priceLineVisible: false, lastValueVisible: false});
  candles.priceScale().applyOptions({scaleMargins: {top: 0.1, bottom: 0.22}});
  volumes = chart.addHistogramSeries({priceFormat: {type: 'volume'}, priceScaleId: '',
    lastValueVisible: false, priceLineVisible: false});
  volumes.priceScale().applyOptions({scaleMargins: {top: 0.87, bottom: 0}});
  chart.subscribeCrosshairMove(param => {
    const bar = param.seriesData.get(candles);
    hoveredTime = bar?.time ?? null;
    renderLegend(bar ? {...bar, volume:param.seriesData.get(volumes)?.value} : previous.at(-1));
  });
  document.getElementById('fit-chart').addEventListener('click', () => chart.timeScale().fitContent());
}

export function setInterval(minutes) {
  interval = minutes;
  previous = []; hoveredTime = null;
}

export function drawChart(snapshot) {
  if (!chart) return;
  const bars = groupBars(snapshot.candles || [], interval);
  const changed = selectedId !== snapshot.id;
  if (changed) {
    selectedId = snapshot.id;
    previous = []; hoveredTime = null;
    if (quoteLine) candles.removePriceLine(quoteLine);
    quoteLine = null;
  }
  const sameWindow = previous.length && bars.length >= previous.length &&
    bars[0]?.time === previous[0]?.time;
  if (sameWindow) {
    for (const bar of bars.slice(previous.length - 1)) {
      candles.update(bar);
      volumes.update({time: bar.time, value: bar.volume || 0,
        color: bar.close >= bar.open ? '#d5e9e1' : '#f0dadd'});
    }
  } else {
    candles.setData(bars);
    volumes.setData(bars.map(bar => ({time: bar.time, value: bar.volume || 0,
      color: bar.close >= bar.open ? '#d5e9e1' : '#f0dadd'})));
  }
  if (bars.length && !previous.length) chart.timeScale().fitContent();
  previous = bars;
  renderLegend(bars.find(b => b.time === hoveredTime) || bars.at(-1));
  const times = new Set(bars.map(bar => bar.time));
  const rawMarkers = (snapshot.orders || []).filter(order => order.status === 'filled')
    .map(order => ({time: Math.floor(order.filled_ms / (interval * 60000)) * interval * 60,
      position: order.kind === 'entry' ? 'belowBar' : 'aboveBar',
      color: order.kind === 'entry' ? '#196f94' : '#99622f',
      shape: order.kind === 'entry' ? 'arrowUp' : 'arrowDown',
      text: order.kind === 'entry' ? 'Achat' : 'Sortie'}))
    .filter(marker => times.has(marker.time)).sort((a, b) => a.time - b.time);
  const groupedMarkers = new Map();
  for (const marker of rawMarkers) {
    const key = `${marker.time}:${marker.position}`;
    const old = groupedMarkers.get(key);
    groupedMarkers.set(key, {...marker, count: (old?.count || 0) + 1});
  }
  candles.setMarkers([...groupedMarkers.values()].map(({count, ...marker}) => ({...marker,
    text: count > 1 ? `${count} ${marker.text === 'Achat' ? 'achats' : 'sorties'}` : marker.text})));
  if (snapshot.feed?.bid != null && snapshot.feed.status === 'fresh') {
    const options = {price: snapshot.feed.bid, color: '#7d9992', lineWidth: 1,
      lineStyle: 2, axisLabelVisible: true, title: 'Bid'};
    if (quoteLine) quoteLine.applyOptions(options);
    else quoteLine = candles.createPriceLine(options);
  } else if (quoteLine) {
    candles.removePriceLine(quoteLine);
    quoteLine = null;
  }
  document.getElementById('chart-empty').hidden = bars.length > 0;
}
