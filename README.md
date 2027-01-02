# Android Network Monitor

[![CI](https://github.com/embetrix/Android-Network-Monitor/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/embetrix/Android-Network-Monitor/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**Who’s your Android phone talking to?**

Monitor Android connections over USB. No root or phone app required.

<a href="img/dashboard.png"><img src="img/dashboard.png" width="100%" alt="Demo dashboard showing 20 active connections in eight countries, traffic rates and seven app rows with Fatbit’s three sockets expanded"></a>

## Features

- TCP and connected UDP sockets over IPv4 and IPv6
- App names, package IDs and Android UIDs
- Remote IPs, ports, hostnames, network operators and ASNs
- Interactive map of estimated destination countries
- Upload and download rates for Wi-Fi and mobile data
- **Demo mode** (`--demo`) lets you try the dashboard without a phone.

## Getting started

### Install on your host

Use Python 3.9 or later. Run these commands from the project directory. The first command creates `~/.venv` in your home directory. Skip it if you already have that environment.

**Linux and macOS**

```sh
python3 -m venv ~/.venv
. ~/.venv/bin/activate
python3 -m pip install -e .
```

**Windows PowerShell**

```powershell
py -3 -m venv "$HOME\.venv"
& "$HOME\.venv\Scripts\Activate.ps1"
python -m pip install -e .
```

When you open a new terminal, return to the project directory and run just the activation command (the second line for your system).

### Try the demo

```sh
android-network-monitor --demo
```

Open the URL printed in your terminal. Explore Fatbit’s three sockets, filter by country or switch between Wi-Fi and mobile traffic. The demo uses simulated connections and sample hostnames. It works offline without ADB, DNS lookups or icon downloads.

### Monitor your phone

1. Tap **Build number** seven times to enable [Developer options](https://developer.android.com/studio/debug/dev-options).
2. Open **Developer options** and enable **USB debugging**.
3. Connect one unlocked phone via USB. Tap **Allow** to [authorize your host](https://developer.android.com/tools/adb#Enabling).
4. If the demo is running, stop it with **Ctrl+C**.

```sh
android-network-monitor
```

Open the URL printed in your terminal.

<details>
<summary>How to read the dashboard</summary>

- **Active connections** counts each socket separately. Expand grouped rows for local ports and times.
- **Duration** spans the first and last observations. Groups show the longest duration.
- **Network** identifies the IP operator. Hover for the full organization name.
- **Phone traffic** covers all apps regardless of filters. The chart spans 60 seconds. Session totals skip long sampling gaps.

</details>

## Command-line options

| Option | Description |
| --- | --- |
| `--web` | Start the dashboard (default). |
| `--demo` | Try the dashboard with simulated data and no phone. |
| `-p PORT`, `--port PORT` | Set the local port (default `8765`). |
| `--terminal` | Use the interactive terminal. |
| `--once` | Print one socket snapshot. |
| `--interval SECONDS` | Set the sampling interval (default `0.25`). |
| `--recent` | Include sockets seen in the last minute. |
| `--filter TEXT` | Match apps, IPs, hostnames, countries or ASNs. |
| `--dns`, `--no-dns` | Toggle reverse DNS (default on). |
| `--no-icon-downloads` | Use cached icons only. |
| `--update-icons` | Download all [catalog icons](src/android_network_monitor/data/icon_sources.json). |
| `--update-apps` | Refresh names from F-Droid and Wikidata. |

In terminal mode, **Space** pauses or resumes, **r** toggles recent sockets and **q** quits.

## Privacy

- Country and ASN lookups run offline.
- Reverse DNS sends public destination IPs to your system resolver.
- Icon requests to Google can reveal which apps you use.
- Downloads stay in `~/.cache/android-network-monitor/` or under `$XDG_CACHE_HOME`.

## Limitations

- Android must allow ADB to read socket tables.
- Sampling can miss short connections.
- Hostnames may differ from visited sites.
- Unavailable traffic counters show `NA`.

## Development

Run the module with `python3 -m android_network_monitor`.

```sh
python3 -m unittest discover -s tests
```

Set `CHROME_BIN=google-chrome` to include dashboard tests.

## Licenses

Copyright © 2026 Ayoub Zaki <ayoub.zaki@embetrix.com>.

- [MIT license](LICENSE)
- [Third-party notices](src/android_network_monitor/data/NOTICE.md) for databases, maps and app icons
