# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

import unittest
from unittest.mock import Mock, patch

from android_network_monitor import adb, destinations, monitor, terminal
from android_network_monitor.demo import DemoPhone


class MonitorTests(unittest.TestCase):
    def test_demo_socket_churn_and_interface_rates(self):
        view = monitor.Monitor(DemoPhone())
        with patch.object(monitor.time, 'monotonic', return_value=0) as clock:
            first = view.snapshot()
            clock.return_value = 1
            second = view.snapshot()
            clock.return_value = 5
            later = view.snapshot()
            clock.return_value = 65
            expired = view.snapshot()

        rows = first['rows']
        self.assertEqual(len(rows), 20)
        for sample in (first, later, expired):
            self.assertEqual([r['app'] for r in sample['rows'][:3]], ['Fatbit'] * 3)
            self.assertTrue(all(r['active'] for r in sample['rows'][:3]))
        self.assertEqual(len({r['app'] for r in rows}), 13)
        self.assertEqual(len({r['local_port'] for r in rows}), len(rows))
        self.assertEqual({r['protocol'] for r in rows}, {'TCP', 'UDP'})
        self.assertEqual({':' in r['ip'] for r in rows}, {True, False})
        self.assertGreaterEqual(len({r['country_code'] for r in rows}), 7)
        self.assertEqual(sum(r['country_code'] == 'CA' for r in rows), 1)
        traffic = second['traffic']
        for field in ('down', 'up', 'received', 'sent'):
            self.assertGreater(traffic['wifi'][field], 0)
            self.assertGreater(traffic['mobile'][field], 0)
            self.assertEqual(traffic['all'][field], traffic['wifi'][field] + traffic['mobile'][field])
        closed = {r['local_port'] for r in later['rows'] if not r['active']}
        self.assertTrue(closed)
        self.assertTrue(closed.isdisjoint(r['local_port'] for r in expired['rows']))

    def test_demo_hostnames_are_searchable_offline(self):
        with patch.object(monitor, 'Resolver') as resolver:
            data = monitor.Monitor(DemoPhone(), 'sync.fatbit.example').snapshot()
            self.assertEqual([r['app'] for r in data['rows']], ['Fatbit'] * 3)
            hidden = monitor.Monitor(DemoPhone(), 'sync.fatbit.example', dns=False).snapshot()
            self.assertEqual(hidden['rows'], [])
            resolver.assert_not_called()

    def test_flag_and_country_name(self):
        self.assertEqual(destinations.country_label('DE'), '🇩🇪 Germany')
        self.assertEqual(destinations.country_label('Local / special'), 'Local / special')
        self.assertEqual(destinations.country_label('Unknown'), 'Unknown')
        phone = Mock(model='Test')
        phone.poll.return_value = ({}, {('42', 'TCP', '1.0.1.0', 443, 'local', '1'): 'Established'}, {})
        data = monitor.Monitor(phone, 'CN', dns=False).snapshot()
        self.assertEqual(data['rows'][0]['country'], '🇨🇳 China')
        for width in (80, 250):
            output = '\n'.join(terminal.text_lines(data, False, width))
            self.assertIn('China', output)
            self.assertNotIn('🇨🇳', output)
            self.assertNotIn('CN', output)
        self.assertEqual(data['rows'][0]['country'], '🇨🇳 China')

    def test_missing_values_in_console(self):
        phone = Mock(model='Test')
        phone.poll.return_value = ({}, {('42', 'TCP', '192.168.1.1', 443, 'local', '1'): 'Established'}, {})
        data = monitor.Monitor(phone, dns=False).snapshot()
        header, row = terminal.text_lines(data, False, 300)
        for field in ('PACKAGE', 'LOCAL PORT', 'NETWORK', 'ASN'):
            self.assertEqual(row[header.index(field) :].split()[0], 'NA')

    @patch('android_network_monitor.destinations.socket.gethostbyaddr')
    def test_network_filter_and_console_without_dns(self, resolve):
        phone = Mock(model='Test')
        sockets = {
            ('42', 'TCP', ip, 443, 'local', '1'): 'Established'
            for ip in ('52.95.110.1', '1.1.1.1', '192.168.1.1')
        }
        phone.poll.return_value = ({'42': ('org.test',)}, sockets, {})
        for query in ('aws', 'As16509', '16509', 'amazon.com'):
            data = monitor.Monitor(phone, query, dns=False).snapshot()
            self.assertEqual([r['ip'] for r in data['rows']], ['52.95.110.1'])
            for width in (79, 300):
                text = '\n'.join(terminal.text_lines(data, False, width))
                self.assertIn('AWS (Amazon.com, Inc.)', text)
                self.assertIn('AS16509', text)
        resolve.assert_not_called()

    @patch('android_network_monitor.destinations.socket.gethostbyaddr')
    def test_dns_default_opt_out_and_cache(self, resolve):
        phone = Mock(model='Test')
        sockets = {('42', 'TCP', ip, 443, 'local', '1'): 'Established' for ip in ('1.0.0.1', '10.0.0.1')}
        phone.poll.return_value = ({'42': ('one',)}, sockets, {})
        offline = monitor.Monitor(phone, 'AU', dns=False).snapshot()
        self.assertEqual(len(offline['rows']), 1)
        self.assertEqual(offline['rows'][0]['hostname'], 'DNS off')
        resolve.assert_not_called()
        resolve.return_value = ('Server.Example.', [], [])
        view = monitor.Monitor(phone, 'server.example')
        for width in (80, 250):
            data = view.snapshot(wait=True)
            self.assertEqual(len(data['rows']), 1)
            text = '\n'.join(terminal.text_lines(data, False, width))
            self.assertIn('server.example', text)
            self.assertIn('Australia', text)
            self.assertNotIn('🇦🇺', text)
        resolve.assert_called_once_with('1.0.0.1')

    def test_package_index(self):
        apps = adb.package_index('package:x uid:1,2\npackage:y uid:2\npackage:y uid:2')
        self.assertEqual(apps, {'1': ('x',), '2': ('x', 'y')})
        self.assertEqual(monitor.describe(apps['1'], {})[1], 'x')
        self.assertEqual(monitor.describe((), {})[0], 'Unmapped UID')

    def test_local_ports_and_times_follow_individual_sockets(self):
        phone = Mock(model='Test')
        first = ('42', 'TCP', '192.0.2.1', 443, '0100000A:C000', '1')
        second = ('42', 'TCP', '192.0.2.1', 443, '0100000A:C001', '2')
        apps = {'42': ('org.test',)}
        phone.poll.side_effect = [
            (apps, {first: 'SYN sent'}, {}),
            (apps, {first: 'Established', second: 'Established'}, {}),
            (apps, {second: 'Established'}, {}),
            (apps, {}, {}),
        ]
        view = monitor.Monitor(phone, dns=False)
        stamps = ['23:59:58', '00:00:02', '00:00:05', '00:01:03']
        with (
            patch.object(monitor.time, 'monotonic', side_effect=[0, 4, 7, 65]),
            patch.object(monitor.time, 'strftime', side_effect=stamps),
        ):
            self.assertEqual(view.snapshot()['rows'][0]['duration'], 0)
            both = view.snapshot()
            one = view.snapshot()
            expired = view.snapshot()
        self.assertEqual({r['local_port'] for r in both['rows']}, {'49152', '49153'})
        active, past = one['rows']
        self.assertEqual(
            (active['local_port'], active['first_seen'], active['duration']), ('49153', '00:00:02', 3)
        )
        self.assertEqual((past['first_seen'], past['seen'], past['duration']), ('23:59:58', '00:00:02', 4))
        self.assertEqual([r['local_port'] for r in expired['rows']], ['49153'])
        for width in (79, 250):
            output = '\n'.join(terminal.text_lines(one, True, width))
            for value in ('49152', '49153', '23:59:58', 'Last seen 00:00:02', '0:00:04'):
                self.assertIn(value, output)

    def test_search_only_matches_connection_fields(self):
        phone = Mock(model='Test')
        key = ('42', 'TCP', '192.0.2.1', 443, '0100000A:C001', '1')
        phone.poll.return_value = ({'42': ('org.test',)}, {key: 'Established'}, {})
        for query in ('TRUE', 'org.test', '49153', 'tcp', '443'):
            with self.subTest(query=query):
                view = monitor.Monitor(phone, query, dns=False)
                self.assertEqual(bool(view.snapshot()['rows']), query != 'TRUE')
        phone.poll.return_value = ({}, {}, {})
        view.query = 'false'
        self.assertEqual(view.snapshot()['rows'], [])

    def test_search_shared_label_and_expiration(self):
        phone = Mock(model='Test')
        key = ('42', 'TCP', '192.0.2.1', 443, 'local', '1')
        apps = {'42': ('one', 'two')}
        phone.poll.side_effect = [(apps, {key: 'Established'}, {}), ({}, {}, {}), ({}, {}, {})]
        view = monitor.Monitor(phone, 'EXAMPLE', dns=False)
        view.names = {'one': 'Example'}
        with patch.object(monitor.time, 'monotonic', side_effect=[0, 5, 61]):
            current = view.snapshot()
            self.assertEqual(current['rows'][0]['app'], 'Shared UID')
            for width in (80, 200):
                output = '\n'.join(terminal.text_lines(current, False, width))
                self.assertIn('Example', output)
                self.assertIn('two', output)
            past = view.snapshot()
            self.assertFalse(past['rows'][0]['active'])
            self.assertEqual(terminal.text_lines(past, False, 80), ['No matching connections.'])
            self.assertIn('Last seen', '\n'.join(terminal.text_lines(past, True, 80)))
            self.assertEqual(view.snapshot()['rows'], [])


if __name__ == '__main__':
    unittest.main()
