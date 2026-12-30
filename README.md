# Android Network Monitor

**Who’s your Android phone talking to?**

Plug in over USB and watch where your apps connect in real time. Inspect TCP and connected UDP sockets by app, remote IP, port, hostname, network operator, ASN and estimated country. No root. Nothing to install on your phone.

<a href="img/dashboard.png"><img src="img/dashboard.png" width="85%" alt="Fatbit has three simulated TCP connections to 175.45.177.42 on AS131279, with North Korea highlighted on the map"></a>

## Quick start

Your host needs Python 3.9 or later.

1. Enable [Developer options](https://developer.android.com/studio/debug/dev-options) on your phone. If the menu is hidden, find **Build number** in Settings and tap it seven times.
2. Open **Developer options** and turn on **USB debugging**.
3. Connect one unlocked phone via USB. When prompted, tap **Allow** to [authorize ADB access](https://developer.android.com/tools/adb#Enabling) for your trusted host.

```sh
. ~/.venv/bin/activate
python3 -m pip install -e .
android-network-monitor
```

Open the URL printed in your terminal. The web dashboard starts by default. You can also run `python3 -m android_network_monitor`.

The dashboard counts matching sockets. Expand a grouped row to see local ports and individual times. Duration measures the time between the first and last samples of a socket. Grouped rows show the longest duration.

**Phone traffic** shows download and upload rates, a 60-second chart and session totals. Choose Wi-Fi, mobile or both. These counters cover all apps, even when you filter sockets. Totals skip long sampling gaps. Devices that hide the counters or use unrecognized interface names show `NA`.

## Options

| Option | Use |
| --- | --- |
| `--web` | Start the local dashboard (default). |
| `-p PORT`, `--port PORT` | Set the local dashboard port (default `8765`). |
| `--terminal` | Use the interactive terminal. Press **Space** to pause, **r** for recent connections or **q** to quit. |
| `--once` | Print one socket snapshot and exit. Traffic rates need two samples. |
| `--interval SECONDS` | Set the target time between live samples (default `0.25`). Use `--interval 1` for one sample per second. |
| `--filter TEXT` | Filter by app, package, IP, hostname, country, organization or ASN. Try `--filter AS13335` or `--filter AWS`. |
| `--no-dns` | Skip reverse DNS lookups. |
| `--no-icon-downloads` | Show cached icons only. |
| `--update-icons` | Optional. Preload or refresh the entire [icon catalog](src/android_network_monitor/data/icon_sources.json). |
| `--update-apps` | Refresh local app names from F-Droid and Wikidata. |

Live monitoring reuses a USB shell and reads only on demand. Slower devices may sample less often. Short connections can still be missed. Android must allow ADB access to the socket tables.

The dashboard fetches missing icons from Google as matching apps appear. Requests can reveal which apps you use. Downloaded icons and app names stay in `~/.cache/android-network-monitor/` or under `$XDG_CACHE_HOME` if set.

Country and network lookups run offline. **Network** shows the operator and autonomous system number (ASN) for the IP. Hover over the name for the full organization. A cloud provider may host many unrelated sites.

Reverse DNS sends public destination IPs to your system resolver by default. Hostnames may differ from visited sites.

## Tests

Run `python3 -m unittest discover -s tests` for offline tests. Set `CHROME_BIN=google-chrome` to include dashboard tests.

[MIT license](LICENSE) · © 2026 Ayoub Zaki <ayoub.zaki@embetrix.com> · [Third-party data](src/android_network_monitor/data/NOTICE.md)
