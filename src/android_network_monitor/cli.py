# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

"""Monitor Android sockets and network traffic over USB using ADB."""

from __future__ import annotations

import argparse
import sys
from contextlib import closing, nullcontext
from typing import Optional, Sequence

from .adb import READ_ERRORS, Phone
from .app_catalogs import update_apps, update_icons
from .demo import DemoPhone
from .monitor import DEFAULT_INTERVAL, Monitor
from .server import DEFAULT_WEB_PORT, serve
from .terminal import heading, terminal, text_lines


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Parse command-line options and run one monitoring or update mode."""
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    parser.set_defaults(mode='web')
    mode.add_argument(
        '--update-apps',
        dest='mode',
        action='store_const',
        const='update-apps',
        help='refresh local app labels from F-Droid and Wikidata, then exit',
    )
    mode.add_argument(
        '--update-icons',
        dest='mode',
        action='store_const',
        const='update-icons',
        help='cache public app icons for the local web dashboard, then exit',
    )
    mode.add_argument(
        '--web',
        dest='mode',
        action='store_const',
        const='web',
        help='serve the local browser dashboard (default)',
    )
    mode.add_argument(
        '--terminal',
        dest='mode',
        action='store_const',
        const='terminal',
        help='monitor connections in the terminal',
    )
    mode.add_argument(
        '--once', dest='mode', action='store_const', const='once', help='print one plain-text sample and exit'
    )
    parser.add_argument(
        '--demo', action='store_true', help='try the dashboard with simulated data and no phone'
    )
    parser.add_argument(
        '-p', '--port', type=int, metavar='PORT', help=f'local dashboard port (default: {DEFAULT_WEB_PORT})'
    )
    parser.add_argument(
        '--interval',
        type=float,
        metavar='SECONDS',
        default=DEFAULT_INTERVAL,
        help=f'target time between live samples (default: {DEFAULT_INTERVAL} seconds)',
    )
    parser.add_argument(
        '--filter', default='', metavar='TEXT', help='match app, package, UID, network, ASN or socket fields'
    )
    parser.add_argument(
        '--recent', action='store_true', help='include recently observed sockets for 60 seconds'
    )
    parser.add_argument(
        '--dns',
        action=argparse.BooleanOptionalAction,
        default=True,
        help='resolve public destination IPs via system DNS (default: on)',
    )
    parser.add_argument(
        '--no-icon-downloads', action='store_true', help='show only cached icons in the dashboard'
    )
    args = parser.parse_args(argv)
    if args.demo and args.mode != 'web':
        parser.error('--demo is only available in web mode')
    if args.no_icon_downloads and args.mode == 'update-icons':
        parser.error('--no-icon-downloads conflicts with --update-icons')
    if args.port is not None and args.mode != 'web':
        parser.error('--port is only available in web mode')
    if args.port is not None and not 1 <= args.port <= 65535:
        parser.error('--port must be between 1 and 65535')
    if not 1 <= args.interval * 1000 <= 2**31 - 1:
        parser.error('--interval must be between 0.001 and 2147483.647 seconds')
    try:
        if args.mode == 'update-apps':
            return update_apps()
        if args.mode == 'update-icons':
            return update_icons()
        once = args.mode == 'once' or (
            args.mode == 'terminal' and not (sys.stdout.isatty() and sys.stdin.isatty())
        )
        source = nullcontext(DemoPhone()) if args.demo else closing(Phone(persistent=not once))
        with source as phone:
            monitor = Monitor(phone, args.filter, args.dns, args.interval)
            if once:
                data = monitor.snapshot(wait=True)
                print(heading(data), *text_lines(data, args.recent, float('inf')), sep='\n')
            elif args.mode == 'web':
                if args.demo:
                    print('Demo mode • Simulated connections and traffic. No phone required.')
                serve(
                    monitor,
                    args.port or DEFAULT_WEB_PORT,
                    args.recent,
                    args.interval,
                    auto_icons=not (args.demo or args.no_icon_downloads),
                )
            else:
                terminal(monitor, args.recent, args.interval)
    except KeyboardInterrupt:
        return 0
    except READ_ERRORS as exc:
        parser.exit(1, f'Monitor error: {exc}\n')
    return 0
