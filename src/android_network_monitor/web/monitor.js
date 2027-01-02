// SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
// SPDX-License-Identifier: MIT

'use strict';
const byId = id => document.getElementById(id);
const styles = getComputedStyle(document.documentElement);
const color = name => styles.getPropertyValue('--' + name).trim();
const elements = new Map();
const places = new Map();
const collator = new Intl.Collator(undefined, {numeric: true});
const searchFields = ['app', 'package', 'detail', 'uid', 'protocol', 'ip', 'port',
                      'local_port', 'hostname', 'network', 'organization', 'asn', 'country', 'country_code', 'state'];
let data, paused = false, timer, request, copied;
let atlas, markers = [], hover = '', selected = '', sortKey, direction = 1;

function element(tag, text, css) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (css) node.className = css;
  return node;
}

async function copy(ip) {
  try {
    await navigator.clipboard.writeText(ip);
    byId('toast').textContent = 'Copied ' + ip;
  } catch {
    byId('toast').textContent = 'Select the IP and copy it manually';
  }
  clearTimeout(copied);
  copied = setTimeout(() => byId('toast').textContent = '', 2000);
}

function canvasContext(canvas) {
  const w = canvas.clientWidth, h = canvas.clientHeight;
  const ratio = window.devicePixelRatio || 1;
  canvas.width = Math.round(w * ratio);
  canvas.height = Math.round(h * ratio);
  const ctx = canvas.getContext('2d');
  ctx?.scale(ratio, ratio);
  return {ctx, w, h};
}

function meter(canvas, part, total, foreground, background) {
  const {ctx, w, h} = canvasContext(canvas);
  if (!ctx || !w || !total) return;
  // One segment per matching socket. Use a solid ratio when ticks would merge.
  if (total * 5 > w) {
    ctx.fillStyle = background;
    ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = foreground;
    ctx.fillRect(0, 0, w * part / total, h);
    return;
  }
  const step = (w + 2) / total;
  for (let i = 0; i < total; i++) {
    const x = Math.round(i * step);
    ctx.fillStyle = i < part ? foreground : background;
    ctx.fillRect(x, 0, Math.round((i + 1) * step) - x - 2, h);
  }
}

// Keep all three series so changing the interface doesn't lose the last minute.
const samples = [];
function recordTraffic(sample) {
  if (!sample) {
    samples.length = 0;
  } else {
    const last = samples[samples.length - 1];
    if (last && sample.time < last.time) samples.length = 0;
    if (sample.time !== last?.time) samples.push(sample);
    while (samples.length && samples[0].time < sample.time - 60) samples.shift();
  }
  drawTraffic();
}

function amount(bytes, rate = false) {
  if (bytes == null) return 'NA';
  const units = ['KB', 'MB', 'GB', 'TB'];
  let value = bytes / 1000, unit = 0;
  while (value >= 1000 && unit < units.length - 1) {
    value /= 1000;
    unit++;
  }
  return value.toFixed(2) + ' ' + units[unit] + (rate ? '/s' : '');
}

