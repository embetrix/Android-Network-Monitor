#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

"""Android Network Monitor reads socket tables over USB using ADB."""
import argparse
import collections
from contextlib import closing
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import math
from pathlib import Path
import re
import time
import sys
import threading
import textwrap

from adbutils import AdbClient, AdbError

from app_catalogs import DashboardIcons, load_names, update_apps, update_icons
from destinations import COUNTRY_NAMES, Resolver, classify, country_label, network_info
from traffic import Traffic, parse_counters, traffic_line

STATES = {1:'Established', 2:'SYN sent', 3:'SYN received', 4:'FIN wait 1',
          5:'FIN wait 2', 6:'Time wait', 7:'Closed', 8:'Close wait',
          9:'Last ACK', 10:'Listening', 11:'Closing', 12:'SYN received'}
TABLES = ('tcp', 'tcp6', 'udp', 'udp6')
SOCKET_COMMAND = 'cat ' + ' '.join('/proc/net/' + name for name in TABLES)
# A missing or restricted /proc/net/dev must not interrupt socket monitoring.
COUNTER_MARK = '__ANM_COUNTERS__'
COMMAND = f'{SOCKET_COMMAND} && echo {COUNTER_MARK} && {{ cat /proc/net/dev 2>/dev/null || :; }}'
# One newline requests one complete sample. Waiting for input keeps a paused
# dashboard idle and prevents a slow client from accumulating old samples.
END_SAMPLE = b'__ANM_END__'
POLL_COMMAND = f'while read -r tick; do {COMMAND} && echo {END_SAMPLE.decode()} || exit 1; done'
WINDOW = 60
ADB_TIMEOUT = 6
DEFAULT_WEB_PORT = 8765
DEFAULT_INTERVAL = 0.25
SEARCH_FIELDS = ('app', 'package', 'detail', 'uid', 'protocol', 'ip', 'port',
                 'local_port', 'hostname', 'network', 'organization', 'asn', 'country', 'country_code', 'state')

def package_index(output):
    packages = collections.defaultdict(set)
    for package, uids in re.findall(r'package:([A-Za-z0-9._]+) uid:(\d+(?:,\d+)*)', output):
        for uid in uids.split(','):
            packages[uid].add(package)
    return {uid: tuple(sorted(group)) for uid, group in packages.items()}

def describe(packages, names):
    """Keep ambiguous attribution explicit, including in the searchable details."""
    if not packages:
        return 'Unmapped UID', 'NA', 'Android returned no package for this UID.'
    if len(packages) == 1:
        package = packages[0]
        name = names.get(package, 'NA')
        return name, package, package if name == 'NA' else f'{name}  ·  {package}'
    choices = [f'{names[p]}  ·  {p}' if p in names else p for p in packages]
    return 'Shared UID', f'{len(packages)} possible packages', '\n'.join(choices)

def endpoint(value):
    addr, port = value.split(':')
    # procfs prints each 32-bit word in the phone's native byte order.
    ip = ipaddress.ip_address(b''.join(bytes.fromhex(addr[i:i+8])[::-1]
                                      for i in range(0, len(addr), 8)))
    return getattr(ip, 'ipv4_mapped', None) or ip, int(port, 16)

def parse(data):
    # A single cat emits one header per file, including for empty tables.
    headers = 0
    rows = {}
    for line in data.splitlines():
        fields = line.split()
        if 'local_address' in fields:
            headers += 1
            if headers > len(TABLES):
                raise RuntimeError('Unexpected extra socket table')
            proto = TABLES[headers - 1][:3].upper()
            continue
        if not headers or len(fields) < 10:
            continue
        ip, port = endpoint(fields[2])
        state = int(fields[3], 16)
        if not port or ip.is_unspecified or ip.is_loopback or state in (6, 7, 10):
            continue
        key = (fields[7], proto, str(ip), port, fields[1], fields[9])
        rows[key] = 'Connected' if proto == 'UDP' else STATES.get(state, fields[3])
    if headers != len(TABLES):
        raise RuntimeError('Cannot read all four socket tables')
    return rows

