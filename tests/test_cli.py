# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

import io
import runpy
import unittest
from unittest.mock import patch

from android_network_monitor import cli


class CliTests(unittest.TestCase):
    def test_module_forwards_cli_exit_code(self):
        with patch.object(cli, 'main', return_value=1) as main, self.assertRaises(SystemExit) as error:
            runpy.run_module('android_network_monitor', run_name='__main__')
        main.assert_called_once_with()
        self.assertEqual(error.exception.code, 1)

    def test_dashboard_port(self):
        for args, expected in [
            ([], 8765),
            (['--web'], 8765),
            (['--port', '9000'], 9000),
            (['-p', '8080'], 8080),
            (['--web', '-p', '9000'], 9000),
        ]:
            with (
                self.subTest(args=args),
                patch.object(cli, 'Phone'),
                patch.object(cli, 'Monitor') as view,
                patch.object(cli, 'serve') as serve,
                patch('sys.stdout', new_callable=io.StringIO),
            ):
                cli.main(args)
                serve.assert_called_once_with(view.return_value, expected, False, 0.25, auto_icons=True)
                cli.Phone.return_value.close.assert_called_once_with()

    def test_terminal_mode(self):
        with (
            patch('sys.stdin.isatty', return_value=True),
            patch('sys.stdout.isatty', return_value=True),
            patch.object(cli, 'Phone'),
            patch.object(cli, 'Monitor') as view,
            patch.object(cli, 'terminal') as terminal,
        ):
            cli.main(['--terminal', '--recent', '--interval', '0.5'])
            terminal.assert_called_once_with(view.return_value, True, 0.5)

    def test_dashboard_interval(self):
        with (
            patch.object(cli, 'Phone'),
            patch.object(cli, 'Monitor') as view,
            patch.object(cli, 'serve') as serve,
        ):
            cli.main(['--interval', '1', '--no-icon-downloads'])
            serve.assert_called_once_with(view.return_value, 8765, False, 1, auto_icons=False)

    def test_demo_serves_filtered_dashboard_without_phone_or_network(self):
        with (
            patch.object(cli, 'Phone') as phone,
            patch('android_network_monitor.monitor.Resolver') as resolver,
            patch.object(cli, 'serve') as serve,
            patch('sys.stdout', new_callable=io.StringIO) as output,
        ):
            result = cli.main(['--demo', '-p', '9000', '--recent', '--interval', '1', '--filter', 'udp'])
            self.assertEqual(result, 0)
            self.assertIn('Demo mode', output.getvalue())
            view = serve.call_args.args[0]
            serve.assert_called_once_with(view, 9000, True, 1, auto_icons=False)
            data = view.snapshot()
            self.assertTrue(data['demo'])
            self.assertFalse(data['dns'])
            self.assertEqual({r['protocol'] for r in data['rows']}, {'UDP'})
            phone.assert_not_called()
            resolver.assert_not_called()

    def test_demo_rejects_non_dashboard_modes(self):
        for mode in ('--once', '--terminal', '--update-icons', '--update-apps'):
            with (
                self.subTest(mode=mode),
                patch('sys.stderr', new_callable=io.StringIO),
                self.assertRaises(SystemExit) as error,
            ):
                cli.main(['--demo', mode])
            self.assertEqual(error.exception.code, 2)

    def test_invalid_interval_fails_before_usb_access(self):
        for value in ('0', '-1', 'nan', 'inf', '0.0001'):
            with (
                self.subTest(value=value),
                patch('sys.stderr', new_callable=io.StringIO),
                patch.object(cli, 'Phone') as phone,
                self.assertRaises(SystemExit) as error,
            ):
                cli.main(['--interval', value])
            self.assertEqual(error.exception.code, 2)
            phone.assert_not_called()

    def test_once_and_redirected_terminal_print_plain_countries(self):
        for mode in ('--once', '--terminal'):
            with (
                self.subTest(mode=mode),
                patch('sys.stdout', new_callable=io.StringIO) as output,
                patch.object(cli, 'Phone') as phone,
                patch.object(cli, 'serve') as serve,
            ):
                phone.return_value.model = 'Test'
                phone.return_value.poll.return_value = (
                    {},
                    {
                        ('42', 'TCP', '1.0.1.0', 443, 'local', '1'): 'Established',
                        ('42', 'UDP', '192.168.1.1', 53, 'local', '2'): 'Connected',
                    },
                    {},
                )
                cli.main([mode, '--no-dns'])
                serve.assert_not_called()
                phone.assert_called_once_with(persistent=False)
                self.assertIn('China', output.getvalue())
                self.assertIn('Local / special', output.getvalue())
                self.assertNotIn('🇨🇳', output.getvalue())

    def test_invalid_dashboard_port_fails_before_usb_access(self):
        for args in (
            ['-p', '0'],
            ['--web', '--port', '65536'],
            ['--terminal', '-p', '9000'],
            ['--once', '-p', '9000'],
            ['--update-icons', '--port', '9000'],
        ):
            with (
                self.subTest(args=args),
                patch('sys.stderr', new_callable=io.StringIO),
                patch.object(cli, 'Phone') as phone,
                self.assertRaises(SystemExit) as error,
            ):
                cli.main(args)
            self.assertEqual(error.exception.code, 2)
            phone.assert_not_called()

    def test_dns_command_line(self):
        for args, enabled in [([], True), (['--dns'], True), (['--no-dns'], False)]:
            with (
                self.subTest(args=args),
                patch.object(cli, 'Phone'),
                patch.object(cli, 'Monitor') as view,
                patch.object(cli, 'serve'),
            ):
                cli.main(['--web', *args])
                self.assertIs(view.call_args.args[2], enabled)


if __name__ == '__main__':
    unittest.main()
