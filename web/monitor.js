// SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
// SPDX-License-Identifier: MIT

'use strict';
const byId = id => document.getElementById(id);
let data, paused = false, timer, request, copied;
const elements = new Map();

function element(tag, text, css) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (css) node.className = css;
  return node;
}

async function copy(ip) {
  try {
    await navigator.clipboard.writeText(ip);
    byId('hint').textContent = 'IP copied';
  } catch {
    byId('hint').textContent = 'Select the IP and copy it manually';
  }
  clearTimeout(copied);
  copied = setTimeout(() => byId('hint').textContent = 'Click an IP address to copy it', 2200);
}

function makeRow(r) {
  const tr = document.createElement('tr');
  const app = tr.insertCell();
  if (r.app === 'Shared UID') {
    const details = document.createElement('details');
    details.append(element('summary', r.app + ' · ' + r.package), element('small', r.detail));
    app.append(details);
  } else {
    app.textContent = r.app === '—' ? r.package : r.app;
    if (r.app !== '—') app.append(element('small', r.package));
  }
  tr.insertCell().textContent = r.uid;
  tr.insertCell().append(element('span', r.protocol, 'badge ' + r.protocol.toLowerCase()));
  const ip = element('button', r.ip, 'ip');
  ip.title = 'Copy IP address';
  ip.onclick = () => copy(r.ip);
  tr.insertCell().append(ip, element('small', '', 'hostname'));
  tr.insertCell().textContent = r.country;
  tr.insertCell().textContent = r.port;
  tr.insertCell();
  tr.insertCell();
  return tr;
}

function render() {
  if (!data) return;
  const query = byId('query').value.trim().toLowerCase();
  const protocol = byId('protocol').value;
  const family = byId('family').value;
  const active = data.rows.filter(r => r.active);
  byId('total').textContent = active.length;
  byId('tcp').textContent = active.filter(r => r.protocol === 'TCP').length;
  byId('udp').textContent = active.filter(r => r.protocol === 'UDP').length;
  byId('ipv4').textContent = active.filter(r => !r.ip.includes(':')).length;
  byId('ipv6').textContent = active.filter(r => r.ip.includes(':')).length;
  const body = byId('rows');
  const keep = new Set();
  for (const r of data.rows) {
    if (!r.active && !byId('recent').checked) continue;
    if (protocol && protocol !== r.protocol) continue;
    if (family && (family === 'IPv6') !== r.ip.includes(':')) continue;
    if (query && !Object.values(r).join(' ').toLowerCase().includes(query)) continue;
    let key = JSON.stringify([r.uid, r.detail, r.protocol, r.ip, r.port]);
    while (keep.has(key)) key += '+';
    const tr = elements.get(key) || makeRow(r);
    tr.className = r.active ? '' : 'old';
    tr.querySelector('.hostname').textContent = data.dns ? r.hostname : '';
    tr.cells[6].textContent = r.state;
    tr.cells[7].textContent = r.seen;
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
  if (!keep.size) {
    const cell = body.insertRow().insertCell();
    cell.colSpan = 8;
    cell.className = 'empty';
    cell.textContent = 'No matching connections';
    elements.set('empty', cell.parentNode);
  }
  byId('count').textContent = keep.size + (keep.size === 1 ? ' connection shown' : ' connections shown');
}

function statusLabel(text) {
  byId('status').textContent = text;
  byId('status').classList.toggle('live', text === 'Live');
}

async function poll() {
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
    byId('dns').textContent = data.dns
      ? 'Reverse DNS is on. A server hostname may differ from the requested website.'
      : 'Reverse DNS is off. Restart without --no-dns to resolve public IPs using your system DNS resolver.';
    byId('model').textContent = data.model;
    byId('time').textContent = data.time;
    byId('pause').disabled = false;
    byId('error').hidden = true;
    statusLabel('Live');
    render();
  } catch (e) {
    if (controller.signal.aborted) return;
    statusLabel('Offline');
    byId('error').hidden = false;
    byId('error').textContent = e.message + ' Retrying…';
    if (data) {
      data.rows = [];
      render();
    }
  } finally {
    if (!controller.signal.aborted) timer = setTimeout(poll, 1000);
  }
}

byId('pause').onclick = () => {
  paused = !paused;
  byId('pause').textContent = paused ? 'Resume' : 'Pause';
  if (paused) {
    clearTimeout(timer);
    request.abort();
    statusLabel('Paused');
  } else {
    statusLabel('Connecting');
    poll();
  }
};
for (const id of ['query', 'protocol', 'family', 'recent']) byId(id).oninput = render;
poll();
