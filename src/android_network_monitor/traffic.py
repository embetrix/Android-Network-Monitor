# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

"""Measure host-independent phone traffic from Android interface byte counters."""

from __future__ import annotations

import re
from typing import Any, Optional

Counters = dict[tuple[str, str], tuple[int, int]]


# Select data interfaces, excluding e.g. loopback, VPN, IPsec, CLAT and modem parents.
INTERFACES = {
    'wifi': re.compile(r'(?:wlan|wifi|swlan)\d+'),
    'mobile': re.compile(r'(?:rmnet(?:_data)?|ccmni|pdp|wwan)\d+'),
}


def parse_counters(text: str) -> Counters:
    """Read RX and TX bytes (fields 1 and 9) per interface from /proc/net/dev."""
    counters = {}
    for line in text.splitlines():
        name, _, values = line.partition(':')
        name = name.strip()
        fields = values.split()
        if len(fields) < 16 or not fields[0].isdigit() or not fields[8].isdigit():
            continue
        for group, pattern in INTERFACES.items():
            if pattern.fullmatch(name):
                counters[group, name] = (int(fields[0]), int(fields[8]))
                break
    return counters


class Traffic:
    """Subtract counters before grouping so interface changes cannot create spikes."""

    def __init__(self, interval: float) -> None:
        self.max_gap = max(2, 3 * interval)
        self.totals = {}
        self.reset_baseline()

    def reset_baseline(self) -> None:
        self.previous = {}
        self.time = None

    def update(self, counters: Counters, now: float) -> dict[str, Any]:
        """Calculate rates from elapsed time and accumulate only observed deltas."""
        elapsed = now - self.time if self.time is not None else 0
        changes = {}
        for key, (rx, tx) in counters.items():
            group = key[0]
            self.totals.setdefault(group, [0, 0])
            if not 0 < elapsed <= self.max_gap or key not in self.previous:
                continue
            old_rx, old_tx = self.previous[key]
            if rx < old_rx or tx < old_tx:
                continue
            delta = changes.setdefault(group, [0, 0])
            delta[0] += rx - old_rx
            delta[1] += tx - old_tx
        self.previous, self.time = counters, now

        available = {group for group, name in counters}
        result: dict[str, Any] = {'time': now}
        for group, totals in self.totals.items():
            rx, tx = changes.get(group, (0, 0))
            totals[0] += rx
            totals[1] += tx
            result[group] = dict(
                available=group in available,
                received=totals[0],
                sent=totals[1],
                down=rx / elapsed if group in changes else None,
                up=tx / elapsed if group in changes else None,
            )
        if self.totals:
            result['all'] = {
                'available': bool(counters),
                'received': sum(rx for rx, _ in self.totals.values()),
                'sent': sum(tx for _, tx in self.totals.values()),
                'down': sum(rx for rx, _ in changes.values()) / elapsed if changes else None,
                'up': sum(tx for _, tx in changes.values()) / elapsed if changes else None,
            }
        return result


def amount(value: Optional[float]) -> str:
    if value is None:
        return 'NA'
    for unit in ('KB', 'MB', 'GB', 'TB'):
        value /= 1000
        if value < 1000:
            break
    return f'{value:.2f} {unit}'


def traffic_line(traffic: dict[str, Any]) -> str:
    stats = traffic.get('all')
    if not stats or stats['down'] is None:
        return 'Phone traffic  |  NA'
    return (
        f'↓ {amount(stats["down"])}/s  ↑ {amount(stats["up"])}/s  |  '
        f'Session ↓ {amount(stats["received"])}  ↑ {amount(stats["sent"])}'
    )
