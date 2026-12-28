# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

import base64
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import android_network_monitor as monitor
import app_catalogs as catalogs


class CatalogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        root = patch.object(catalogs, 'ROOT', self.root)
        root.start()
        self.addCleanup(root.stop)
        self.log = io.StringIO()

    def update(self):
        with contextlib.redirect_stdout(self.log), contextlib.redirect_stderr(self.log):
            return catalogs.update_apps()

    def test_command_does_not_access_phone(self):
        with patch('sys.argv', ['monitor', '--update-apps']), patch.object(monitor, 'Phone') as phone, \
                patch.object(monitor, 'update_apps', return_value=1) as update:
            self.assertEqual(monitor.main(), 1)
            update.assert_called_once_with()
            phone.assert_not_called()

    @patch.object(catalogs, 'download')
    def test_icon_cache_and_fallback(self, download):
        png = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')
        data = self.root / 'data'
        data.mkdir()
        sources = {'org.app': 'https://play-lh.googleusercontent.com/icon',
                   '../outside': 'https://www.gstatic.com/invalid',
                   'org.blocked': 'https://example.org/invalid'}
        (data / 'icon_sources.json').write_text(json.dumps(sources))
        self.assertEqual(dict(catalogs.local_icons()), {})
        download.side_effect = [png, b'invalid format']
        with contextlib.redirect_stdout(self.log), contextlib.redirect_stderr(self.log), \
                patch('sys.argv', ['monitor', '--update-icons']), patch.object(monitor, 'Phone') as phone:
            self.assertEqual(monitor.main(), 0)
            self.assertEqual(monitor.main(), 1)
            phone.assert_not_called()
        (data / 'icons' / 'broken.png').write_bytes(b'bad data')
        self.assertEqual(download.call_count, 2)
        self.assertEqual(dict(catalogs.local_icons()), {'org.app': png})

    @patch.object(catalogs, 'download')
    def test_parsing_and_priority(self, download):
        manual = self.root / 'data' / 'app_names.json'
        manual.parent.mkdir()
        manual.write_text('{"org.example": "Manual"}')
        container = io.BytesIO()
        with zipfile.ZipFile(container, 'w') as archive:
            archive.writestr('index-v1.json', json.dumps({'apps': [
                {'packageName': 'org.example', 'name': 'Index'},
                {'packageName': 'org.localized', 'localized': {'en-US': {'name': 'English'}}},
            ]}))
        rows = [('org.localized', 'Lower priority'), ('org.third', 'Third'),
                ('org.conflict', 'One'), ('org.conflict', 'Two'), ('org.bad', 'bad\x1b[0m')]
        bindings = [{'package': {'value': k}, 'label': {'value': v}} for k, v in rows]
        download.side_effect = [container.getvalue(), json.dumps({'results': {'bindings': bindings}})]
        self.assertEqual(self.update(), 0)
        self.assertEqual(manual.read_text(), '{"org.example": "Manual"}')
        self.assertEqual(catalogs.load_names(), {'org.example': 'Manual', 'org.localized': 'English',
                                                'org.third': 'Third'})

    def test_partial_and_total_failure_preserve_previous_cache(self):
        with patch.object(catalogs, 'wikidata_labels', side_effect=[{'org.test': 'Previous'},
                                                                  OSError('429'), {}]), \
                patch.object(catalogs, 'fdroid_labels', side_effect=[{}, {'org.fresh': 'New'},
                                                                    zipfile.BadZipFile()]):
            self.assertEqual(self.update(), 0)
            self.assertEqual(self.update(), 0)
            self.assertEqual(self.update(), 1)
        self.assertEqual(catalogs.load_names(), {'org.test': 'Previous', 'org.fresh': 'New'})
        self.assertIn('keeping previous labels', self.log.getvalue())


if __name__ == '__main__':
    unittest.main()
