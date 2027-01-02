// SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
// SPDX-License-Identifier: MIT

'use strict';
const sample = {
  app: 'Browser', package: 'org.browser', uid: '10001', detail: 'org.browser',
  protocol: 'TCP', ip: '192.0.2.1', port: '443', local_port: '45000',
  country: 'Germany', country_code: 'DE', hostname: 'server.example',
  network: 'Google', organization: 'Google LLC', asn: 'AS15169',
  state: 'Established', active: true, first_seen: '12:00:00', seen: '12:01:00', duration: 60
};
const snapshot = {
  model: 'Test', time: '12:01:00', dns: true, recent: false, interval_ms: 250,
  traffic: {
    time: 10,
    all: {available: true, down: 1250000, up: 3000, received: 625000, sent: 1500},
    wifi: {available: true, down: 1200000, up: 600, received: 600000, sent: 300},
    mobile: {available: true, down: 50000, up: 2400, received: 25000, sent: 1200}
  },
  rows: [
    sample,
    {...sample, local_port: '45001', first_seen: '12:00:58', duration: 2},
    {...sample, app: 'Chat', uid: '10002', ip: '2001:db8:1234:5678:9abc:def0:1234:5678', port: '53',
     network: 'AWS', organization: 'Amazon.com, Inc.', asn: 'AS16509',
     protocol: 'UDP', state: 'Connected', country: 'Canada', country_code: 'CA', duration: 8},
    {...sample, local_port: '45002', active: false, state: 'Last seen', duration: 1,
     network: '', organization: '', asn: ''}
  ]
};
// Polling starts before the load event. Drive its timers independently of Chrome's load time.
let now = 0, timerId = 0;
const pendingTimers = new Map();
performance.now = () => now;
window.setTimeout = (callback, delay) => {
  pendingTimers.set(++timerId, {callback, due: now + delay});
  return timerId;
};
window.clearTimeout = id => pendingTimers.delete(id);

let requests = 0;
window.fetch = async path => {
  if (path === '/snapshot') {
    requests++;
    now += 40; // Simulate time spent reading the phone within each 250 ms interval.
    return {ok: true, json: async () => snapshot};
  }
  if (innerWidth <= 1000) return {ok: false, status: 404};
  return {ok: true, json: async () => ({land: [], centers: {DE: [190, 30], CA: [75, 20]}})};
};

