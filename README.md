# Android Network Monitor

View Android TCP and connected UDP sockets over USB, with app names, remote IPs, ports, hostnames and estimated countries. No root or phone app required.

## Quick start

Install Python 3.9+ and ADB. Enable **USB debugging**, connect one Android device and approve the prompt on the phone.

```sh
adb devices -l
python3 android_network_monitor.py
```

Press **Space** to pause, **r** to toggle recent connections or **q** to quit.

| Option | Use |
| --- | --- |
| `--web` | Open [127.0.0.1:8765](http://127.0.0.1:8765/) in your browser. |
| `--once` | Print one snapshot and exit. |
| `--filter TEXT` | Filter by app, package, address, hostname or country. |
| `--no-dns` | Skip reverse DNS lookups. |
| `--update-icons` | Cache a fixed set of Google Play icons locally. Restart the dashboard to load them. |
| `--update-apps` | Refresh local app names from F-Droid and Wikidata. |

Reverse DNS sends public destination IPs to your system resolver by default. Hostnames may differ from visited sites. Socket sampling can miss short connections and requires Android to allow ADB access to the socket tables.

[MIT license](LICENSE) · © 2026 Ayoub Zaki <ayoub.zaki@embetrix.com> · [Third-party data](data/NOTICE.md)
