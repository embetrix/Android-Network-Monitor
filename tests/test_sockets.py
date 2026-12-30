# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

import unittest

from android_network_monitor import sockets


class SocketTests(unittest.TestCase):
    def test_endpoints(self):
        for addr, expected in [
            ('016433C6', '198.51.100.1'),
            ('0000000000000000FFFF0000016433C6', '198.51.100.1'),
            ('B80D0120000000000000000001000000', '2001:db8::1'),
        ]:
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


if __name__ == '__main__':
    unittest.main()
