# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

import io
import unittest
from unittest.mock import Mock, call, patch

from adbutils import AdbError, AdbTimeout, ShellReturn

from android_network_monitor import adb as monitor


MODEL = 'getprop ro.product.model'
PACKAGES = 'pm list packages -U'
SOCKETS = (
    ' sl local_address rem_address\n'
    ' 0: 0100007F:2000 016433C6:01BB 01 0 0 0 10001 0 123\n'
    ' sl local_address remote_address\n'
    ' sl local_address rem_address\n'
    ' sl local_address remote_address\n'
)
LIVE = SOCKETS + monitor.COUNTER_MARK + '\n wlan0: 700 1 0 0 0 0 0 0 120 1 0 0 0 0 0 0\n'
FRAME = LIVE.encode() + monitor.END_SAMPLE + b'\n'


class PhoneTests(unittest.TestCase):
    def setUp(self):
        client = patch.object(monitor, 'AdbClient', autospec=True)
        self.factory = client.start()
        self.addCleanup(client.stop)
        self.client = self.factory.return_value
        self.connection = self.client.make_connection.return_value.__enter__.return_value
        self.connection.read_string_block.return_value = 'usb-123'
        self.shell = self.client.device.return_value.shell2
        self.shell.side_effect = self.respond
        self.open_stream = self.client.device.return_value.shell
        self.stream = self.open_stream.return_value
        self.stream.conn.makefile.side_effect = lambda mode: io.BytesIO(FRAME)

    @staticmethod
    def respond(command, **kwargs):
        responses = {MODEL: 'Test phone\n', PACKAGES: 'package:org.test uid:10001\n',
                     monitor.COMMAND: LIVE, monitor.SOCKET_COMMAND: SOCKETS}
        return ShellReturn(command, 0, stdout=responses[command])

    def test_selects_usb_once_and_reuses_device_and_packages(self):
        phone = monitor.Phone()
        self.assertEqual(phone.model, 'Test phone')
        self.factory.assert_called_once_with(host='127.0.0.1', port=5037, socket_timeout=6)
        self.connection.send_command.assert_called_once_with('host-usb:get-serialno')
        self.connection.check_okay.assert_called_once_with()
        with patch.object(monitor.time, 'monotonic', return_value=100) as clock:
            apps, rows, counters = phone.poll()
            self.assertEqual(counters, {('wifi', 'wlan0'): (700, 120)})
            self.assertEqual(apps['10001'], ('org.test',))
            self.assertEqual(next(iter(rows))[:4], ('10001', 'TCP', '198.51.100.1', 443))
            clock.return_value = 159
            phone.poll()
            clock.return_value = 160
            phone.poll()
        self.client.device.assert_called_once_with(serial='usb-123')
        self.open_stream.assert_called_once_with(monitor.POLL_COMMAND, stream=True)
        self.stream.conn.settimeout.assert_called_once_with(monitor.ADB_TIMEOUT)
        self.assertEqual(self.stream.conn.sendall.call_args_list, [call(b'\n')]*3)
        phone.close()
        phone.close()
        self.stream.close.assert_called_once_with()
        commands = [MODEL, PACKAGES, PACKAGES]
        self.assertEqual(self.shell.call_args_list, [call(cmd, timeout=6, v2=True) for cmd in commands])

    def test_once_reads_all_tables_without_opening_a_stream(self):
        phone = monitor.Phone(persistent=False)
        self.assertEqual(len(phone.poll()[1]), 1)
        self.open_stream.assert_not_called()
        self.shell.assert_called_with('cat /proc/net/tcp /proc/net/tcp6 /proc/net/udp /proc/net/udp6',
                                     timeout=6, v2=True)

    def test_denied_traffic_counters_do_not_hide_sockets(self):
        frame = (SOCKETS + monitor.COUNTER_MARK + '\n').encode() + monitor.END_SAMPLE + b'\n'
        self.stream.conn.makefile.side_effect = [io.BytesIO(frame)]
        phone = monitor.Phone()
        _, rows, counters = phone.poll()
        self.assertEqual(len(rows), 1)
        self.assertEqual(counters, {})
        self.assertTrue(phone.persistent)

    def test_malformed_stream_on_startup_uses_complete_fallback_sample(self):
        self.stream.conn.makefile.side_effect = [io.BytesIO(monitor.END_SAMPLE + b'\n')]
        phone = monitor.Phone()
        _, rows, counters = phone.poll()
        self.assertFalse(phone.persistent)
        self.assertEqual(len(rows), 1)
        self.assertEqual(counters, {('wifi', 'wlan0'): (700, 120)})

    def test_stream_fallback_only_after_successful_one_shot(self):
        phone = monitor.Phone()
        self.open_stream.side_effect = AdbError('stream unsupported')
        for _ in range(2):
            self.assertEqual(len(phone.poll()[1]), 1)
        self.open_stream.assert_called_once()
        self.assertEqual(self.shell.call_args_list[-2:], [call(monitor.COMMAND, timeout=6, v2=True)]*2)

    def test_disconnect_during_startup_retries_stream_after_reconnect(self):
        phone = monitor.Phone()
        self.stream.conn.makefile.side_effect = [io.BytesIO(FRAME[:-1]), io.BytesIO(FRAME)]
        self.shell.side_effect = [self.respond(PACKAGES), AdbError('offline')]
        with self.assertRaises(AdbError):
            phone.poll()
        self.stream.close.assert_called_once_with()
        self.assertEqual(len(phone.poll()[1]), 1)
        self.assertEqual(self.open_stream.call_count, 2)

    def test_incomplete_stream_never_yields_partial_snapshot(self):
        phone = monitor.Phone()
        self.stream.conn.makefile.side_effect = [
            io.BytesIO(FRAME.replace(b'\n', b'\r\n')),
            io.BytesIO(SOCKETS.encode()),
        ]
        self.assertEqual(len(phone.poll()[1]), 1)
        with self.assertRaises(EOFError):
            phone.poll()
        self.stream.close.assert_called_once_with()
        self.assertIsNone(phone.stream)
        replacement = Mock()
        replacement.conn.makefile.return_value = io.BytesIO(FRAME)
        self.open_stream.return_value = replacement
        self.assertEqual(len(phone.poll()[1]), 1)
        self.assertIs(phone.stream, replacement)

    def test_usb_selection_failure_never_falls_back_to_another_transport(self):
        for message in ('no devices found', 'more than one device', 'device unauthorized'):
            with self.subTest(message=message):
                self.connection.check_okay.side_effect = AdbError(message)
                with self.assertRaisesRegex(AdbError, message):
                    monitor.Phone()
        self.client.device.assert_not_called()

    def test_no_serial_never_selects_default_device(self):
        for serial in ('', 'unknown'):
            self.connection.read_string_block.return_value = serial
            with self.assertRaisesRegex(RuntimeError, 'USB serial'):
                monitor.Phone()
        self.client.device.assert_not_called()

    def test_nonzero_shell_exit_reports_stderr(self):
        phone = monitor.Phone()
        self.shell.side_effect = None
        self.shell.return_value = ShellReturn(PACKAGES, 1, stderr='Permission denied\n')
        with self.assertRaisesRegex(RuntimeError, 'Permission denied'):
            phone.poll()

    def test_legacy_shell_combined_output(self):
        self.shell.side_effect = None
        self.shell.return_value = ShellReturn(MODEL, 0, output='Legacy phone\r\n')
        self.assertEqual(monitor.Phone().model, 'Legacy phone')

    def test_recovers_on_original_serial_after_interrupted_read(self):
        phone = monitor.Phone()
        phone.poll()
        for error in (AdbTimeout('timeout'), AdbError('device offline'), EOFError('short read')):
            with self.subTest(error=error):
                self.stream.conn.makefile.side_effect = error
                with self.assertRaises(monitor.READ_ERRORS):
                    phone.poll()
                self.assertIsNone(phone.stream)
                self.stream.conn.makefile.side_effect = lambda mode: io.BytesIO(FRAME)
                self.assertEqual(len(phone.poll()[1]), 1)
        self.client.device.assert_called_once_with(serial='usb-123')


if __name__ == '__main__':
    unittest.main()