function drawTraffic() {
  const scope = byId('interface').value;
  const latest = samples[samples.length - 1];
  const stats = latest?.[scope];
  for (const key of ['down', 'up', 'received', 'sent']) {
    byId(key).textContent = amount(stats?.[key], key === 'down' || key === 'up');
  }
  const chart = byId('traffic-chart');
  const {ctx, w, h} = canvasContext(chart);
  const note = byId('traffic-note');
  note.hidden = stats?.down != null;
  if (!note.hidden) {
    note.textContent = stats?.available ? 'Waiting for samples…' : 'Traffic unavailable';
    return;
  }
  if (!ctx || !w || !h) return;
  let peak = 1000;
  for (const sample of samples) {
    const point = sample[scope];
    if (point) peak = Math.max(peak, point.down, point.up);
  }
  const step = 10 ** Math.floor(Math.log10(peak));
  const ceiling = Math.ceil(peak / step) * step;
  const top = 8, floor = h - 20;
  const left = 72, right = w - 4;
  ctx.font = getComputedStyle(chart).font;
  ctx.fillStyle = '#b7c1bc';
  ctx.fillText(amount(ceiling, true).replace('.00 ', ' '), 0, top + 4);
  ctx.fillText('0', 0, floor + 3);
  ctx.strokeStyle = '#3b4541';
  ctx.beginPath();
  for (const y of [top, (top+floor)/2, floor]) {
    ctx.moveTo(left, y);
    ctx.lineTo(right, y);
  }
  for (let i=0; i<=4; i++) {
    const x = left + (right-left)*i/4;
    ctx.moveTo(x, top);
    ctx.lineTo(x, floor);
    ctx.textAlign = i === 0 ? 'left' : i === 4 ? 'right' : 'center';
    if (w >= 355 || i%2 === 0) ctx.fillText(i === 4 ? 'Now' : '−' + (60-i*15) + 's', x, h-3);
  }
  ctx.stroke();
  const maxGap = Math.max(2, 3 * (data.interval_ms ?? 1000) / 1000);
  for (const key of ['down', 'up']) {
    let prev, x, y;
    ctx.beginPath();
    for (const sample of samples) {
      const value = sample[scope]?.[key];
      if (value == null) {
        prev = null;
        continue;
      }
      x = right - (right-left)*(latest.time-sample.time)/60;
      y = floor - (floor-top)*value/ceiling;
      if (prev && sample.time - prev.time <= maxGap) ctx.lineTo(x, y);
      else ctx.moveTo(x, y);
      prev = sample;
    }
    ctx.lineWidth = 1.8;
    ctx.strokeStyle = ctx.fillStyle = color(key);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(x, y, 3, 0, 2*Math.PI);
    ctx.fill();
  }
}
byId('interface').onchange = drawTraffic;
new ResizeObserver(drawTraffic).observe(byId('traffic-chart'));

function drawMap() {
  if (!atlas) return;
  try {
    paintMap();
  } catch {
    disableMap();
  }
}

function disableMap() {
  atlas = null;
  markers = [];
  world.hidden = true;
  byId('map-tip').hidden = true;
  byId('map-error').hidden = false;
}

function paintMap() {
  const {ctx, w, h} = canvasContext(byId('world'));
  const scale = Math.min(w/362, (h-6)/142);
  const left = (w-360*scale)/2, top = (h-142*scale)/2;
  const dx = x => left + x*scale;
  const dy = y => top + y*scale;
  // Registration marks remain aligned to the map on every screen size.
  ctx.fillStyle = '#424b48';
  for (let x=0; x<=360; x+=30) {
    for (let y=0; y<=140; y+=35) {
      ctx.fillRect(dx(x)-2, dy(y), 5, 1);
      ctx.fillRect(dx(x), dy(y)-2, 1, 5);
    }
  }
  ctx.fillStyle = '#64716d';
  const size = Math.max(1, scale*1.35);
  atlas.land.forEach((runs, i) => {
    for (let j=0; j<runs.length; j+=2) {
      for (let x=runs[j]; x<runs[j+1]; x+=2) {
        ctx.fillRect(dx(x)-size/2, dy(2*i)-size/2, size, size);
      }
    }
  });
  markers = [];
  const focus = hover || selected;
  const destination = color('destination');
  const ordered = [...places].sort(([a],[b]) => Number(a === focus) - Number(b === focus));
  for (const [country, group] of ordered) {
    const point = atlas.centers[group.code];
    if (!point) continue;
    const x = dx(point[0]), y = dy(Math.min(140, point[1]));
    const radius = 3 + Math.min(Math.sqrt(group.count), 4);
    markers.push({x, y, country});
    const opacity = !focus || country === focus ? 1 : .45;
    const circle = r => {
      ctx.beginPath();
      ctx.arc(x, y, r, 0, Math.PI*2);
    };
    circle(radius+6);
    ctx.globalAlpha = opacity * .22;
    ctx.fillStyle = destination;
    ctx.fill();
    ctx.globalAlpha = opacity;
    ctx.strokeStyle = destination;
    ctx.lineWidth = country === focus ? 2 : 1;
    ctx.stroke();
    circle(radius);
    ctx.fill();
    circle(1.7);
    ctx.fillStyle = '#fff6db';
    ctx.fill();
  }
  ctx.globalAlpha = 1;
  updateTip(w, h);
}

function highlight(country) {
  if (hover === country) return;
  hover = country;
  drawMap();
}

function updateTip(w, h) {
  const marker = markers.find(point => point.country === hover);
  const tip = byId('map-tip');
  tip.hidden = !marker;
  if (!marker) return;
  tip.textContent = hover + ' · ' + places.get(hover).count;
  const width = tip.offsetWidth, height = tip.offsetHeight;
  const above = marker.y - height - 14;
  tip.style.left = Math.max(0, Math.min(marker.x - width/2, w - width - 2)) + 'px';
  tip.style.top = (above >= 0 ? above : Math.min(marker.y + 14, h - height)) + 'px';
}

