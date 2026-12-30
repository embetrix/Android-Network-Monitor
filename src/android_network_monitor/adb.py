# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

"""Read sockets, interface counters and package IDs over one USB transport."""

from __future__ import annotations

import collections
import re
import time

from adbutils import AdbClient, AdbError

from .sockets import TABLES, SocketTable, parse
from .traffic import Counters, parse_counters

PackageIndex = dict[str, tuple[str, ...]]
Sample = tuple[PackageIndex, SocketTable, Counters]

SOCKET_COMMAND = 'cat ' + ' '.join('/proc/net/' + name for name in TABLES)
# A missing or restricted /proc/net/dev must not interrupt socket monitoring.
COUNTER_MARK = '__ANM_COUNTERS__'
COMMAND = f'{SOCKET_COMMAND} && echo {COUNTER_MARK} && {{ cat /proc/net/dev 2>/dev/null || :; }}'
# One newline requests one complete sample. Waiting for input keeps a paused
# dashboard idle and prevents a slow client from accumulating old samples.
END_SAMPLE = b'__ANM_END__'
POLL_COMMAND = f'while read -r tick; do {COMMAND} && echo {END_SAMPLE.decode()} || exit 1; done'
ADB_TIMEOUT = 6
READ_ERRORS = (AdbError, EOFError, RuntimeError, OSError, ValueError)


def package_index(output: str) -> PackageIndex:
    """Map each Android UID to its sorted set of installed packages."""
    packages = collections.defaultdict(set)
    for package, uids in re.findall(r'package:([A-Za-z0-9._]+) uid:(\d+(?:,\d+)*)', output):
        for uid in uids.split(','):
            packages[uid].add(package)
    return {uid: tuple(sorted(group)) for uid, group in packages.items()}


class Phone:
    """Keep shell reads pinned to the original USB device across reconnects."""

    def __init__(self, persistent: bool = True) -> None:
        client = AdbClient(host='127.0.0.1', port=5037, socket_timeout=ADB_TIMEOUT)
        # Ask the server to select exactly one USB transport, like adb -d.
        # Pin its serial across polls, even if a different device is plugged in.
        with client.make_connection() as connection:
            connection.send_command('host-usb:get-serialno')
            connection.check_okay()
            self.serial = connection.read_string_block().strip()
        if not self.serial or self.serial == 'unknown':
            raise RuntimeError('No USB serial available. Connect and authorize one Android device.')
        self.device = client.device(serial=self.serial)
        self.model = self.shell('getprop ro.product.model')
        self.command = COMMAND if persistent else SOCKET_COMMAND
        self.persistent = persistent
        self.stream = None
        self.apps = {}
        self.refresh = 0

    def shell(self, command: str) -> str:
        result = self.device.shell2(command, timeout=ADB_TIMEOUT, v2=True)
        if result.returncode:
            raise RuntimeError(
                result.stderr.strip() or f'Android shell exited with status {result.returncode}'
            )
        # Older devices only populate the combined output field.
        return (result.stdout or result.output).strip()

    def close(self) -> None:
        if self.stream is not None:
            self.stream.close()
            self.stream = None

    def stream_sample(self) -> str:
        """Request one frame and reject incomplete reads after a disconnect."""
        if self.stream is None:
            self.stream = self.device.shell(POLL_COMMAND, stream=True)
            self.stream.conn.settimeout(ADB_TIMEOUT)
        sock = self.stream.conn
        sock.sendall(b'\n')
        lines = []
        with sock.makefile('rb') as reader:
            for line in reader:
                if line.endswith(b'\n') and line.rstrip(b'\r\n') == END_SAMPLE:
                    return b''.join(lines).decode('ascii')
                lines.append(line)
        raise EOFError('ADB shell closed before completing the socket tables')

    def parse_sample(self, frame: str) -> Sample:
        tables, _, counters = frame.partition(COUNTER_MARK)
        return self.apps, parse(tables), parse_counters(counters)

    def poll(self) -> Sample:
        """Read the package index, socket tables and optional traffic counters."""
        opening = False
        try:
            if time.monotonic() >= self.refresh:
                self.apps = package_index(self.shell('pm list packages -U'))
                self.refresh = time.monotonic() + 60
            if not self.persistent:
                return self.parse_sample(self.shell(self.command))
            opening = self.stream is None
            return self.parse_sample(self.stream_sample())
        except READ_ERRORS:
            self.close()
            if not opening:
                raise
            # Only disable streaming if a fresh one-shot read succeeds.
            # A disconnected device should try streaming again on reconnect.
            sample = self.parse_sample(self.shell(self.command))
            self.persistent = False
            return sample
