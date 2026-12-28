# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

"""Public package labels. Only the explicit update command uses the network."""
import http.client
import io
import json
from pathlib import Path
import re
import sys
import tempfile
import urllib.parse
import urllib.request
import zipfile


ROOT = Path(__file__).resolve().parent
SOURCES = ('wikidata', 'fdroid')  # Lowest to highest priority, below local overrides.
FDROID = 'https://f-droid.org/repo/index-v1.jar'
QUERY = """SELECT DISTINCT ?package ?label WHERE {
  ?item wdt:P3418 ?package ; rdfs:label ?label .
  FILTER(LANG(?label) = "en")
}"""
WIKIDATA = 'https://query.wikidata.org/sparql?' + urllib.parse.urlencode(
    {'format': 'json', 'query': QUERY})


def clean_names(records):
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


def download(url):
    request = urllib.request.Request(url, headers={
        'User-Agent': 'AndroidNetworkMonitor/1.0 (manual public app label update; Python urllib)'
    })
    limit = 64 * 1024 * 1024
    with urllib.request.urlopen(request, timeout=30) as response:
        payload = response.read(limit + 1)
    if len(payload) > limit:
        raise ValueError('catalog download exceeded 64 MiB')
    return payload


def fdroid_labels():
    # The JAR is a ZIP container. Read only the metadata, never execute its contents.
    with zipfile.ZipFile(io.BytesIO(download(FDROID))) as archive:
        entry = archive.getinfo('index-v1.json')
        if entry.file_size > 256 * 1024 * 1024:
            raise ValueError('F-Droid index exceeded 256 MiB')
        apps = json.loads(archive.read(entry))['apps']
    return clean_names((app['packageName'], app.get('name') or
                        app.get('localized', {}).get('en-US', {}).get('name'))
                       for app in apps)


def wikidata_labels():
    bindings = json.loads(download(WIKIDATA))['results']['bindings']
    return clean_names((row['package']['value'], row['label']['value']) for row in bindings)


def load_names():
    result = {}
    paths = [ROOT / 'data' / f'apps-{source}.json' for source in SOURCES]
    for path in [*paths, ROOT / 'app_names.json']:
        if not path.exists():
            continue
        try:
            mapping = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(mapping, dict):
                raise ValueError('expected a JSON object')
            result.update(clean_names(mapping.items()))
        except (OSError, ValueError) as exc:
            print(f'Skipping {path.name}: {exc}', file=sys.stderr)
    return result


def update_apps():
    updated = 0
    data = ROOT / 'data'
    data.mkdir(exist_ok=True)
    for source, title, fetch in [('fdroid', 'F-Droid', fdroid_labels),
                                 ('wikidata', 'Wikidata', wikidata_labels)]:
        path = data / f'apps-{source}.json'
        print(f'Updating {title}…', flush=True)
        try:
            labels = fetch()
            if not labels:
                raise ValueError('no usable labels')
            tmp = tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=data, delete=False)
            temp = Path(tmp.name)
            try:
                with tmp:
                    json.dump(labels, tmp, indent=2, sort_keys=True, ensure_ascii=False)
                    tmp.write('\n')
                temp.replace(path)
            finally:
                temp.unlink(missing_ok=True)
            updated += 1
            print(f'{title}: {len(labels):,} labels saved to {path.relative_to(ROOT)}')
        except (OSError, ValueError, KeyError, TypeError, AttributeError, zipfile.BadZipFile,
                http.client.HTTPException, RuntimeError) as exc:
            status = 'keeping previous labels' if path.is_file() else 'no cache yet'
            print(f'{title} update failed ({exc}), {status}.', file=sys.stderr, flush=True)
    print(f'{len(load_names()):,} unique labels available including local overrides.')
    if updated:
        print('Restart any open monitor to use the updated names.')
    return 0 if updated else 1
