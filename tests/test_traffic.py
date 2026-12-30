# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

import unittest
from unittest.mock import Mock, patch

from android_network_monitor import monitor
from android_network_monitor.traffic import Traffic, parse_counters, traffic_line

WIFI = ('wifi', 'wlan0')
SECOND = ('wifi', 'wlan1')
MOBILE = ('mobile', 'rmnet_data1')


class TrafficTests(unittest.TestCase):
    def test_only_read_wifi_and_mobile_data_interfaces(self):
        names = [
            'wlan0',
            'wlan1',
            'rmnet_data1',
            'rmnet0',
            'ccmni2',
            'rmnet_ipa0',
            'ipsec0',
            'lo',
            'tun0',
            'v4-wlan0',
            'dummy0',
        ]
        text = ''.join(f' {name}: 123 1 0 0 0 0 0 0 456 2 0 0 0 0 0 0\n' for name in names)
        text += 'wifi2: 100 1\npdp1: 123 1 0 0 0 0 0 0 bad 2 0 0 0 0 0 0\n'
        expected = [WIFI, SECOND, MOBILE, ('mobile', 'rmnet0'), ('mobile', 'ccmni2')]
        self.assertEqual(parse_counters(text), dict.fromkeys(expected, (123, 456)))
        self.assertEqual(parse_counters('Permission denied'), {})

    def test_actual_elapsed_time_and_group_totals(self):
        traffic = Traffic(0.25)
        first = traffic.update({WIFI: (100, 200), SECOND: (0, 0), MOBILE: (0, 500)}, 5)
        self.assertIsNone(first['all']['down'])
        self.assertEqual(first['all']['received'], 0)
        self.assertIn('NA', traffic_line(first))
        counters = {WIFI: (500100, 300), SECOND: (100000, 200), MOBILE: (25000, 1700)}
        stats = traffic.update(counters, 5.5)
        self.assertEqual(stats['wifi']['down'], 1200000)
        self.assertEqual(stats['mobile']['up'], 2400)
        self.assertEqual(stats['all']['received'], 625000)
        self.assertEqual(stats['all']['sent'], 1500)
        self.assertEqual(traffic_line(stats), '↓ 1.25 MB/s  ↑ 3.00 KB/s  |  Session ↓ 625.00 KB  ↑ 1.50 KB')
        idle = traffic.update(counters, 6)
        self.assertEqual(idle['all']['down'], 0)
        self.assertEqual(idle['all']['received'], 625000)

    def test_resets_new_interfaces_and_gaps_do_not_inflate_totals(self):
        traffic = Traffic(0.25)
        traffic.update({WIFI: (1000, 1000), SECOND: (40, 100)}, 0)
        changed = traffic.update({WIFI: (0, 0), SECOND: (44, 101), MOBILE: (50000, 500)}, 1)
        self.assertEqual(changed['all']['down'], 4)
        self.assertIsNone(changed['mobile']['down'])
        missing = traffic.update({}, 2)
        self.assertFalse(missing['all']['available'])
        self.assertIsNone(missing['wifi']['down'])
        returned = traffic.update({WIFI: (9000, 500)}, 3)
        self.assertIsNone(returned['wifi']['down'])
        resumed = traffic.update({WIFI: (19000, 500)}, 60)
        self.assertIsNone(resumed['all']['down'])
        live = traffic.update({WIFI: (19010, 510)}, 61)
        self.assertEqual(live['all']['received'], 14)
        self.assertEqual(live['all']['sent'], 11)

    def test_slow_configured_interval(self):
        traffic = Traffic(5)
        traffic.update({WIFI: (1000, 200)}, 1)
        self.assertEqual(traffic.update({WIFI: (2200, 300)}, 7)['wifi']['down'], 200)

    def test_monitor_ignores_socket_filters_and_restarts_after_disconnect(self):
        phone = Mock(model='Test')

        def sample(rx):
            return {}, {('42', 'TCP', '192.0.2.1', 443, 'local', '1'): 'Established'}, {WIFI: (rx, 0)}

        phone.poll.side_effect = [sample(100), sample(130), EOFError(), sample(900), sample(950)]
        view = monitor.Monitor(phone, query='no match', dns=False)
        with patch.object(monitor.time, 'monotonic', side_effect=[1, 1.25, 2, 2.25]):
            view.snapshot()
            data = view.snapshot()
            self.assertEqual(data['rows'], [])
            self.assertEqual(data['traffic']['all']['down'], 120)
            with self.assertRaises(EOFError):
                view.snapshot()
            self.assertIsNone(view.snapshot()['traffic']['all']['down'])
            self.assertEqual(view.snapshot()['traffic']['all']['received'], 80)


if __name__ == '__main__':
    unittest.main()
