# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

import io
import unittest
from unittest.mock import Mock, patch

from android_network_monitor import adb, cli, destinations, monitor, sockets, terminal


class MonitorTests(unittest.TestCase):
    def test_dashboard_port(self):
        for args, expected in [([], 8765), (['--web'], 8765), (['--port', '9000'], 9000),
                               (['-p', '8080'], 8080), (['--web', '-p', '9000'], 9000)]:
            with self.subTest(args=args), patch('sys.argv', ['monitor', *args]), \
                    patch.object(cli, 'Phone'), patch.object(cli, 'Monitor') as view, \
                    patch.object(cli, 'serve') as serve, patch('sys.stdout', new_callable=io.StringIO):
                cli.main()
                serve.assert_called_once_with(view.return_value, expected, False, 0.25, auto_icons=True)
                cli.Phone.return_value.close.assert_called_once_with()

    def test_terminal_mode(self):
        with patch('sys.argv', ['monitor', '--terminal', '--recent', '--interval', '0.5']), \
                patch('sys.stdin.isatty', return_value=True), patch('sys.stdout.isatty', return_value=True), \
                patch.object(cli, 'Phone'), patch.object(cli, 'Monitor') as view, \
                patch.object(cli, 'terminal') as terminal:
            cli.main()
            terminal.assert_called_once_with(view.return_value, True, 0.5)

    def test_dashboard_interval(self):
        with patch('sys.argv', ['monitor', '--interval', '1', '--no-icon-downloads']), patch.object(cli, 'Phone'), \
                patch.object(cli, 'Monitor') as view, patch.object(cli, 'serve') as serve:
            cli.main()
            serve.assert_called_once_with(view.return_value, 8765, False, 1, auto_icons=False)

    def test_invalid_interval_fails_before_usb_access(self):
        for value in ('0', '-1', 'nan', 'inf', '0.0001'):
            with self.subTest(value=value), patch('sys.argv', ['monitor', '--interval', value]), \
                    patch('sys.stderr', new_callable=io.StringIO), patch.object(cli, 'Phone') as phone, \
                    self.assertRaises(SystemExit) as error:
                cli.main()
            self.assertEqual(error.exception.code, 2)
            phone.assert_not_called()

    def test_once_and_redirected_terminal_print_plain_countries(self):
        for mode in ('--once', '--terminal'):
            with self.subTest(mode=mode), patch('sys.argv', ['monitor', mode, '--no-dns']), \
                    patch('sys.stdout', new_callable=io.StringIO) as output, \
                    patch.object(cli, 'Phone') as phone, patch.object(cli, 'serve') as serve:
                phone.return_value.model = 'Test'
                phone.return_value.poll.return_value = ({}, {
                    ('42', 'TCP', '1.0.1.0', 443, 'local', '1'): 'Established',
                    ('42', 'UDP', '192.168.1.1', 53, 'local', '2'): 'Connected',
                }, {})
                cli.main()
                serve.assert_not_called()
                phone.assert_called_once_with(persistent=False)
                self.assertIn('China', output.getvalue())
                self.assertIn('Local / special', output.getvalue())
                self.assertNotIn('🇨🇳', output.getvalue())

    def test_invalid_dashboard_port_fails_before_usb_access(self):
        for args in (['-p', '0'], ['--web', '--port', '65536'], ['--terminal', '-p', '9000'],
                     ['--once', '-p', '9000'], ['--update-icons', '--port', '9000']):
            with self.subTest(args=args), patch('sys.argv', ['monitor', *args]), \
                    patch('sys.stderr', new_callable=io.StringIO), patch.object(cli, 'Phone') as phone, \
                    self.assertRaises(SystemExit) as error:
                cli.main()
            self.assertEqual(error.exception.code, 2)
            phone.assert_not_called()

    def test_dns_command_line(self):
        for args, enabled in [([], True), (['--dns'], True), (['--no-dns'], False)]:
            with self.subTest(args=args), patch('sys.argv', ['monitor', '--web', *args]), \
                    patch.object(cli, 'Phone'), patch.object(cli, 'Monitor') as view, \
                    patch.object(cli, 'serve'):
                cli.main()
                self.assertIs(view.call_args.args[2], enabled)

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

    def test_country_table_and_nonpublic_addresses(self):
        for ip in ('1.0.0.0', '1.0.0.255'):
            self.assertIn('AU', destinations.classify(ip)[0])
        self.assertIn('CN', destinations.classify('1.0.1.0')[0])
        self.assertTrue(destinations.classify('2001:4860:4860::8888')[1])
        self.assertNotIn(destinations.classify('2001:4860:4860::8888')[0], ('Unknown', 'Unavailable'))
        for ip in ('192.168.1.1', 'fc00::1', 'fe80::1', '224.0.0.1', 'ff02::1'):
            self.assertFalse(destinations.classify(ip)[1])
            self.assertEqual(destinations.network_info(ip), ('', '', ''))

    def test_missing_values_in_console(self):
        phone = Mock(model='Test')
        phone.poll.return_value = ({}, {('42', 'TCP', '192.168.1.1', 443, 'local', '1'): 'Established'}, {})
        data = monitor.Monitor(phone, dns=False).snapshot()
        header, row = terminal.text_lines(data, False, 300)
        for field in ('PACKAGE', 'LOCAL PORT', 'NETWORK', 'ASN'):
            self.assertEqual(row[header.index(field):].split()[0], 'NA')

    def test_offline_networks_and_unmapped_ranges(self):
        examples = [
            ('1.1.1.1', 'AS13335', 'Cloudflare'),
            ('2606:4700:4700::1111', 'AS13335', 'Cloudflare'),
            ('2001:4860:4860::8888', 'AS15169', 'Google'),
            ('157.240.1.35', 'AS32934', 'Meta'),
            ('52.95.110.1', 'AS16509', 'AWS'),
            ('47.88.0.1', 'AS45102', 'Alibaba Cloud'),
        ]
        for ip, number, name in examples:
            with self.subTest(ip=ip):
                asn, organization, network = destinations.network_info(ip)
                self.assertEqual((asn, network), (number, name))
                self.assertTrue(organization)
        self.assertEqual(destinations.network_info('1.0.1.0'), ('', '', 'Unknown'))

    def test_network_fallback_and_cache(self):
        self.addCleanup(destinations.network_info.cache_clear)
        destinations.network_info.cache_clear()
        with patch.object(destinations, 'asn_database') as database:
            database.return_value.get.return_value = {
                'autonomous_system_number': 12345, 'autonomous_system_organization': 'Example Network'}
            for _ in range(2):
                self.assertEqual(destinations.network_info('8.8.4.4'),
                                 ('AS12345', 'Example Network', 'Example Network'))
            database.return_value.get.assert_called_once_with('8.8.4.4')
            database.return_value = None
            self.assertEqual(destinations.network_info('8.8.8.8'), ('', '', 'Unavailable'))
            self.assertEqual(destinations.classify('8.8.8.8'), ('US', True))

    @patch('android_network_monitor.destinations.socket.gethostbyaddr')
    def test_network_filter_and_console_without_dns(self, resolve):
        phone = Mock(model='Test')
        sockets = {('42', 'TCP', ip, 443, 'local', '1'): 'Established'
                   for ip in ('52.95.110.1', '1.1.1.1', '192.168.1.1')}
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
        sockets = {('42', 'TCP', ip, 443, 'local', '1'): 'Established'
                   for ip in ('1.0.0.1', '10.0.0.1')}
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

    @patch('android_network_monitor.destinations.socket.gethostbyaddr')
    def test_missing_or_invalid_ptr(self, resolve):
        resolve.side_effect = [OSError(), ('bad\x1b[2J', [], [])]
        for _ in range(2):
            self.assertEqual(destinations.reverse_dns('1.0.0.1'), 'NA')

    def test_endpoints(self):
        for addr, expected in [('016433C6', '198.51.100.1'),
                               ('0000000000000000FFFF0000016433C6', '198.51.100.1'),
                               ('B80D0120000000000000000001000000', '2001:db8::1')]:
            with self.subTest(addr=addr):
                ip, port = sockets.endpoint(addr + ':01BB')
                self.assertEqual((str(ip), port), (expected, 443))

    def test_socket_selection(self):
        data = ' sl local_address remote_address\n' * len(sockets.TABLES)
        for ip, state in [('00000000', '07'), ('0100007F', '01'), ('016433C6', '01')]:
            data += f'0: 00000000:2000 {ip}:01BB {state} 0 0 0 123 0 456\n'
        rows = sockets.parse(data)
        self.assertEqual(len(rows), 1)
        self.assertEqual(next(iter(rows))[:4], ('123', 'UDP', '198.51.100.1', 443))
        with self.assertRaises(RuntimeError):
            sockets.parse(' sl local_address remote_address\n')
        with self.assertRaises(RuntimeError):
            sockets.parse(data + ' sl local_address remote_address\n')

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
        phone.poll.side_effect = [(apps, {first: 'SYN sent'}, {}),
                                  (apps, {first: 'Established', second: 'Established'}, {}),
                                  (apps, {second: 'Established'}, {}), (apps, {}, {})]
        view = monitor.Monitor(phone, dns=False)
        stamps = ['23:59:58', '00:00:02', '00:00:05', '00:01:03']
        with patch.object(monitor.time, 'monotonic', side_effect=[0, 4, 7, 65]), \
                patch.object(monitor.time, 'strftime', side_effect=stamps):
            self.assertEqual(view.snapshot()['rows'][0]['duration'], 0)
            both = view.snapshot()
            one = view.snapshot()
            expired = view.snapshot()
        self.assertEqual({r['local_port'] for r in both['rows']}, {'49152', '49153'})
        active, past = one['rows']
        self.assertEqual((active['local_port'], active['first_seen'], active['duration']),
                         ('49153', '00:00:02', 3))
        self.assertEqual((past['first_seen'], past['seen'], past['duration']),
                         ('23:59:58', '00:00:02', 4))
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
