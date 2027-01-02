# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

"""Simulate Android socket tables and interface counters entirely offline."""

from __future__ import annotations

import time
from math import sin

from .adb import Sample

FATBIT = 'kp.chollima.lastbeat'

# The first app showcases grouping. Hostnames are illustrative, and IPs are
# only looked up in the bundled country and ASN databases.
# Package, remote IP, hostname, protocol, port and parallel sockets.
CONNECTIONS = (
    (FATBIT, '175.45.177.42', 'sync.fatbit.example', 'TCP', 443, 3),
    ('com.discord', '162.159.135.232', 'gateway.discord.gg', 'TCP', 443, 1),
    ('com.google.android.gm', '2a00:1450:4001:c21::bc', 'mail.google.com', 'TCP', 443, 1),
    ('com.android.chrome', '2404:6800:4003:c02::8b', 'www.google.com', 'TCP', 443, 2),
    ('com.google.android.apps.maps', '142.250.185.14', 'maps.googleapis.com', 'UDP', 443, 1),
    ('com.google.android.gms', '2a00:1450:4001:c1f::bc', 'mtalk.google.com', 'TCP', 5228, 1),
    ('com.instagram.android', '157.240.1.35', 'i.instagram.com', 'TCP', 443, 2),
    ('com.facebook.orca', '157.240.1.13', 'edge-mqtt.facebook.com', 'UDP', 443, 1),
    ('com.reddit.frontpage', '52.64.10.12', 'oauth.reddit.com', 'TCP', 443, 3),
    ('org.thoughtcrime.securesms', '18.228.14.20', 'chat.signal.org', 'TCP', 443, 1),
    ('com.spotify.music', '35.186.224.25', 'api.spotify.com', 'UDP', 443, 1),
    ('com.whatsapp', '157.240.1.60', 'chat.whatsapp.net', 'TCP', 5222, 1),
    ('com.google.android.youtube', '2a00:1450:4001:81c::200e', 'www.youtube.com', 'UDP', 443, 2),
)


class DemoPhone:
    model = 'Demo mode'
    hostnames = {ip: host for _, ip, host, *_ in CONNECTIONS}
    names = {FATBIT: 'Fatbit'}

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
        for index, (package, ip, _, protocol, port, count) in enumerate(CONNECTIONS):
            uid = str(10100 + index)
            apps[uid] = (package,)
            # Keep one connection per app and let parallel sockets go idle between bursts.
            for slot in range(count):
                if package != FATBIT and slot:
                    cycle, age = divmod(int(t) + index + slot, 20)
                    if age >= 17:
                        continue
                else:
                    cycle = int(t) // (31 + index * 7 + slot * 11)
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