function markerAt(event) {
  const distance = p => Math.hypot(p.x-event.offsetX, p.y-event.offsetY);
  return markers.filter(p => distance(p) < 14).sort((a,b) => distance(a)-distance(b))[0];
}

const world = byId('world');
world.onpointermove = event => {
  const marker = markerAt(event);
  world.classList.toggle('on-marker', !!marker);
  highlight(marker?.country || '');
};
world.onpointerleave = () => highlight('');
world.onclick = event => {
  const marker = markerAt(event);
  if (marker) selectCountry(marker.country);
};
fetch('/world.json').then(response => {
  if (!response.ok) throw new Error('Map unavailable');
  return response.json();
}).then(geometry => {
  if (!Array.isArray(geometry.land) || !geometry.centers) throw new Error('Invalid map');
  atlas = geometry;
  drawMap();
}).catch(disableMap);

function selectCountry(country) {
  selected = country === selected ? '' : country;
  byId('location-filter').hidden = !selected;
  byId('clear-place').textContent = selected;
  render();
}

function placeButton(country) {
  const button = element('button', '', 'place');
  button.type = 'button';
  button.title = 'Filter by ' + country;
  button.onclick = () => selectCountry(country);
  button.onpointerenter = event => {
    if (event.pointerType !== 'touch') highlight(country);
  };
  button.onpointerleave = () => highlight('');
  button.append(element('span', country, 'name'), document.createElement('canvas'), element('b',''));
  return button;
}

function overview(rows) {
  const tcp = rows.filter(r => r.protocol === 'TCP').length;
  const ipv4 = rows.filter(r => !r.ip.includes(':')).length;
  const count = rows.length;
  byId('scope').textContent = byId('recent').checked ? 'Connections in 60s' : 'Active connections';
  byId('total').textContent = count;
  byId('total').classList.toggle('large-count', count >= 100);
  byId('tcp').textContent = tcp;
  byId('udp').textContent = count-tcp;
  byId('ipv4').textContent = ipv4;
  byId('ipv6').textContent = count-ipv4;
  meter(byId('meter'), tcp, count, color('tcp'), color('udp'));

  const groups = new Map();
  for (const row of rows) {
    if (!row.country_code) continue;
    const key = row.country;
    if (!groups.has(key)) groups.set(key, {count:0, code:row.country_code});
    groups.get(key).count++;
  }
  const list = byId('places');
  byId('region-count').textContent = groups.size;
  for (const [country, {button}] of places) {
    if (!groups.has(country)) {
      button.remove();
      places.delete(country);
    }
  }
  if (!groups.has(hover)) hover = '';
  if (!groups.size) list.textContent = 'No matching countries';
  else if (!list.children.length) list.textContent = '';
  const ranked = [...groups].sort((a,b) => b[1].count - a[1].count || a[0].localeCompare(b[0]));
  const destination = color('destination');
  ranked.forEach(([country, group], i) => {
    const button = places.get(country)?.button || placeButton(country);
    group.button = button;
    places.set(country, group);
    if (list.children[i] !== button) list.insertBefore(button, list.children[i] || null);
    button.setAttribute('aria-pressed', selected === country);
    button.lastChild.textContent = group.count;
    meter(button.querySelector('canvas'), group.count, count, destination, '#404845');
  });
  drawMap();
}
new ResizeObserver(() => {
  if (data) overview(filteredRows());
}).observe(document.querySelector('.instrument'));

