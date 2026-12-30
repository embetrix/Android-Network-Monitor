# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

"""Format one-shot reports and run the live curses interface."""

from __future__ import annotations

import math
import textwrap
import time

from .adb import READ_ERRORS
from .destinations import COUNTRY_NAMES
from .monitor import DEFAULT_INTERVAL, Monitor, Snapshot
from .traffic import traffic_line


def text_lines(data: Snapshot, recent: bool, width: float) -> list[str]:
    """Render a table or wrapped entries based on the available terminal width."""
    rows = []
    for r in data['rows']:
        if not recent and not r['active']:
            continue
        minutes, seconds = divmod(r['duration'], 60)
        duration = f'{minutes // 60}:{minutes % 60:02}:{seconds:02}'
        state = r['state'] if r['active'] else f'Last seen {r["seen"]}'
        code = r['country_code']
        country = COUNTRY_NAMES.get(code, 'Unknown') if code else r['country']
        network = r['organization'] or r['network']
        if r['network'] not in network:
            network = f'{r["network"]} ({network})'
        rows.append(
            dict(
                r,
                duration=duration,
                state=state,
                country=country,
                network=network or 'NA',
                asn=r['asn'] or 'NA',
            )
        )
    if not rows:
        return ['No matching connections.']
    columns = [
        ('app', 'APP'),
        ('package', 'PACKAGE'),
        ('uid', 'UID'),
        ('protocol', 'NET'),
        ('local_port', 'LOCAL PORT'),
        ('ip', 'REMOTE IP'),
        ('port', 'PORT'),
        ('hostname', 'HOSTNAME (PTR)'),
        ('network', 'NETWORK'),
        ('asn', 'ASN'),
        ('country', 'COUNTRY'),
        ('state', 'STATE'),
        ('first_seen', 'FIRST SEEN'),
        ('duration', 'DURATION'),
    ]
    widths = {k: max(len(title), *(len(r[k]) for r in rows)) for k, title in columns}
    lines = []
    if sum(widths.values()) + 2 * (len(columns) - 1) <= width:

        def line(row):
            return '  '.join(row[k].ljust(widths[k]) for k, _ in columns)

        lines.append(line(dict(columns)))
        lines.extend(line(row) for row in rows)
    else:
        for r in rows:
            templates = [
                '{app}  {package}  UID {uid}',
                '  {protocol}  local {local_port}  →  {ip}  port {port}',
                '  {state}  |  First seen {first_seen}  |  Duration {duration}',
                '  {country}  |  {hostname}',
            ]
            if r['network'] != 'NA':
                templates.append('  {network}  |  {asn}' if r['asn'] != 'NA' else '  Network: {network}')
            for template in templates:
                lines.extend(textwrap.wrap(template.format(**r), max(8, width), subsequent_indent='    '))
    shared = {r['uid']: r['detail'] for r in rows if r['app'] == 'Shared UID'}
    for uid, detail in shared.items():
        lines.append(f'Possible packages for UID {uid}')
        lines.extend('  ' + name for name in detail.splitlines())
    return lines


def heading(data: Snapshot) -> str:
    count = sum(r['active'] for r in data['rows'])
    dns = 'PTR on' if data['dns'] else 'PTR off'
    return f'{data["model"]}  |  {count} current  |  {data["time"]}  |  {dns}  |  IP data by DB-IP.com'


def terminal(monitor: Monitor, recent: bool, interval: float = DEFAULT_INTERVAL) -> None:
    """Run the interactive terminal until the user quits."""
    import curses

    def draw(screen):
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        offset, deadline = 0, 0
        paused, history = False, recent
        data, error = None, ''
        while True:
            if not paused and time.monotonic() >= deadline:
                start = time.monotonic()
                try:
                    data, error = monitor.snapshot(), ''
                except READ_ERRORS as exc:
                    data, error = None, str(exc)
                deadline = start + (2 if error else interval)
            h, w = screen.getmaxyx()
            screen.erase()

            def put(y, line, style=0):
                if 0 <= y < h and w > 1:
                    try:
                        screen.addnstr(y, 0, line, w - 1, style)
                    except curses.error:
                        pass

            title = heading(data) if data else 'USB unavailable. Retrying…'
            put(0, title + ('  [PAUSED]' if paused else ''), curses.A_REVERSE | curses.A_BOLD)
            if data:
                put(1, traffic_line(data['traffic']))
            lines = text_lines(data, history, w - 1) if data else error.splitlines()
            page = max(1, h - 3)
            offset = min(max(0, offset), max(0, len(lines) - page))
            for i, line in enumerate(lines[offset : offset + page]):
                put(i + 2, line, curses.A_DIM if 'Last seen' in line else 0)
            put(
                h - 1,
                'q quit   space pause/resume   ↑↓ scroll   r recent '
                + ('on' if history else 'off')
                + f'   {offset + 1}–{min(offset + page, len(lines))}/{len(lines)}',
                curses.A_REVERSE,
            )
            remaining = deadline - time.monotonic()
            screen.timeout(200 if paused else max(1, math.ceil(1000 * min(remaining, 0.2))))
            key = screen.getch()
            if key in (ord('q'), ord('Q'), 27):
                return
            if key == ord(' '):
                paused = not paused
            elif key == ord('r'):
                history = not history
            elif key in (curses.KEY_DOWN, curses.KEY_UP, curses.KEY_NPAGE, curses.KEY_PPAGE):
                offset += {
                    curses.KEY_DOWN: 1,
                    curses.KEY_UP: -1,
                    curses.KEY_NPAGE: page,
                    curses.KEY_PPAGE: -page,
                }[key]
            elif key == curses.KEY_HOME:
                offset = 0

    curses.wrapper(draw)
