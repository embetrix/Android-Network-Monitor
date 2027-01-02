# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

"""Serve the local dashboard and share samples across browser tabs."""

from __future__ import annotations

import json
import sys
import threading
import time
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files

from .adb import READ_ERRORS
from .app_catalogs import DashboardIcons
from .demo import FATBIT
from .monitor import DEFAULT_INTERVAL, Monitor

DEFAULT_WEB_PORT = 8765


def serve(
    monitor: Monitor, port: int, recent: bool, interval: float = DEFAULT_INTERVAL, auto_icons: bool = True
) -> None:
    """Bind the dashboard to loopback and sample only on browser requests."""
    # Only serve the dashboard assets. Never expose the working directory.
    assets = {}
    web = files(__package__) / 'web'
    for filename, mime in [
        ('index.html', 'text/html'),
        ('style.css', 'text/css'),
        ('monitor.js', 'text/javascript'),
        ('icon.svg', 'image/svg+xml'),
    ]:
        assets['/' if filename == 'index.html' else '/' + filename] = (mime, (web / filename).read_bytes())
    if monitor.demo:
        try:
            assets[f'/icons/{FATBIT}.png'] = ('image/png', (web / 'fatbit.png').read_bytes())
        except OSError as exc:
            print(f'Fatbit icon unavailable: {exc}', file=sys.stderr)
    try:
        assets['/world.json'] = ('application/json', (web / 'world.json').read_bytes())
    except OSError as exc:
        print(f'Map unavailable: {exc}', file=sys.stderr)
    lock = threading.Lock()
    cached = None
    expires = 0

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_GET(self) -> None:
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
                                url = f'/icons/{row["package"]}.png'
                                if url not in assets:
                                    png = icons.get(row['package'])
                                    if png:
                                        assets[url] = ('image/png', png)
                                if url in assets:
                                    row['icon'] = url
                        except READ_ERRORS:
                            expires = time.monotonic() + 1
                            message = (
                                'Demo data unavailable.'
                                if monitor.demo
                                else 'USB unavailable. Check the cable and ADB authorization.'
                            )
                            data = {'error': message}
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
            self.send_header(
                'Content-Security-Policy',
                "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'",
            )
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    with (
        closing(DashboardIcons(auto_icons)) as icons,
        ThreadingHTTPServer(('127.0.0.1', port), Handler) as server,
    ):
        host = f'127.0.0.1:{server.server_port}'
        if auto_icons:
            print(
                'Missing app icons load from Google on demand. Use --no-icon-downloads for cached icons only.'
            )
        print(f'Open http://{host}/   •   Press Ctrl+C to stop the server.', flush=True)
        server.serve_forever()
