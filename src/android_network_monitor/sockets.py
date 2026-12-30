# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

"""Decode Android TCP and UDP socket tables from procfs."""

from __future__ import annotations

import ipaddress
from typing import Union

SocketKey = tuple[str, str, str, int, str, str]
SocketTable = dict[SocketKey, str]

STATES = {
    1: 'Established',
    2: 'SYN sent',
    3: 'SYN received',
    4: 'FIN wait 1',
    5: 'FIN wait 2',
    6: 'Time wait',
    7: 'Closed',
    8: 'Close wait',
    9: 'Last ACK',
    10: 'Listening',
    11: 'Closing',
    12: 'SYN received',
}
TABLES = ('tcp', 'tcp6', 'udp', 'udp6')


def endpoint(value: str) -> tuple[Union[ipaddress.IPv4Address, ipaddress.IPv6Address], int]:
    """Decode a hexadecimal procfs endpoint and normalize IPv4-mapped addresses."""
    addr, port = value.split(':')
    # procfs prints each 32-bit word in the phone's native byte order.
    ip = ipaddress.ip_address(b''.join(bytes.fromhex(addr[i : i + 8])[::-1] for i in range(0, len(addr), 8)))
    return getattr(ip, 'ipv4_mapped', None) or ip, int(port, 16)


def parse(data: str) -> SocketTable:
    """Read all four tables and keep remote TCP and connected UDP endpoints."""
    # A single cat emits one header per file, including for empty tables.
    headers = 0
    rows = {}
    for line in data.splitlines():
        fields = line.split()
        if 'local_address' in fields:
            headers += 1
            if headers > len(TABLES):
                raise RuntimeError('Unexpected extra socket table')
            proto = TABLES[headers - 1][:3].upper()
            continue
        if not headers or len(fields) < 10:
            continue
        ip, port = endpoint(fields[2])
        state = int(fields[3], 16)
        if not port or ip.is_unspecified or ip.is_loopback or state in (6, 7, 10):
            continue
        key = (fields[7], proto, str(ip), port, fields[1], fields[9])
        rows[key] = 'Connected' if proto == 'UDP' else STATES.get(state, fields[3])
    if headers != len(TABLES):
        raise RuntimeError('Cannot read all four socket tables')
    return rows
