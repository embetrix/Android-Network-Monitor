# Third-party data

The following data sources retain their own licenses.

## IP addresses

IP geolocation and ASN data by [DB-IP](https://db-ip.com/). Both databases are unmodified December 2026 releases under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

- `dbip-country-lite.csv.gz` contains [IP to Country Lite](https://db-ip.com/db/download/ip-to-country-lite) in CSV format.
- `dbip-asn-lite.mmdb` contains [IP to ASN Lite](https://db-ip.com/db/download/ip-to-asn-lite) in MaxMind DB format. The monitor supplies short display names for some organizations.

## Country names

`countries.json` is adapted from [Debian iso-codes](https://salsa.debian.org/iso-codes-team/iso-codes) 4.20.1. On 28 December 2026, the ISO 3166-1 data was reduced to two-letter codes and English names, preferring common names where available. Kosovo was added under XK.

- Copyright © 2001–2008 Alastair McKinstry
- Copyright © 2004–2016 Christian Perrier
- Copyright © 2005–2026 Dr. Tobias Quathamer

Distributed under the [GNU Lesser General Public License, version 2.1](LGPL-2.1.txt) or any later version, without warranty.

## Optional app names

`--update-apps` downloads labels from the [F-Droid repository](https://f-droid.org/en/docs/All_our_APIs/) and [Wikidata](https://www.wikidata.org/wiki/Property:P3418). The generated caches stay local.

## Destination map

`web/world.json` contains a simplified dot grid and country label positions derived from [Natural Earth](https://www.naturalearthdata.com/about/terms-of-use/) public-domain 1:50m countries and 1:10m map units. Markers represent countries at a small scale. They do not indicate server coordinates.

## App icons

The dashboard checks the local cache first. For a missing icon, it requests the matching [catalog URL](icon_sources.json) from Google's image servers. The catalog uses public [Google Play charts](https://play.google.com/store/apps) and publisher listings. Google can infer which apps triggered downloads from the URLs and request times.

Use `--no-icon-downloads` for cached icons only. To preload the same full catalog on any machine, run `--update-icons` before starting the dashboard. This separate command never queries the phone.

Downloads stay in the user cache, normally `~/.cache/android-network-monitor/icons/`. Keep this directory out of releases. Its filenames can reveal apps installed on a device.

The dashboard and its [screenshot](../../../img/dashboard.png) use app icons to identify apps. Rights in third-party artwork and trademarks remain with their respective owners. The project's MIT license grants no rights to those icons or marks. Check each owner's terms before redistributing artwork.
