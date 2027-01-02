# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

"""Set CHROME_BIN to a Chrome or Chromium executable for offline dashboard tests."""

import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from http.client import HTTPConnection
from importlib.resources import files
from pathlib import Path
from unittest.mock import Mock, patch

from android_network_monitor import cli, server
from android_network_monitor.demo import FATBIT, DemoPhone
from android_network_monitor.monitor import Monitor

CHROME = os.environ.get('CHROME_BIN')
TESTS = Path(__file__).resolve().parent
WEB = files('android_network_monitor') / 'web'


class DashboardServerTests(unittest.TestCase):
    def request(self, http, path):
        # Queue a loopback request, then let the real handler serve it.
        with closing(HTTPConnection(*http.server_address, timeout=10)) as client:
            client.request('GET', path, headers={'X-Monitor': '1'})
            http.handle_request()
            with client.getresponse() as response:
                self.assertEqual(response.status, 200)
                return response.read()

    def test_installed_demo_serves_bundled_icon_without_cache(self):
        def check_dashboard(http):
            self.assertIn(b'Android Network Monitor', self.request(http, '/'))
            snapshot = json.loads(self.request(http, '/snapshot'))
            self.assertTrue(snapshot['demo'])
            first = snapshot['rows'][0]
            self.assertEqual(first['package'], FATBIT)
            self.assertEqual(first.get('icon'), f'/icons/{FATBIT}.png')
            icon = self.request(http, first['icon'])
            self.assertTrue(icon.startswith(b'\x89PNG\r\n\x1a\n'))
            self.assertEqual(icon, (WEB / 'fatbit.png').read_bytes())

        with (
            patch.object(cli, 'DEFAULT_WEB_PORT', 0),
            patch('android_network_monitor.app_catalogs.local_icons', return_value=[]),
            patch.object(server.ThreadingHTTPServer, 'serve_forever', check_dashboard),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(cli.main(['--demo']), 0)

    def test_snapshot_error_matches_data_source(self):
        for phone, expected in [(DemoPhone(), 'Demo'), (Mock(), 'USB')]:

            def check_error(http):
                result = json.loads(self.request(http, '/snapshot'))
                self.assertIn(expected, result['error'])

            with (
                self.subTest(source=expected),
                patch.object(phone, 'poll', side_effect=OSError),
                patch.object(server.ThreadingHTTPServer, 'serve_forever', check_error),
                redirect_stdout(io.StringIO()),
            ):
                server.serve(Monitor(phone, dns=False), 0, False, auto_icons=False)


@unittest.skipUnless(CHROME, 'set CHROME_BIN to run the browser tests')
class DashboardTests(unittest.TestCase):
    def check_dashboard(self, width):
        # Load the dashboard with local HTTP fixtures and a controlled polling clock.
        html = (WEB / 'index.html').read_text(encoding='utf-8')
        html = html.replace('href="/style.css"', f'href="{WEB.as_uri()}/style.css"')
        html = html.replace('"/icon.svg"', f'"{WEB.as_uri()}/icon.svg"')
        html = html.replace(
            '<script defer src="/monitor.js">',
            f'<script src="{TESTS.as_uri()}/dashboard.js"></script>'
            f'<script defer src="{WEB.as_uri()}/monitor.js">',
        )
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / 'dashboard.html'
            page.write_text(html, encoding='utf-8')
            result = subprocess.run(
                [
                    CHROME,
                    '--headless',
                    '--disable-background-networking',
                    '--no-first-run',
                    f'--user-data-dir={tmp}/profile',
                    f'--window-size={width},850',
                    '--dump-dom',
                    page.as_uri(),
                ],
                capture_output=True,
                timeout=20,
                text=True,
                check=True,
            )
        title = result.stdout.partition('<title>')[2].partition('</title>')[0]
        self.assertEqual(title, 'Tests passed', result.stderr)

    def test_mobile(self):
        self.check_dashboard(390)

    def test_desktop(self):
        self.check_dashboard(1280)