window.addEventListener('load', async () => {
  function check(condition, message) {
    if (!condition) {
      document.title = message;
      throw new Error(message);
    }
  }
  function input(id, value) {
    byId(id).value = value;
    byId(id).dispatchEvent(new Event('input'));
  }
  function barPixels(canvas) {
    return canvas.getContext('2d').getImageData(0, 0, canvas.width, 1).data;
  }
  function segments(canvas) {
    const pixels = barPixels(canvas);
    const result = [];
    for (let i = 0; i < pixels.length; i += 4) {
      if (!pixels[i + 3] || (i && pixels[i - 1])) continue;
      result.push('rgb(' + pixels.subarray(i, i + 3).join(', ') + ')');
    }
    return result;
  }
  const rows = byId('rows');
  const mobile = innerWidth <= 1000;
  const logo = document.querySelector('h1 img');
  check(logo.naturalWidth && document.querySelector('link[rel="icon"]')?.href === logo.src,
        'Tab icon matches the dashboard logo');
  check(byId('status').textContent === 'Live', 'Monitor should stay live');
  check(!document.querySelector('.usb').hidden, 'Phone dashboard identifies USB');
  check(document.querySelector('.locations h2').textContent.trim().startsWith('Countries'),
        'Countries heading');
  check(byId('scope').textContent === 'Active connections', 'Active connection heading');
  check(byId('down').textContent === '1.25 MB/s' && byId('up').textContent === '3.00 KB/s' &&
        byId('received').textContent === '625.00 KB' && byId('traffic-note').hidden, 'Combined traffic');
  const networkChoice = byId('interface');
  networkChoice.value = 'wifi';
  networkChoice.dispatchEvent(new Event('change'));
  check(byId('down').textContent === '1.20 MB/s' && byId('sent').textContent === '0.30 KB', 'Wi-Fi traffic');
  networkChoice.value = 'mobile';
  networkChoice.dispatchEvent(new Event('change'));
  check(byId('down').textContent === '50.00 KB/s' && byId('sent').textContent === '1.20 KB', 'Mobile traffic');
  check(byId('map-error').hidden !== mobile, 'Map fallback');
  check(byId('total').textContent === '3' && rows.children.length === 2, 'Socket count before grouping');
  const unlocated = ['Local / special', 'Multicast', 'Unknown', 'Unavailable'].map((country, i) =>
    ({...sample, uid: String(20000 + i), country, country_code: ''}));
  overview(unlocated);
  check(byId('total').textContent === '4' && byId('region-count').textContent === '0' &&
        byId('places').textContent === 'No matching countries' && !markers.length,
        'Unlocated sockets count as connections only');
  overview([...filteredRows(), ...unlocated]);
  check(byId('total').textContent === '7' && byId('region-count').textContent === '2' &&
        byId('places').children.length === 2, 'Country list excludes non-country groups');
  render();
  const bar = byId('meter');
  const tcp = getComputedStyle(document.querySelector('.split .tcp'), '::before').backgroundColor;
  const udp = getComputedStyle(document.querySelector('.split .udp'), '::before').backgroundColor;
  const down = getComputedStyle(document.querySelector('.down'), '::before').color;
  const up = getComputedStyle(document.querySelector('.up'), '::before').color;
  check(segments(bar).join() === [tcp, tcp, udp].join(), 'Protocol meter matches its legend');
  check(getComputedStyle(rows.querySelector('.proto.tcp'), '::before').backgroundColor === tcp,
        'TCP marker matches the active connections legend');
  check(getComputedStyle(rows.querySelector('.proto.udp'), '::before').backgroundColor === udp,
        'UDP marker matches the active connections legend');
  check(new Set([tcp, udp, down, up]).size === 4, 'Distinct protocol and traffic colors');
  if (!mobile) {
    const tip = byId('map-tip');
    const originalCenter = atlas.centers.CA;
    atlas.centers.CA = [354, 5]; // Exercise the top-right edge of the canvas.
    for (const country of ['Germany', 'Canada']) {
      highlight(country);
      const marker = markers.find(point => point.country === country);
      const label = tip.getBoundingClientRect(), map = world.getBoundingClientRect();
      const x = map.left + marker.x, y = map.top + marker.y;
      check(label.left >= map.left && label.right <= map.right &&
            label.top >= map.top && label.bottom <= map.bottom, 'Tooltip stays inside map');
      check(label.left <= x && x <= label.right &&
            Math.abs(Math.max(label.top - y, y - label.bottom) - 14) < 1,
            'Tooltip follows the highlighted country');
    }
    atlas.centers.CA = originalCenter;
    highlight('');
    check(tip.hidden, 'Tooltip hides after leaving a country');
    const bars = segments(byId('places').firstElementChild.querySelector('canvas'));
    check(bars.length === 3 && bars[0] === bars[1] && bars[1] !== bars[2], 'Top destination has two of three sockets');
    check(![tcp, udp, down, up].includes(bars[0]), 'Distinct destination color');
  }
  meter(bar, 8, 10, tcp, udp);
  check(segments(bar).join() === [...Array(8).fill(tcp), udp, udp].join(), 'Ten sockets draw ten segments');
  meter(bar, 750, 1000, tcp, udp);
  const pixels = barPixels(bar);
  const boundary = Math.floor(bar.width * 0.75);
  check(segments(bar).length === 1 && pixels[4 * (boundary - 1)] === pixels[0] &&
        pixels[4 * (boundary + 1)] !== pixels[0], 'Dense meter draws a continuous 75% TCP share');
  render();
  const ipv4 = byId('ipv4').getBoundingClientRect();
  const ipv6 = byId('ipv6').getBoundingClientRect();
  check(ipv6.top >= ipv4.bottom && ipv4.right === ipv6.right, 'IPv6 count sits below IPv4');
  const group = rows.querySelector('.sockets');
  group.querySelector('summary').click();
  check(group.open && group.innerText.includes('45000') && group.innerText.includes('45001'), 'Local ports');
  check(!rows.querySelector('.app-icon'), 'Pending icon leaves app text visible');
  sample.icon = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=';
  render();
  const icon = rows.querySelector('.app-icon');
  render();
  check(icon && rows.querySelector('.app-icon') === icon && rows.querySelectorAll('.app-icon').length === 1 &&
        group.open, 'Late icon appears once without collapsing socket details');
  check(rows.querySelector('.duration').textContent === '1m 0s', 'Longest duration');
  check(!!byId('sort').offsetWidth === mobile, 'Mobile sort visibility');
  byId('sort').value = 'duration';
  byId('sort').dispatchEvent(new Event('change'));
  check(rows.querySelector('.duration').textContent === '8s', 'Numeric duration sort');
  byId('order').click();
  check(rows.querySelector('.duration').textContent === '1m 0s' && group.open, 'Reverse sort preserves expansion');
  document.querySelector('th[data-sort=port] button').click();
  check(byId('sort').value === 'port' && rows.rows[0].cells[6].textContent === '53', 'Desktop sort sync');
  document.querySelector('th[data-sort=network] button').click();
  const network = rows.querySelector('.network');
  check(network.title === 'Amazon.com, Inc.' && network.querySelector('.asn').textContent === 'AS16509' &&
        network.offsetWidth > 0 && byId('sort').value === 'network', 'Network and ASN column');
  check(document.documentElement.scrollWidth <= innerWidth, 'No horizontal overflow');
  byId('places').firstElementChild.click();
  check(byId('total').textContent === '2' && byId('places').children.length === 1 &&
        rows.children.length === 1, 'Country selection filters sockets');
  byId('clear-place').click();
  for (const q of ['as16509', '16509', 'amazon.com', 'aws']) {
    input('query', q);
    check(byId('total').textContent === '1' && rows.querySelector('.asn').textContent === 'AS16509',
          'Network filter ' + q);
  }
  input('query', 'chat');
  check(byId('total').textContent === '1' && byId('tcp').textContent === '0' &&
        byId('ipv6').textContent === '1' && byId('region-count').textContent === '1', 'Filtered overview');
  if (!mobile) check(markers.length === 1 && markers[0].country === 'Canada', 'Filtered map');
  input('query', 'true');
  check(!rows.children.length && byId('total').textContent === '0', 'Exclude internal flags');
  check(byId('places').textContent === 'No matching countries', 'Empty country list');
  check(!segments(bar).length, 'No socket segments when filtered to zero');
  check(byId('up').textContent === '2.40 KB/s' && samples.length === 1, 'Socket filters leave traffic intact');
  input('query', '');
  input('family', 'IPv4');
  input('protocol', 'TCP');
  byId('recent').click();
  check(byId('scope').textContent === 'Connections in 60s', 'Recent connection heading');
  check(byId('total').textContent === '3' && rows.children.length === 2 && rows.querySelector('.old'),
        'Recent sockets remain separate');
  check(rows.querySelector('.old .network').textContent === 'NA', 'Missing network displays NA');
  input('query', '45001');
  check(byId('count').textContent === '1' && !rows.querySelector('.sockets') &&
        rows.querySelector('.duration').textContent === '2s',
        'Filter individual ports before grouping');
  recordTraffic(snapshot.traffic);
  check(samples.length === 1, 'Ignore a cached sample');
  for (const time of [70, 70.25]) recordTraffic({...snapshot.traffic, time});
  check(samples.length === 2 && samples[0].time === 70, 'Only retain the last minute');
  networkChoice.value = 'all';
  networkChoice.dispatchEvent(new Event('change'));
  check(samples.length === 2 && byId('up').textContent === '3.00 KB/s', 'Keep history on network change');
  recordTraffic({time: 71});
  check(!byId('traffic-note').hidden && byId('down').textContent === 'NA', 'Missing counters');
  recordTraffic(null);
  check(!samples.length && byId('sent').textContent === 'NA', 'Disconnect clears traffic');
  check(requests === 1, 'Expected one initial snapshot');
  Object.assign(snapshot, {demo: true, model: 'Demo mode', dns: false});
  for (const expected of [250, 500]) {
    check(pendingTimers.size === 1, 'Expected one pending refresh');
    const [id, {callback, due}] = pendingTimers.entries().next().value;
    check(due === expected, 'Expected refresh at ' + expected + ' ms, got ' + due);
    pendingTimers.delete(id);
    now = due;
    await callback();
  }
  check(requests === 3 && pendingTimers.size === 1, 'Expected two refreshes and a queued third');
  check(byId('model').textContent === 'Demo mode' && document.querySelector('.usb').hidden &&
        byId('dns').textContent.includes('Simulated'), 'Demo identifies simulated data without USB');
  byId('reset').click();
  input('query', 'chat');
  check(rows.querySelector('.app-icon.initial')?.textContent === 'C', 'Demo shows an initial for uncached Chat');
  input('query', 'browser');
  check(rows.querySelector('.hostname').textContent === 'server.example', 'Demo shows sample hostnames');
  const demoGroup = rows.querySelector('.sockets');
  check(demoGroup.open, 'First demo group starts expanded');
  demoGroup.open = false;
  render();
  check(!rows.querySelector('.sockets').open, 'Refresh respects manually collapsed demo sockets');
  byId('pause').click();
  check(!pendingTimers.size && byId('status').textContent === 'Paused', 'Pause must cancel the next refresh');
  document.title = 'Tests passed';
});
