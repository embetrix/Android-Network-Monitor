# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

"""Offline DB-IP country and network data, plus optional reverse DNS."""

from __future__ import annotations

import gzip
import ipaddress
import json
import queue
import re
import socket
import sys
import threading
import time
from bisect import bisect_right
from collections import OrderedDict
from functools import lru_cache
from importlib.resources import as_file, files
from pathlib import Path
from typing import Optional, Union

import maxminddb

DATA = files(__package__) / 'data'
COUNTRY_FILE = DATA / 'dbip-country-lite.csv.gz'
ASN_FILE = DATA / 'dbip-asn-lite.mmdb'
COUNTRY_NAMES = json.loads((DATA / 'countries.json').read_text(encoding='utf-8'))

# Keep the database organization alongside the shorter dashboard label.
NETWORK_NAMES = {
    'Google LLC': 'Google',
    'Facebook, Inc.': 'Meta',
    'Facebook Inc': 'Meta',
    'Cloudflare, Inc.': 'Cloudflare',
    'Alibaba (US) Technology Co., Ltd.': 'Alibaba Cloud',
    'Alibaba Cloud (Singapore) Private Limited': 'Alibaba Cloud',
    'Hangzhou Alibaba Advertising Co.,Ltd.': 'Alibaba',
    'Microsoft Corporation': 'Microsoft',
}


@lru_cache(maxsize=256)
def country_label(code: str) -> str:
    """Pair Unicode regional indicators only for known country codes."""
    if code not in COUNTRY_NAMES:
        return code
    flag = ''.join(chr(0x1F1E6 + ord(letter) - ord('A')) for letter in code)
    return f'{flag} {COUNTRY_NAMES[code]}'


class CountryTable:
    """Index sorted inclusive IP ranges as packed network-order bytes."""

    def __init__(self, path: Path) -> None:
        self.ranges = {4: ([], [], bytearray()), 6: ([], [], bytearray())}
        with gzip.open(path, 'rb') as source:
            for line in source:
                first, last, code = line.strip().split(b',')
                version = 6 if b':' in first else 4
                family = socket.AF_INET6 if version == 6 else socket.AF_INET
                starts, ends, codes = self.ranges[version]
                start = socket.inet_pton(family, first.decode('ascii'))
                end = socket.inet_pton(family, last.decode('ascii'))
                if start > end or (ends and start <= ends[-1]) or len(code) != 2:
                    raise ValueError('Invalid DB-IP range')
                starts.append(start)
                ends.append(end)
                codes.extend(code)

    def lookup(self, address: Union[ipaddress.IPv4Address, ipaddress.IPv6Address]) -> str:
        starts, ends, codes = self.ranges[address.version]
        index = bisect_right(starts, address.packed) - 1
        if index < 0 or address.packed > ends[index]:
            return 'Unknown'
        code = codes[2 * index : 2 * index + 2].decode('ascii')
        return 'Unknown' if code == 'ZZ' else code


@lru_cache(maxsize=1)
def countries() -> Optional[CountryTable]:
    try:
        with as_file(COUNTRY_FILE) as path:
            return CountryTable(path)
    except (OSError, ValueError, EOFError) as exc:
        print(f'Country data unavailable: {exc}', file=sys.stderr)
        return None


@lru_cache(maxsize=4096)
def classify(ip: str) -> tuple[str, bool]:
    """Return a country or special address label and eligibility for public lookups."""
    addr = ipaddress.ip_address(ip)
    if addr.is_multicast:
        return 'Multicast', False
    if not addr.is_global or addr.is_reserved or addr.is_link_local:
        return 'Local / special', False
    table = countries()
    return (table.lookup(addr) if table else 'Unavailable'), True


@lru_cache(maxsize=1)
def asn_database():
    try:
        with as_file(ASN_FILE) as path:
            return maxminddb.open_database(str(path))
    except (OSError, ValueError, maxminddb.InvalidDatabaseError) as exc:
        print(f'ASN data unavailable: {exc}', file=sys.stderr)
        return None


@lru_cache(maxsize=4096)
def network_info(ip: str) -> tuple[str, str, str]:
    """Return ASN, registered organization and display name for a public IP."""
    if not classify(ip)[1]:
        return '', '', ''
    db = asn_database()
    if db is None:
        return '', '', 'Unavailable'
    try:
        record = db.get(ip)
    except (OSError, ValueError, maxminddb.InvalidDatabaseError):
        return '', '', 'Unavailable'
    if not record:
        return '', '', 'Unknown'
    number = record.get('autonomous_system_number')
    org = record.get('autonomous_system_organization') or ''
    name = NETWORK_NAMES.get(org, org)
    if number in (16509, 14618) and org == 'Amazon.com, Inc.':
        name = 'AWS'
    return f'AS{number}' if number else '', org, name or 'Unknown'


def reverse_dns(ip: str) -> str:
    try:
        name = socket.gethostbyaddr(ip)[0].rstrip('.').lower()
        if name != ip and re.fullmatch(r'[a-z0-9._-]{1,253}', name):
            return name
    except (OSError, UnicodeError):
        pass
    return 'NA'


class Resolver:
    """Bound pending work and keep slow DNS off the sampling and UI threads."""

    def __init__(self) -> None:
        self.results = OrderedDict()
        self.pending = set()
        self.ready = threading.Condition()
        self.work = queue.Queue(maxsize=128)
        for _ in range(4):
            threading.Thread(target=self.worker, daemon=True).start()

    def worker(self) -> None:
        while True:
            ip = self.work.get()
            hostname = reverse_dns(ip)
            with self.ready:
                self.results[ip] = (time.monotonic() + (60 if hostname == 'NA' else 600), hostname)
                self.results.move_to_end(ip)
                if len(self.results) > 2048:
                    self.results.popitem(last=False)
                self.pending.remove(ip)
                self.ready.notify_all()

    def lookup(self, ips: set[str], wait: bool = False) -> dict[str, str]:
        """Queue public addresses and optionally wait for the one-shot report."""
        result = {}
        with self.ready:
            for ip in ips:
                if not classify(ip)[1]:
                    result[ip] = 'NA'
                    continue
                expires, name = self.results.get(ip, (0, None))
                if expires > time.monotonic():
                    result[ip] = name
                    continue
                # Keep the last result visible until the worker replaces it.
                if ip not in self.pending:
                    try:
                        self.work.put_nowait(ip)
                    except queue.Full:
                        continue
                    self.pending.add(ip)
            if wait:
                self.ready.wait_for(lambda: self.pending.isdisjoint(ips), timeout=3)
            for ip in ips - result.keys():
                result[ip] = self.results[ip][1] if ip in self.results else ('NA' if wait else '…')
        return result
