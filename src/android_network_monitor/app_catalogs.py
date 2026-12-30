# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

"""Public app labels and cached dashboard icons."""

from __future__ import annotations

import concurrent.futures
import http.client
import io
import json
import os
import re
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Iterable, Iterator
from importlib.resources import files
from pathlib import Path
from typing import Optional


def cache_directory() -> Path:
    """Keep downloads outside the installation and ignore relative XDG paths."""
    base = Path(os.environ.get('XDG_CACHE_HOME', ''))
    if not base.is_absolute():
        base = Path.home() / '.cache'
    return base / 'android-network-monitor'


DATA = files(__package__) / 'data'
CACHE = cache_directory()
SOURCES = ('wikidata', 'fdroid')  # Lowest to highest priority, below local overrides.
FDROID = 'https://f-droid.org/repo/index-v1.jar'
QUERY = """SELECT DISTINCT ?package ?label WHERE {
  ?item wdt:P3418 ?package ; rdfs:label ?label .
  FILTER(LANG(?label) = "en")
}"""
WIKIDATA = 'https://query.wikidata.org/sparql?' + urllib.parse.urlencode({'format': 'json', 'query': QUERY})


def clean_names(records: Iterable[tuple[str, str]]) -> dict[str, str]:
    """Keep printable labels with one unambiguous name per package."""
    names = {}
    ambiguous = set()
    for package, label in records:
        if not isinstance(package, str) or not re.fullmatch(r'[A-Za-z0-9._]{1,255}', package):
            continue
        if not isinstance(label, str):
            continue
        label = ' '.join(label.split())
        if not label or len(label) > 160 or not label.isprintable():
            continue
        if package in names and names[package] != label:
            ambiguous.add(package)
        names[package] = label
    return {k: v for k, v in names.items() if k not in ambiguous}


def download(url: str, limit: int = 64 * 1024 * 1024, timeout: int = 30) -> bytes:
    request = urllib.request.Request(url, headers={'User-Agent': 'AndroidNetworkMonitor/1.0 (Python urllib)'})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = response.read(limit + 1)
    if len(payload) > limit:
        raise ValueError('download exceeds size limit')
    return payload


ICON_LIMIT = 256 * 1024
ICON_PACKAGE = re.compile(r'[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*')