function makeRow(r) {
  const tr = document.createElement('tr');
  const app = element('div', '', 'app');
  tr.insertCell().append(app);
  if (data.demo && !r.icon) {
    const initial = element('span', r.app[0], 'app-icon initial');
    initial.setAttribute('aria-hidden', 'true');
    app.append(initial);
  }
  const identity = element('div', '', 'identity');
  app.append(identity);
  if (r.app === 'Shared UID') {
    const details = document.createElement('details');
    details.append(element('summary', r.app + ' · ' + r.package), element('small', r.detail));
    identity.append(details);
  } else {
    identity.textContent = r.app === 'NA' ? r.package : r.app;
    if (r.app !== 'NA') {
      const pkg = element('small', '');
      for (const part of r.package.split('.')) {
        if (pkg.hasChildNodes()) pkg.append('.', document.createElement('wbr'));
        pkg.append(part);
      }
      identity.append(pkg);
    }
  }
  tr.insertCell().textContent = r.uid;
  tr.insertCell().append(element('span', r.protocol, 'proto ' + r.protocol.toLowerCase()));
  const ip = element('button', r.ip, 'ip');
  ip.title = 'Copy IP address';
  ip.onclick = () => copy(r.ip);
  tr.insertCell().append(ip, element('small', '', 'hostname'));
  const network = tr.insertCell();
  network.className = 'network';
  network.append(element('span', r.network || 'NA'), element('small', r.asn, 'asn'));
  if (r.organization) network.title = r.organization;
  tr.insertCell().textContent = r.country;
  tr.insertCell().textContent = r.port;
  tr.insertCell().append(element('span', '', 'state'), element('small', '', 'last'));
  tr.insertCell().append(element('span', '', 'duration'), element('small', '', 'first'));
  return tr;
}

function filteredRows() {
  const query = byId('query').value.trim().toLowerCase();
  const protocol = byId('protocol').value;
  const family = byId('family').value;
  const recent = byId('recent').checked;
  return data.rows.filter(r => {
    if (selected && r.country !== selected) return false;
    if (!r.active && !recent) return false;
    if (protocol && protocol !== r.protocol) return false;
    if (family && (family === 'IPv6') !== r.ip.includes(':')) return false;
    return !query || searchFields.some(key => r[key]?.toLowerCase().includes(query));
  });
}

function duration(seconds) {
  if (seconds < 60) return seconds + 's';
  const minutes = Math.floor(seconds/60);
  if (minutes < 60) return minutes + 'm ' + seconds%60 + 's';
  return Math.floor(minutes/60) + 'h ' + minutes%60 + 'm';
}

function groupSockets(rows) {
  const groups = new Map();
  for (const r of rows) {
    // Keep distinct applications, states and historical observations separate.
    const key = JSON.stringify([r.uid, r.detail, r.protocol, r.ip, r.port, r.state, r.active]);
    if (!groups.has(key)) groups.set(key, {key, row: r, sockets: []});
    const group = groups.get(key);
    group.sockets.push(r);
    if (r.duration > group.row.duration) group.row = r;
  }
  return [...groups.values()];
}

function updateSockets(tr, r, sockets) {
  let details = tr.querySelector('.sockets');
  const multiple = sockets.length > 1;
  if (multiple) {
    if (!details) {
      details = element('details', '', 'sockets');
      details.open = data.demo && r.active && r.uid === data.rows[0].uid;
      details.append(element('summary', ''), element('small', ''));
      tr.cells[3].append(details);
    }
    details.firstChild.textContent = sockets.length + ' sockets';
    details.lastChild.textContent = sockets.map(s =>
      'Local ' + s.local_port + ' · ' + s.first_seen + (s.active ? '' : ' – ' + s.seen) +
      ' · ' + duration(s.duration)
    ).join('\n');
  } else details?.remove();
  tr.cells[6].title = multiple ? 'Expand sockets to see local ports' : 'Local port ' + r.local_port;
  tr.querySelector('.duration').textContent = duration(r.duration);
  tr.querySelector('.first').textContent = r.first_seen;
  tr.cells[8].title = multiple ? 'Longest observed socket. Expand for individual times.' : 'Observed duration and first seen';
  tr.querySelector('.last').textContent = r.active ? '' : r.seen;
}

function render() {
  if (!data) return;
  const rows = filteredRows();
  overview(rows);
  const groups = groupSockets(rows);
  if (sortKey) groups.sort((a,b) => direction * collator.compare(a.row[sortKey], b.row[sortKey]));
  const body = byId('rows');
  const keep = new Set();
  for (const {key, row: r, sockets} of groups) {
    const tr = elements.get(key) || makeRow(r);
    // The local icon can become available after this row first appeared.
    if (r.icon && tr.dataset.icon !== r.icon) {
      tr.dataset.icon = r.icon;
      const icon = new Image();
      icon.alt = '';
      icon.className = 'app-icon';
      icon.onerror = () => icon.remove();
      icon.src = r.icon;
      tr.querySelector('.app').prepend(icon);
    }
    tr.className = r.active ? '' : 'old';
    tr.querySelector('.hostname').textContent = (data.dns || data.demo) && r.hostname !== 'NA' ? r.hostname : '';
    const state = tr.querySelector('.state');
    state.textContent = r.state;
    state.classList.toggle('open', ['Established','Connected'].includes(r.state));
    updateSockets(tr, r, sockets);
    if (body.children[keep.size] !== tr) body.insertBefore(tr, body.children[keep.size] || null);
    elements.set(key, tr);
    keep.add(key);
  }
  for (const [key, tr] of elements) {
    if (!keep.has(key)) {
      tr.remove();
      elements.delete(key);
    }
  }
  byId('empty').hidden = !!rows.length || !byId('error').hidden;
  byId('count').textContent = rows.length;
}

