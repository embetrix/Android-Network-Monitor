# Android Network Monitor

**Who’s your Android phone talking to?**

Plug in over USB and watch where your apps connect in real time. Inspect TCP and connected UDP sockets by app, remote IP, port, hostname and estimated country. No root. Nothing to install on your phone.

<a href="img/dashboard.png"><img src="img/dashboard.png" width="75%" alt="Android Network Monitor dashboard with sample connections and destination countries"></a>

## Quick start

Use Python 3.9+ and a local ADB server. Enable **USB debugging**, connect one Android device and approve the prompt on the phone.

```sh
. ~/.venv/bin/activate
python3 -m pip install -r requirements.txt
python3 android_network_monitor.py
```

Press **Space** to pause, **r** to toggle recent connections or **q** to quit.

The dashboard counts matching sockets. Expand a grouped row to see local ports and individual times. Duration measures the time between the first and last samples of a socket. Grouped rows show the longest duration.

Run `python3 -m unittest discover -s tests` for offline tests. Set `CHROME_BIN=google-chrome` to include dashboard tests.

| Option | Use |
| --- | --- |
| `--web` | Open [127.0.0.1:8765](http://127.0.0.1:8765/) in your browser. |
| `-p PORT`, `--port PORT` | Set the local dashboard port (default `8765`). Try `--web -p 9000`. |
| `--once` | Print one snapshot and exit. |
| `--filter TEXT` | Filter by app, package, address, hostname or country. |
| `--no-dns` | Skip reverse DNS lookups. |
| `--update-icons` | Cache a fixed set of Google Play icons locally. Restart the dashboard to load them. |
| `--update-apps` | Refresh local app names from F-Droid and Wikidata. |

Reverse DNS sends public destination IPs to your system resolver by default. Hostnames may differ from visited sites. Socket sampling can miss short connections and requires Android to allow ADB access to the socket tables.

[MIT license](LICENSE) · © 2026 Ayoub Zaki <ayoub.zaki@embetrix.com> · [Third-party data](data/NOTICE.md)
