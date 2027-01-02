# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

import queue
import unittest
from unittest.mock import patch

from android_network_monitor import destinations


class DestinationTests(unittest.TestCase):
    def test_country_table_and_nonpublic_addresses(self):
        for ip in ('1.0.0.0', '1.0.0.255'):
            self.assertIn('AU', destinations.classify(ip)[0])
        self.assertIn('CN', destinations.classify('1.0.1.0')[0])
        self.assertTrue(destinations.classify('2001:4860:4860::8888')[1])
        self.assertNotIn(destinations.classify('2001:4860:4860::8888')[0], ('Unknown', 'Unavailable'))
        for ip in ('192.168.1.1', 'fc00::1', 'fe80::1', '224.0.0.1', 'ff02::1'):
            self.assertFalse(destinations.classify(ip)[1])
            self.assertEqual(destinations.network_info(ip), ('', '', ''))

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
                'autonomous_system_number': 12345,
                'autonomous_system_organization': 'Example Network',
            }
            for _ in range(2):
                self.assertEqual(
                    destinations.network_info('8.8.4.4'), ('AS12345', 'Example Network', 'Example Network')
                )
            database.return_value.get.assert_called_once_with('8.8.4.4')
            database.return_value = None
            self.assertEqual(destinations.network_info('8.8.8.8'), ('', '', 'Unavailable'))
            self.assertEqual(destinations.classify('8.8.8.8'), ('US', True))

    @patch('android_network_monitor.destinations.socket.gethostbyaddr')
    def test_missing_or_invalid_ptr(self, resolve):
        resolve.side_effect = [OSError(), ('bad\x1b[2J', [], [])]
        for _ in range(2):
            self.assertEqual(destinations.reverse_dns('1.0.0.1'), 'NA')

    @patch.object(destinations, 'reverse_dns', return_value='new.example')
    def test_expired_hostname_remains_visible_until_refresh_completes(self, resolve):
        ip = '1.1.1.1'
        resolver = destinations.Resolver()
        # Hold the condition so the worker cannot publish between live samples.
        with resolver.ready:
            resolver.results[ip] = (0, 'old.example')
            self.assertEqual(resolver.lookup({ip})[ip], 'old.example')
            self.assertEqual(resolver.lookup({ip})[ip], 'old.example')
        self.assertEqual(resolver.lookup({ip}, wait=True)[ip], 'new.example')
        self.assertEqual(resolver.lookup({ip})[ip], 'new.example')
        resolve.assert_called_once_with(ip)

    def test_full_dns_queue_preserves_cached_results(self):
        resolver = destinations.Resolver()
        resolver.results['1.1.1.1'] = (0, 'old.example')
        resolver.results['8.8.8.8'] = (0, 'NA')
        with patch.object(resolver.work, 'put_nowait', side_effect=queue.Full):
            self.assertEqual(
                resolver.lookup({'1.1.1.1', '8.8.8.8', '8.8.4.4'}),
                {'1.1.1.1': 'old.example', '8.8.8.8': 'NA', '8.8.4.4': '…'},
            )
        self.assertFalse(resolver.pending)


if __name__ == '__main__':
    unittest.main()