READ_ERRORS = (AdbError, EOFError, RuntimeError, OSError, ValueError)


class Phone:
    def __init__(self, persistent=True):
        client = AdbClient(host='127.0.0.1', port=5037, socket_timeout=ADB_TIMEOUT)
        # Ask the server to select exactly one USB transport, like adb -d.
        # Pin its serial across polls, even if a different device is plugged in.
        with client.make_connection() as connection:
            connection.send_command('host-usb:get-serialno')
            connection.check_okay()
            self.serial = connection.read_string_block().strip()
        if not self.serial or self.serial == 'unknown':
            raise RuntimeError('No USB serial available. Connect and authorize one Android device.')
        self.device = client.device(serial=self.serial)
        self.model = self.shell('getprop ro.product.model')
        self.command = COMMAND if persistent else SOCKET_COMMAND
        self.persistent = persistent
        self.stream = None
        self.apps = {}
        self.refresh = 0

    def shell(self, command):
        result = self.device.shell2(command, timeout=ADB_TIMEOUT, v2=True)
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or f'Android shell exited with status {result.returncode}')
        # Older devices only populate the combined output field.
        return (result.stdout or result.output).strip()

    def close(self):
        if self.stream is not None:
            self.stream.close()
            self.stream = None

    def stream_sample(self):
        if self.stream is None:
            self.stream = self.device.shell(POLL_COMMAND, stream=True)
            self.stream.conn.settimeout(ADB_TIMEOUT)
        sock = self.stream.conn
        sock.sendall(b'\n')
        lines = []
        with sock.makefile('rb') as reader:
            for line in reader:
                if line.endswith(b'\n') and line.rstrip(b'\r\n') == END_SAMPLE:
                    return b''.join(lines).decode('ascii')
                lines.append(line)
        raise EOFError('ADB shell closed before completing the socket tables')

    def parse_sample(self, frame):
        tables, _, counters = frame.partition(COUNTER_MARK)
        return self.apps, parse(tables), parse_counters(counters)

    def poll(self):
        opening = False
        try:
            if time.monotonic() >= self.refresh:
                self.apps = package_index(self.shell('pm list packages -U'))
                self.refresh = time.monotonic() + 60
            if not self.persistent:
                return self.parse_sample(self.shell(self.command))
            opening = self.stream is None
            return self.parse_sample(self.stream_sample())
        except READ_ERRORS:
            self.close()
            if not opening:
                raise
            # Only disable streaming if a fresh one-shot read succeeds.
            # A disconnected device should try streaming again on reconnect.
            sample = self.parse_sample(self.shell(self.command))
            self.persistent = False
            return sample


@dataclass
class Observation:
    start: float
    first_seen: str
    last: float
    seen: str
    packages: tuple