def replace_cache(path: Path, payload: bytes) -> None:
    """Write atomically so a failed refresh leaves the previous cache intact."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with tmp:
            tmp.write(payload)
        Path(tmp.name).replace(path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def valid_icon(payload: bytes) -> bool:
    return (
        payload.startswith(b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR')
        and payload.endswith(b'IEND\xae\x42\x60\x82')
        and all(0 < int.from_bytes(payload[i : i + 4], 'big') <= 512 for i in (16, 20))
    )


def local_icons() -> Iterator[tuple[str, bytes]]:
    """Only serve small, local PNGs under exact package identifiers."""
    for path in (CACHE / 'icons').glob('*.png'):
        if path.is_symlink() or not ICON_PACKAGE.fullmatch(path.stem):
            continue
        try:
            with path.open('rb') as image:
                payload = image.read(ICON_LIMIT + 1)
        except OSError:
            continue
        if len(payload) <= ICON_LIMIT and valid_icon(payload):
            yield path.stem, payload


def icon_sources() -> dict[str, str]:
    path = DATA / 'icon_sources.json'
    try:
        sources = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(sources, dict):
            raise ValueError('expected a JSON object')
        return sources
    except (OSError, ValueError) as exc:
        print(f'Skipping {path.name}: {exc}', file=sys.stderr)
        return {}


def fetch_icon(package: str, url: str) -> Optional[bytes]:
    try:
        if not ICON_PACKAGE.fullmatch(package):
            raise ValueError('invalid package ID')
        source = urllib.parse.urlsplit(url) if isinstance(url, str) else None
        if (
            not source
            or source.scheme != 'https'
            or source.netloc not in ('play-lh.googleusercontent.com', 'www.gstatic.com')
        ):
            raise ValueError('unsupported icon source')
        image = download(url, limit=ICON_LIMIT, timeout=5)
        if not valid_icon(image):
            raise ValueError('expected a small PNG')
        replace_cache(CACHE / 'icons' / (package + '.png'), image)
        return image
    except (OSError, ValueError, http.client.HTTPException) as exc:
        print(f'Could not update {package}: {exc}', file=sys.stderr)
        return None


class DashboardIcons:
    """Only the snapshot reader touches the maps. Workers handle network and disk I/O."""

    def __init__(self, auto_download: bool = True) -> None:
        self.images = dict(local_icons())
        self.sources = icon_sources() if auto_download else {}
        self.pending = {}
        self.retry_after = {}
        self.pool = concurrent.futures.ThreadPoolExecutor(max_workers=4)

    def get(self, package: str) -> Optional[bytes]:
        """Return a cached icon immediately and queue missing artwork in the background."""
        if package in self.images or package not in self.sources:
            return self.images.get(package)
        if package in self.pending:
            if not self.pending[package].done():
                return None
            image = self.pending.pop(package).result()
            if image:
                self.images[package] = image
                return image
            self.retry_after[package] = time.monotonic() + 300
        if time.monotonic() >= self.retry_after.get(package, 0):
            self.pending[package] = self.pool.submit(fetch_icon, package, self.sources[package])
        return None

    def close(self) -> None:
        self.pool.shutdown(wait=False, cancel_futures=True)


def update_icons() -> int:
    """Fetch the same public set on every machine, independent of installed apps."""
    sources = icon_sources()

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        saved = sum(bool(image) for image in pool.map(fetch_icon, sources, sources.values()))
    print(f'Cached {saved} of {len(sources)} app icons. Restart the dashboard to load them.')
    return 0 if saved else 1


def fdroid_labels() -> dict[str, str]:
    # The JAR is a ZIP container. Read only the metadata, never execute its contents.
    with zipfile.ZipFile(io.BytesIO(download(FDROID))) as archive:
        entry = archive.getinfo('index-v1.json')
        if entry.file_size > 256 * 1024 * 1024:
            raise ValueError('F-Droid index exceeded 256 MiB')
        apps = json.loads(archive.read(entry))['apps']
    return clean_names(
        (app['packageName'], app.get('name') or app.get('localized', {}).get('en-US', {}).get('name'))
        for app in apps
    )


def wikidata_labels() -> dict[str, str]:
    bindings = json.loads(download(WIKIDATA))['results']['bindings']
    return clean_names((row['package']['value'], row['label']['value']) for row in bindings)


def load_names() -> dict[str, str]:
    """Merge downloaded labels and apply the bundled overrides last."""
    result = {}
    paths = [CACHE / f'apps-{source}.json' for source in SOURCES]
    for path in [*paths, DATA / 'app_names.json']:
        try:
            if not path.is_file():
                continue
            mapping = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(mapping, dict):
                raise ValueError('expected a JSON object')
            result.update(clean_names(mapping.items()))
        except (OSError, ValueError) as exc:
            print(f'Skipping {path.name}: {exc}', file=sys.stderr)
    return result


def update_apps() -> int:
    """Refresh each public label source independently in the user cache."""
    updated = 0
    for source, title, fetch in [
        ('fdroid', 'F-Droid', fdroid_labels),
        ('wikidata', 'Wikidata', wikidata_labels),
    ]:
        path = CACHE / f'apps-{source}.json'
        print(f'Updating {title}…', flush=True)
        try:
            labels = fetch()
            if not labels:
                raise ValueError('no usable labels')
            text = json.dumps(labels, indent=2, sort_keys=True, ensure_ascii=False) + '\n'
            replace_cache(path, text.encode('utf-8'))
            updated += 1
            print(f'{title}: {len(labels):,} labels saved to {path}')
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            zipfile.BadZipFile,
            http.client.HTTPException,
            RuntimeError,
        ) as exc:
            status = 'keeping previous labels' if path.is_file() else 'no cache yet'
            print(f'{title} update failed ({exc}), {status}.', file=sys.stderr, flush=True)
    print(f'{len(load_names()):,} unique labels available including local overrides.')
    if updated:
        print('Restart any open monitor to use the updated names.')
    return 0 if updated else 1
