# SPDX-FileCopyrightText: 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>
# SPDX-License-Identifier: MIT

"""Run the monitor with python -m android_network_monitor."""

from .cli import main

if __name__ == '__main__':
    raise SystemExit(main())