class Monitor:
    def __init__(self, phone, query='', dns=True, interval=DEFAULT_INTERVAL):
        self.phone = phone
        self.names = load_names()
        self.query = query.strip().casefold()
        self.history = {}
        self.traffic = Traffic(interval)
        self.resolver = Resolver() if dns else None

    def snapshot(self, wait=False):
        try:
            apps, sockets, counters = self.phone.poll()
        except READ_ERRORS:
            self.traffic.reset_baseline()
            self.history.clear()
            raise
        now = time.monotonic()
        traffic = self.traffic.update(counters, now)
        stamp = time.strftime('%H:%M:%S')
        for key, obs in list(self.history.items()):
            if now - obs.last > WINDOW:
                del self.history[key]
        for key in sockets:
            packages = apps.get(key[0], ())
            if key not in self.history:
                self.history[key] = Observation(now, stamp, now, stamp, packages)
            else:
                obs = self.history[key]
                obs.last, obs.seen, obs.packages = now, stamp, packages
        hosts = {}
        if self.resolver:
            hosts = self.resolver.lookup({key[2] for key in self.history}, wait)
        rows = []
        for key, obs in self.history.items():
            uid, proto, ip, port, local, _ = key
            local_hex = local.partition(':')[2]
            name, package, detail = describe(obs.packages, self.names)
            code, _ = classify(ip)
            asn, organization, network = network_info(ip)
            row = dict(app=name, package=package, uid=uid, protocol=proto, ip=ip,
                       asn=asn, organization=organization, network=network,
                       country=country_label(code), country_code=code if len(code) == 2 else '',
                       hostname=hosts.get(ip, 'DNS off'),
                       port=str(port), local_port=str(int(local_hex, 16)) if local_hex else 'NA',
                       state=sockets.get(key, 'Last seen'), seen=obs.seen,
                       first_seen=obs.first_seen, duration=int(obs.last - obs.start),
                       detail=detail, active=key in sockets)
            if not self.query or any(self.query in row[field].casefold() for field in SEARCH_FIELDS):
                rows.append(row)
        rows.sort(key=lambda r: (not r['active'], r['app'], r['package'], r['ip'], r['port']))
        return dict(model=self.phone.model, time=stamp, rows=rows, dns=self.resolver is not None,
                    traffic=traffic)


def text_lines(data, recent, width):
    rows = []
    for r in data['rows']:
        if not recent and not r['active']:
            continue
        minutes, seconds = divmod(r['duration'], 60)
        duration = f'{minutes//60}:{minutes%60:02}:{seconds:02}'
        state = r['state'] if r['active'] else f"Last seen {r['seen']}"
        code = r['country_code']
        country = COUNTRY_NAMES.get(code, 'Unknown') if code else r['country']
        network = r['organization'] or r['network']
        if r['network'] not in network:
            network = f"{r['network']} ({network})"
        rows.append(dict(r, duration=duration, state=state, country=country,
                         network=network or 'NA', asn=r['asn'] or 'NA'))
    if not rows:
        return ['No matching connections.']
    columns = [('app', 'APP'), ('package', 'PACKAGE'), ('uid', 'UID'), ('protocol', 'NET'),
               ('local_port', 'LOCAL PORT'), ('ip', 'REMOTE IP'), ('port', 'PORT'),
               ('hostname', 'HOSTNAME (PTR)'), ('network', 'NETWORK'), ('asn', 'ASN'),
               ('country', 'COUNTRY'), ('state', 'STATE'),
               ('first_seen', 'FIRST SEEN'), ('duration', 'DURATION')]
    widths = {k: max(len(title), *(len(r[k]) for r in rows)) for k, title in columns}
    lines = []
    if sum(widths.values()) + 2 * (len(columns)-1) <= width:
        def line(row):
            return '  '.join(row[k].ljust(widths[k]) for k, _ in columns)
        lines.append(line(dict(columns)))
        lines.extend(line(row) for row in rows)
    else:
        for r in rows:
            templates = ['{app}  {package}  UID {uid}',
                         '  {protocol}  local {local_port}  →  {ip}  port {port}',
                         '  {state}  |  First seen {first_seen}  |  Duration {duration}',
                         '  {country}  |  {hostname}']
            if r['network'] != 'NA':
                templates.append('  {network}  |  {asn}' if r['asn'] != 'NA' else '  Network: {network}')
            for template in templates:
                lines.extend(textwrap.wrap(template.format(**r), max(8, width), subsequent_indent='    '))
    shared = {r['uid']: r['detail'] for r in rows if r['app'] == 'Shared UID'}
    for uid, detail in shared.items():
        lines.append(f'Possible packages for UID {uid}')
        lines.extend('  ' + name for name in detail.splitlines())
    return lines


def heading(data):
    count = sum(r['active'] for r in data['rows'])
    dns = 'PTR on' if data['dns'] else 'PTR off'
    return f"{data['model']}  |  {count} current  |  {data['time']}  |  {dns}  |  IP data by DB-IP.com"


