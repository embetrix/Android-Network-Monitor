# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

"""Track socket lifetimes and assemble snapshots for both user interfaces."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Union

from .adb import READ_ERRORS, Phone
from .app_catalogs import load_names
from .demo import DemoPhone
from .destinations import Resolver, classify, country_label, network_info
from .sockets import SocketKey
from .traffic import Traffic

Snapshot = dict[str, Any]
WINDOW = 60
DEFAULT_INTERVAL = 0.25
SEARCH_FIELDS = (
    'app',
    'package',
    'detail',
    'uid',
    'protocol',
    'ip',
    'port',
    'local_port',
    'hostname',
    'network',
    'organization',
    'asn',
    'country',
    'country_code',
    'state',
)


def describe(packages: tuple[str, ...], names: dict[str, str]) -> tuple[str, str, str]:
    """Keep ambiguous attribution explicit, including in the searchable details."""
    if not packages:
        return 'Unmapped UID', 'NA', 'Android returned no package for this UID.'
    if len(packages) == 1:
        package = packages[0]
        name = names.get(package, 'NA')
        return name, package, package if name == 'NA' else f'{name}  ·  {package}'
    choices = [f'{names[p]}  ·  {p}' if p in names else p for p in packages]
    return 'Shared UID', f'{len(packages)} possible packages', '\n'.join(choices)


@dataclass
class Observation:
    start: float
    first_seen: str
    last: float
    seen: str
    packages: tuple[str, ...]


class Monitor:
    """Retain recent sockets while measuring phone-wide traffic independently."""

    def __init__(
        self,
        phone: Union[Phone, DemoPhone],
        query: str = '',
        dns: bool = True,
        interval: float = DEFAULT_INTERVAL,
    ) -> None:
        self.phone = phone
        self.demo = isinstance(phone, DemoPhone)
        self.demo_hosts = DemoPhone.hostnames if self.demo and dns else {}
        self.names = load_names()
        if self.demo:
            self.names.update(DemoPhone.names)
        self.query = query.strip().casefold()
        self.history: dict[SocketKey, Observation] = {}
        self.traffic = Traffic(interval)
        self.resolver = Resolver() if dns and not self.demo else None

    def snapshot(self, wait: bool = False) -> Snapshot:
        """Sample the phone once and return a filtered, JSON-ready view."""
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
        hosts = self.demo_hosts
        if self.resolver:
            hosts = self.resolver.lookup({key[2] for key in self.history}, wait)
        rows = []
        for key, obs in self.history.items():
            uid, proto, ip, port, local, _ = key
            local_hex = local.partition(':')[2]
            name, package, detail = describe(obs.packages, self.names)
            code, _ = classify(ip)
            asn, organization, network = network_info(ip)
            row = dict(
                app=name,
                package=package,
                uid=uid,
                protocol=proto,
                ip=ip,
                asn=asn,
                organization=organization,
                network=network,
                country=country_label(code),
                country_code=code if len(code) == 2 else '',
                hostname=hosts.get(ip, 'NA' if self.demo else 'DNS off'),
                port=str(port),
                local_port=str(int(local_hex, 16)) if local_hex else 'NA',
                state=sockets.get(key, 'Last seen'),
                seen=obs.seen,
                first_seen=obs.first_seen,
                duration=int(obs.last - obs.start),
                detail=detail,
                active=key in sockets,
            )
            if not self.query or any(self.query in row[field].casefold() for field in SEARCH_FIELDS):
                rows.append(row)
        # Demo UIDs follow the curated app order, including after reconnects.
        order = 'uid' if self.demo else 'app'
        rows.sort(key=lambda r: (not r['active'], r[order], r['package'], r['ip'], r['port']))
        return dict(
            model=self.phone.model,
            demo=self.demo,
            time=stamp,
            rows=rows,
            dns=self.resolver is not None,
            traffic=traffic,
        )
