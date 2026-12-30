# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

"""Set CHROME_BIN to a Chrome or Chromium executable for offline dashboard tests."""

import os
import subprocess
import tempfile
import unittest
from importlib.resources import files
from pathlib import Path

CHROME = os.environ.get('CHROME_BIN')
TESTS = Path(__file__).resolve().parent
WEB = files('android_network_monitor') / 'web'


@unittest.skipUnless(CHROME, 'set CHROME_BIN to run the browser tests')
class DashboardTests(unittest.TestCase):
    def check_dashboard(self, width):
        # Load the actual dashboard locally, substituting only its two HTTP responses.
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
                    '--virtual-time-budget=2000',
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