def terminal(monitor, recent, interval=DEFAULT_INTERVAL):
    import curses

    def draw(screen):
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        offset, deadline = 0, 0
        paused, history = False, recent
        data, error = None, ''
        while True:
            if not paused and time.monotonic() >= deadline:
                start = time.monotonic()
                try:
                    data, error = monitor.snapshot(), ''
                except READ_ERRORS as exc:
                    data, error = None, str(exc)
                deadline = start + (2 if error else interval)
            h, w = screen.getmaxyx()
            screen.erase()
            def put(y, line, style=0):
                if 0 <= y < h and w > 1:
                    try:
                        screen.addnstr(y, 0, line, w-1, style)
                    except curses.error:
                        pass
            title = heading(data) if data else 'USB unavailable. Retrying…'
            put(0, title + ('  [PAUSED]' if paused else ''), curses.A_REVERSE | curses.A_BOLD)
            if data:
                put(1, traffic_line(data['traffic']))
            lines = text_lines(data, history, w-1) if data else error.splitlines()
            page = max(1, h-3)
            offset = min(max(0, offset), max(0, len(lines)-page))
            for i, line in enumerate(lines[offset:offset+page]):
                put(i+2, line, curses.A_DIM if 'Last seen' in line else 0)
            put(h-1, 'q quit   space pause/resume   ↑↓ scroll   r recent ' +
                ('on' if history else 'off') + f'   {offset+1}–{min(offset+page,len(lines))}/{len(lines)}',
                curses.A_REVERSE)
            remaining = deadline - time.monotonic()
            screen.timeout(200 if paused else max(1, math.ceil(1000 * min(remaining, 0.2))))
            key = screen.getch()
            if key in (ord('q'), ord('Q'), 27):
                return
            if key == ord(' '):
                paused = not paused
            elif key == ord('r'):
                history = not history
            elif key in (curses.KEY_DOWN, curses.KEY_UP, curses.KEY_NPAGE, curses.KEY_PPAGE):
                offset += {curses.KEY_DOWN: 1, curses.KEY_UP: -1,
                           curses.KEY_NPAGE: page, curses.KEY_PPAGE: -page}[key]
            elif key == curses.KEY_HOME:
                offset = 0
    curses.wrapper(draw)


