# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

"""Simulate Android socket tables and interface counters entirely offline."""

from __future__ import annotations

import time
from math import sin

from .adb import Sample

# Package, remote IP, protocol, port and parallel sockets. Addresses are only
# inputs to the bundled country and ASN databases. No connections are opened.
CONNECTIONS = (
    ('com.discord', '162.159.135.232', 'TCP', 443, 1),
    ('kp.chollima.lastbeat', '175.45.177.42', 'TCP', 443, 3),
    ('com.google.android.gm', '2a00:1450:4001:c21::bc', 'TCP', 443, 1),
    ('com.android.chrome', '2606:4700:4700::1111', 'TCP', 443, 2),
    ('com.google.android.apps.maps', '142.250.185.14', 'UDP', 443, 1),
    ('com.google.android.gms', '2a00:1450:4001:c1f::bc', 'TCP', 5228, 1),
    ('com.instagram.android', '157.240.1.35', 'TCP', 443, 2),
    ('com.facebook.orca', '157.240.1.13', 'UDP', 443, 1),
    ('com.reddit.frontpage', '151.101.1.140', 'TCP', 443, 3),
    ('org.thoughtcrime.securesms', '13.248.212.111', 'TCP', 443, 1),
    ('com.spotify.music', '35.186.224.25', 'UDP', 443, 1),
    ('com.whatsapp', '157.240.1.60', 'TCP', 5222, 1),
    ('com.google.android.youtube', '2a00:1450:4001:81c::200e', 'UDP', 443, 2),
)


class DemoPhone:
    model = 'Demo mode'
    names = {'kp.chollima.lastbeat': 'Fatbit'}

    def __init__(self) -> None:
        self.start = None
        self.last = 0.0
        self.counters = {('wifi', 'wlan0'): (0, 0), ('mobile', 'rmnet0'): (0, 0)}

    def poll(self) -> Sample:
        now = time.monotonic()
        if self.start is None:
            self.start = self.last = now
        t, elapsed = now - self.start, now - self.last
        self.last = now
        apps, sockets = {}, {}
        for index, (package, ip, protocol, port, count) in enumerate(CONNECTIONS):
            uid = str(10100 + index)
            apps[uid] = (package,)
            # Keep one connection per app and let parallel sockets go idle between bursts.
            for slot in range(count):
                if slot:
                    cycle, age = divmod(int(t) + index + slot, 20)
                    if age >= 17:
                        continue
                else:
                    cycle = int(t) // (31 + index * 7)
                local = 40000 + index * 1000 + slot * 100 + cycle % 100
                key = (uid, protocol, ip, port, f'0100000A:{local:04X}', str(local))
                sockets[key] = 'Connected' if protocol == 'UDP' else 'Established'

        # Vary the timing and size of bursts independently on the two interfaces.
        for key, (rx, tx) in self.counters.items():
            phase, scale = (t, 1) if key[0] == 'wifi' else (t * 1.37 + 5, 0.25)
            burst = 800_000 + 550_000 * sin(phase * 0.43)
            down = 45_000 + burst * sin(phase * 0.31) ** 12 + 240_000 * sin(phase * 0.83) ** 6
            up = 12_000 + 350_000 * sin(phase * 0.47) ** 10 + 75_000 * sin(phase * 1.21) ** 6
            self.counters[key] = (rx + int(down * scale * elapsed), tx + int(up * scale * elapsed))
        return apps, sockets, self.counters.copy()
