# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

import base64
import contextlib
import io
import json
import os
import tempfile
import unittest
import zipfile
from concurrent.futures import Future
from importlib.resources import files
from pathlib import Path
from unittest.mock import patch

from android_network_monitor import app_catalogs as catalogs
from android_network_monitor import cli

PNG = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='
)


class CatalogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for attr, folder in [('DATA', 'data'), ('CACHE', 'cache')]:
            resource = patch.object(catalogs, attr, self.root / folder)
            resource.start()
            self.addCleanup(resource.stop)
        self.log = io.StringIO()

    def update(self):
        with contextlib.redirect_stdout(self.log), contextlib.redirect_stderr(self.log):
            return catalogs.update_apps()

    def test_user_cache_respects_absolute_xdg_paths(self):
        with patch.dict(os.environ, XDG_CACHE_HOME=str(self.root)):
            self.assertEqual(catalogs.cache_directory(), self.root / 'android-network-monitor')
        for value in ('', 'relative'):
            with self.subTest(value=value), patch.dict(os.environ, XDG_CACHE_HOME=value):
                self.assertEqual(
                    catalogs.cache_directory(), Path.home() / '.cache' / 'android-network-monitor'
                )

    def test_command_does_not_access_phone(self):
        with (
            patch.object(cli, 'Phone') as phone,
            patch.object(cli, 'update_apps', return_value=1) as update,
        ):
            self.assertEqual(cli.main(['--update-apps']), 1)
            update.assert_called_once_with()
            phone.assert_not_called()

    def test_on_demand_icon_is_deduplicated_and_reused_offline(self):
        data = self.root / 'data'
        data.mkdir()
        url = 'https://play-lh.googleusercontent.com/icon'
        (data / 'icon_sources.json').write_text(json.dumps({'org.app': url, 'org.other': url + '2'}))
        pending = Future()
        with (
            contextlib.closing(catalogs.DashboardIcons()) as icons,
            patch.object(icons.pool, 'submit', return_value=pending) as submit,
        ):
            self.assertIsNone(icons.get('unknown'))
            submit.assert_not_called()
            self.assertIsNone(icons.get('org.app'))
            self.assertIsNone(icons.get('org.app'))
            submit.assert_called_once_with(catalogs.fetch_icon, 'org.app', url)
            with patch.object(catalogs, 'download', return_value=PNG):
                pending.set_result(catalogs.fetch_icon('org.app', url))
            self.assertEqual(icons.get('org.app'), PNG)
        for enabled in (True, False):
            with (
                contextlib.closing(catalogs.DashboardIcons(enabled)) as icons,
                patch.object(icons.pool, 'submit') as submit,
            ):
                self.assertEqual(icons.get('org.app'), PNG)
                if not enabled:
                    self.assertIsNone(icons.get('org.other'))
                submit.assert_not_called()

    def test_failed_icon_does_not_retry_every_snapshot(self):
        pending = Future()
        pending.set_result(None)
        with (
            patch.object(catalogs, 'icon_sources', return_value={'org.app': 'url'}),
            contextlib.closing(catalogs.DashboardIcons()) as icons,
            patch.object(icons.pool, 'submit', return_value=pending) as submit,
            patch.object(catalogs.time, 'monotonic', return_value=10) as clock,
        ):
            for _ in range(5):
                self.assertIsNone(icons.get('org.app'))
            submit.assert_called_once()
            clock.return_value += 301
            self.assertIsNone(icons.get('org.app'))
            self.assertEqual(submit.call_count, 2)

    @patch.object(catalogs, 'download', return_value=PNG)
    def test_shipped_icons_have_labels_and_supported_sources(self, download):
        shipped = files('android_network_monitor') / 'data'
        data = self.root / 'data'
        data.mkdir()
        for name in ('icon_sources.json', 'app_names.json'):
            (data / name).write_bytes((shipped / name).read_bytes())
        sources = json.loads((data / 'icon_sources.json').read_text(encoding='utf-8'))
        self.assertFalse(sources.keys() - catalogs.load_names().keys())
        with contextlib.redirect_stdout(self.log):
            self.assertEqual(catalogs.update_icons(), 0)
        self.assertCountEqual([call.args[0] for call in download.call_args_list], sources.values())
        self.assertEqual(dict(catalogs.local_icons()).keys(), sources.keys())

    @patch.object(catalogs, 'download')
    def test_icon_cache_and_fallback(self, download):
        data = self.root / 'data'
        data.mkdir()
        sources = {
            'org.app': 'https://play-lh.googleusercontent.com/icon',
            '../outside': 'https://www.gstatic.com/invalid',
            'org.blocked': 'https://example.org/invalid',
        }
        (data / 'icon_sources.json').write_text(json.dumps(sources))
        self.assertEqual(dict(catalogs.local_icons()), {})
        download.side_effect = [PNG, b'invalid format']
        with (
            contextlib.redirect_stdout(self.log),
            contextlib.redirect_stderr(self.log),
            patch.object(cli, 'Phone') as phone,
        ):
            self.assertEqual(cli.main(['--update-icons']), 0)
            self.assertEqual(cli.main(['--update-icons']), 1)
            phone.assert_not_called()
        (catalogs.CACHE / 'icons' / 'broken.png').write_bytes(b'bad data')
        self.assertFalse((data / 'icons').exists())
        self.assertEqual(download.call_count, 2)
        self.assertEqual(dict(catalogs.local_icons()), {'org.app': PNG})

    @patch.object(catalogs, 'download')
    def test_parsing_and_priority(self, download):
        manual = self.root / 'data' / 'app_names.json'
        manual.parent.mkdir()
        manual.write_text('{"org.example": "Manual"}')
        container = io.BytesIO()
        with zipfile.ZipFile(container, 'w') as archive:
            archive.writestr(
                'index-v1.json',
                json.dumps(
                    {
                        'apps': [
                            {'packageName': 'org.example', 'name': 'Index'},
                            {'packageName': 'org.localized', 'localized': {'en-US': {'name': 'English'}}},
                        ]
                    }
                ),
            )
        rows = [
            ('org.localized', 'Lower priority'),
            ('org.third', 'Third'),
            ('org.conflict', 'One'),
            ('org.conflict', 'Two'),
            ('org.bad', 'bad\x1b[0m'),
        ]
        bindings = [{'package': {'value': k}, 'label': {'value': v}} for k, v in rows]
        download.side_effect = [container.getvalue(), json.dumps({'results': {'bindings': bindings}})]
        self.assertEqual(self.update(), 0)
        self.assertTrue((catalogs.CACHE / 'apps-fdroid.json').is_file())
        self.assertTrue((catalogs.CACHE / 'apps-wikidata.json').is_file())
        self.assertEqual(list(manual.parent.iterdir()), [manual])
        self.assertEqual(manual.read_text(), '{"org.example": "Manual"}')
        self.assertEqual(
            catalogs.load_names(), {'org.example': 'Manual', 'org.localized': 'English', 'org.third': 'Third'}
        )

    def test_partial_and_total_failure_preserve_previous_cache(self):
        with (
            patch.object(
                catalogs, 'wikidata_labels', side_effect=[{'org.test': 'Previous'}, OSError('429'), {}]
            ),
            patch.object(
                catalogs, 'fdroid_labels', side_effect=[{}, {'org.fresh': 'New'}, zipfile.BadZipFile()]
            ),
        ):
            self.assertEqual(self.update(), 0)
            self.assertEqual(self.update(), 0)
            self.assertEqual(self.update(), 1)
        self.assertEqual(catalogs.load_names(), {'org.test': 'Previous', 'org.fresh': 'New'})
        self.assertIn('keeping previous labels', self.log.getvalue())


if __name__ == '__main__':
    unittest.main()