def serve(monitor, port, recent, interval=DEFAULT_INTERVAL, auto_icons=True):
    # Only serve the dashboard assets. Never expose the working directory.
    assets = {}
    web = Path(__file__).parent / 'web'
    for filename, mime in [('index.html', 'text/html'), ('style.css', 'text/css'),
                           ('monitor.js', 'text/javascript'), ('icon.svg', 'image/svg+xml')]:
        assets['/' if filename == 'index.html' else '/'+filename] = (mime, (web / filename).read_bytes())
    try:
        assets['/world.json'] = ('application/json', (web / 'world.json').read_bytes())
    except OSError as exc:
        print(f'Map unavailable: {exc}', file=sys.stderr)
    lock = threading.Lock()
    cached = None
    expires = 0

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            nonlocal cached, expires
            if self.headers.get('Host') != host or self.headers.get('Sec-Fetch-Site') == 'cross-site':
                self.send_error(403)
                return
            if self.path == '/snapshot':
                if self.headers.get('X-Monitor') != '1':
                    self.send_error(403)
                    return
                with lock:
                    if time.monotonic() >= expires:
                        # Share reads across tabs, allowing for browser timer jitter.
                        expires = time.monotonic() + 0.9 * interval
                        try:
                            data = monitor.snapshot()
                            data['recent'] = recent
                            data['interval_ms'] = round(interval * 1000)
                            for row in data['rows']:
                                url = f"/icons/{row['package']}.png"
                                if url not in assets:
                                    png = icons.get(row['package'])
                                    if png:
                                        assets[url] = ('image/png', png)
                                if url in assets:
                                    row['icon'] = url
                        except READ_ERRORS:
                            expires = time.monotonic() + 1
                            data = {'error': 'USB unavailable. Check the cable and ADB authorization.'}
                        cached = json.dumps(data).encode()
                    mime, body = 'application/json', cached
            elif self.path in assets:
                mime, body = assets[self.path]
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type', mime if mime == 'image/png' else mime + '; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Security-Policy',
                             "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'")
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    with closing(DashboardIcons(auto_icons)) as icons, ThreadingHTTPServer(('127.0.0.1', port), Handler) as server:
        host = f'127.0.0.1:{server.server_port}'
        if auto_icons:
            print('Missing app icons load from Google on demand. Use --no-icon-downloads for cached icons only.')
        print(f'Open http://{host}/   •   Press Ctrl+C to stop the server.', flush=True)
        server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    parser.set_defaults(mode='web')
    mode.add_argument('--update-apps', dest='mode', action='store_const', const='update-apps',
                      help='refresh local app labels from F-Droid and Wikidata, then exit')
    mode.add_argument('--update-icons', dest='mode', action='store_const', const='update-icons',
                      help='cache public app icons for the local web dashboard, then exit')
    mode.add_argument('--web', dest='mode', action='store_const', const='web',
                      help='serve the local browser dashboard (default)')
    mode.add_argument('--terminal', dest='mode', action='store_const', const='terminal',
                      help='monitor connections in the terminal')
    mode.add_argument('--once', dest='mode', action='store_const', const='once',
                      help='print one plain-text sample and exit')
    parser.add_argument('-p', '--port', type=int, metavar='PORT',
                        help=f'local dashboard port (default: {DEFAULT_WEB_PORT})')
    parser.add_argument('--interval', type=float, metavar='SECONDS', default=DEFAULT_INTERVAL,
                        help=f'target time between live samples (default: {DEFAULT_INTERVAL} seconds)')
    parser.add_argument('--filter', default='', metavar='TEXT', help='match app, package, UID, network, ASN or socket fields')
    parser.add_argument('--recent', action='store_true', help='include recently observed sockets for 60 seconds')
    parser.add_argument('--dns', action=argparse.BooleanOptionalAction, default=True,
                        help='resolve public destination IPs via system DNS (default: on)')
    parser.add_argument('--no-icon-downloads', action='store_true',
                        help='show only cached icons in the dashboard')
    args = parser.parse_args()
    if args.no_icon_downloads and args.mode == 'update-icons':
        parser.error('--no-icon-downloads conflicts with --update-icons')
    if args.port is not None and args.mode != 'web':
        parser.error('--port is only available in web mode')
    if args.port is not None and not 1 <= args.port <= 65535:
        parser.error('--port must be between 1 and 65535')
    if not 1 <= args.interval * 1000 <= 2**31 - 1:
        parser.error('--interval must be between 0.001 and 2147483.647 seconds')
    try:
        if args.mode == 'update-apps':
            return update_apps()
        if args.mode == 'update-icons':
            return update_icons()
        once = args.mode == 'once' or (args.mode == 'terminal' and
                                      not (sys.stdout.isatty() and sys.stdin.isatty()))
        with closing(Phone(persistent=not once)) as phone:
            monitor = Monitor(phone, args.filter, args.dns, args.interval)
            if once:
                data = monitor.snapshot(wait=True)
                print(heading(data), *text_lines(data, args.recent, float('inf')), sep='\n')
            elif args.mode == 'web':
                serve(monitor, args.port or DEFAULT_WEB_PORT, args.recent, args.interval,
                      auto_icons=not args.no_icon_downloads)
            else:
                terminal(monitor, args.recent, args.interval)
    except KeyboardInterrupt:
        return
    except READ_ERRORS as exc:
        parser.exit(1, f'Monitor error: {exc}\n')


if __name__ == '__main__':
    sys.exit(main())
