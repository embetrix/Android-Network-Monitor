# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

import unittest
from unittest.mock import call, patch

from adbutils import AdbError, AdbTimeout, ShellReturn

import android_network_monitor as monitor


MODEL = 'getprop ro.product.model'
PACKAGES = 'pm list packages -U'
SOCKETS = (
    'tcp\n sl local_address rem_address\n'
    ' 0: 0100007F:2000 016433C6:01BB 01 0 0 0 10001 0 123\n'
    'tcp6\n sl local_address remote_address\n'
    'udp\n sl local_address rem_address\n'
    'udp6\n sl local_address remote_address\n'
)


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

    @staticmethod
    def respond(command, **kwargs):
        responses = {MODEL: 'Test phone\n', PACKAGES: 'package:org.test uid:10001\n',
                     monitor.COMMAND: SOCKETS}
        return ShellReturn(command, 0, stdout=responses[command])

    def test_selects_usb_once_and_reuses_device_and_packages(self):
        phone = monitor.Phone()
        self.assertEqual(phone.model, 'Test phone')
        self.factory.assert_called_once_with(host='127.0.0.1', port=5037, socket_timeout=6)
        self.connection.send_command.assert_called_once_with('host-usb:get-serialno')
        self.connection.check_okay.assert_called_once_with()
        with patch.object(monitor.time, 'monotonic', return_value=100) as clock:
            apps, rows = phone.poll()
            self.assertEqual(apps['10001'], ('org.test',))
            self.assertEqual(next(iter(rows))[:4], ('10001', 'TCP', '198.51.100.1', 443))
            clock.return_value = 159
            phone.poll()
            clock.return_value = 160
            phone.poll()
        self.client.device.assert_called_once_with(serial='usb-123')
        commands = [MODEL, PACKAGES, monitor.COMMAND, monitor.COMMAND, PACKAGES, monitor.COMMAND]
        self.assertEqual(self.shell.call_args_list, [call(cmd, timeout=6, v2=True) for cmd in commands])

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
                self.shell.side_effect = error
                with self.assertRaises(monitor.READ_ERRORS):
                    phone.poll()
                self.shell.side_effect = self.respond
                self.assertEqual(len(phone.poll()[1]), 1)
        self.client.device.assert_called_once_with(serial='usb-123')


if __name__ == '__main__':
    unittest.main()