function sortBy(key, order) {
  sortKey = key;
  direction = order;
  byId('sort').value = key;
  byId('order').disabled = !key;
  byId('order').textContent = order === 1 ? '↑' : '↓';
  byId('order').setAttribute('aria-label', order === 1 ? 'Sort descending' : 'Sort ascending');
  document.querySelector('th[aria-sort]')?.removeAttribute('aria-sort');
  if (key) {
    const header = document.querySelector('th[data-sort="' + key + '"]');
    header.setAttribute('aria-sort', order === 1 ? 'ascending' : 'descending');
  }
  render();
}

byId('sort').onchange = event => sortBy(event.target.value, 1);
byId('order').onclick = () => sortBy(sortKey, -direction);
for (const th of document.querySelectorAll('th[data-sort]')) {
  const key = th.dataset.sort;
  const label = th.firstChild.textContent;
  byId('sort').add(new Option(key === 'ip' ? 'Remote IP' : label, key));
  const button = element('button', '');
  th.firstChild.replaceWith(element('span', label));
  button.append(...th.childNodes);
  th.replaceChildren(button);
  button.onclick = () => sortBy(key, sortKey === key ? -direction : 1);
}

function statusLabel(text) {
  byId('status').textContent = text;
  byId('status').classList.toggle('live', text === 'Live');
}

async function poll() {
  const started = performance.now();
  let delay = 1000;
  const controller = new AbortController();
  request = controller;
  try {
    const response = await fetch('/snapshot', {headers: {'X-Monitor':'1'}, signal:controller.signal});
    if (!response.ok) throw new Error('Dashboard request failed');
    const next = await response.json();
    if (controller.signal.aborted) return;
    if (next.error) throw new Error(next.error);
    if (!data) byId('recent').checked = next.recent;
    data = next;
    recordTraffic(next.traffic);
    if (data.demo) {
      byId('dns').textContent = 'Simulated connections and traffic · No phone or DNS lookups.';
    } else {
      byId('dns').textContent = data.dns
        ? 'Reverse DNS on · Hostnames may differ from visited sites.'
        : 'Reverse DNS off · Restart without --no-dns to resolve public IPs.';
    }
    document.querySelector('.usb').hidden = !!data.demo;
    byId('model').textContent = data.model;
    byId('time').textContent = data.time;
    byId('pause').disabled = false;
    byId('error').hidden = true;
    statusLabel('Live');
    render();
    // Measure start to start so ADB and rendering time do not add to the interval.
    const interval = next.interval_ms ?? 1000;
    delay = Math.max(0, Math.ceil(interval - (performance.now() - started)));
  } catch (e) {
    if (controller.signal.aborted) return;
    recordTraffic(null);
    statusLabel('Offline');
    byId('error').hidden = false;
    byId('error').textContent = e.message + ' Retrying…';
    if (data) {
      data.rows = [];
      render();
    }
  } finally {
    if (!controller.signal.aborted) timer = setTimeout(poll, delay);
  }
}

byId('pause').onclick = () => {
  paused = !paused;
  byId('pause').querySelector('span').textContent = paused ? 'Resume' : 'Pause';
  byId('pause').classList.toggle('resume', paused);
  if (paused) {
    clearTimeout(timer);
    request.abort();
    statusLabel('Paused');
  } else {
    statusLabel('Connecting');
    poll();
  }
};
byId('clear-place').onclick = () => selectCountry('');
byId('reset').onclick = () => {
  for (const id of ['query', 'protocol', 'family']) byId(id).value = '';
  selectCountry('');
};
document.addEventListener('keydown', event => {
  if (event.key === '/' && !event.target.matches('input,select') && !event.ctrlKey && !event.metaKey) {
    event.preventDefault();
    byId('query').focus();
  }
});
for (const id of ['query', 'protocol', 'family', 'recent']) byId(id).oninput = render;
poll();
