# Channel 73 Bulletin Board

Channel 73 is a 1980s-style cable TV bulletin board for amateur radio. It sends
40-column Viewdata pages over TCP to [QtTermTCP](https://github.com/g8bpq/QtTermTCP)
and generates a standalone HTML version for a TV or HDMI display.

The server runs headless with Python 3.7+ and the standard library. No pip
packages, desktop, or internet connection are needed for manual broadcasts.
It is designed for small Linux systems such as the Raspberry Pi Zero W.

## Quick start

On Raspberry Pi OS Lite or another Linux system:

```sh
git clone https://github.com/kq4cin/Channel73.git
cd Channel73
python3 ch7_bulletin.py
```

You can also [download the ZIP](https://github.com/kq4cin/Channel73/archive/refs/heads/main.zip)
and extract it. On Windows, use `python` instead of `python3`.
The first run creates sample cards and settings in `bulletin_data.json`.
Keep the scripts together in a writable directory.

### Connect a viewer

| Default listener | Use |
| --- | --- |
| `127.0.0.1:8029` | Local QtTermTCP preview on the server computer |
| `0.0.0.0:8010` | Live TCP service on all IPv4 interfaces. Connect to the server's LAN or AREDN address on port 8010. |

In QtTermTCP, configure a TCP host with blank login fields. Enable **Auto switch
to Teletext** or select **Toggle Viewdata Mode**. If the server is on a Pi and
QtTermTCP is on another computer, use the Pi's IP address and port `8010`.
For packet radio, configure a LinBPQ TCP attachment to the live service;
Channel 73 does not implement AX.25 itself. The listener has no authentication,
so restrict access to the networks you intend to serve.

Each connection plays one rotation and a full ticker pass, subject to a
90-second maximum and the QtTermTCP page buffer. Send `Q` to leave early.
The defaults are 10 seconds per card and a six-character ticker step every
two seconds. Press Ctrl+C in the server terminal to stop the service.

## Edit the broadcast

In a second terminal or SSH session, run `python3 admin_cli.py` from the same
directory. Broadcast edits save immediately. Network settings have their own save step.

| Menu | Action |
| --- | --- |
| 1-5 | List, add, replace, delete, or reorder cards |
| 6 | Edit the scrolling ticker |
| 7 | Configure weather, refresh data, or test an alert |
| 8 | Change default or individual card colors and broadcast timing |
| 9 | Preview the text layout |
| 10 | Configure network listeners, user limit and session timeout |
| 0 | Exit the editor without stopping the server |

To add a card, choose **2** and paste text like this, including the final
period on a line by itself:

```text
WEEKLY RADIO NET

Thursday at 7 PM local time
Visitors welcome!
.
```

Text wraps at 35 characters and flows onto additional 17-line panels.
Use **8 > 1** for a default background or **8 > 2** for an individual
override. The editor offers eight colors and the server chooses contrasting
text. Changing backgrounds redraws the entire panel; if the editor warns
about the QtTermTCP buffer, shorten the program or use fewer color changes.

## Network settings

Choose **10** from the main menu. To use port 8029 from another computer,
set **1** to `0.0.0.0` (all interfaces) or the Pi's own IPv4 address,
**2** to `8029` and **3** to `8030`. Choose **0** to save both ports together
or **Q** to discard changes. Restart the server, then connect to the Pi's
IP address on port `8029`. Preview stays local to `127.0.0.1` on its own port.

Option **4** limits concurrent users across both listeners (1-32, default 4).
Restart after changing options 1-4. Option **5** sets the same session limit
as **8 > 5** (5-90 seconds, including sign-off) and applies to new connections.
Existing settings files retain the original defaults until edited.

## Optional US weather

Manual mode is the default. **Verify both the observation station and alert
zone before enabling automatic weather.** The example values `KCSV` and
`TNZ031` cover different areas.

1. Choose **7 > 2** for a ZIP code, **7 > 3** for city/state, or **7 > 4**
   for coordinates. Review the proposed station and forecast zone before saving.
   You can also set them directly with **7 > 5** and **7 > 6**.
2. Choose **7 > 1** to enable automatic weather. Use **7 > 8** to refresh
   immediately or **7 > 9** to check the connection.
3. Set fallback text under **7 > 7**. Check the observation timestamp if
   the network goes offline: cached conditions may be stale.

4. Choose **7 > 11** to add or remove nearby counties (up to 12). Enter a
   state abbreviation and part of the county name, then select the match.
   These selections persist when you move; review them after a location change.
   Choose **9** from the main menu to see the full ticker and cards.

When upgrading, reselect the ZIP, city or coordinates once to store the
forecast point and county. Older and manually entered configurations use
the observation station for forecasts and the configured forecast zone for
alerts. Add county codes via the menu for county-based coverage.

Postal lookups use [Zippopotam.us](https://www.zippopotam.us/). Coordinates
and weather requests go to the [National Weather Service](https://www.weather.gov/documentation/services-web-api).
Automatic mode checks active alerts every 60 seconds and updates observations
and the two-day forecast every 15 minutes. The next four available NWS day/night
periods precede the custom ticker, each labeled with the selected location
(or the station if no location was selected). The ticker appears between the
date and clock and the conditions line, which alternates with wind when the
observation includes it. Manual mode shows the configured fallback text.
The clock shows hours and minutes and updates only when the minute changes.
All active warnings and watches for a
monitored zone or county replace regular cards and ticker text. Tornado
warnings come first. Red cards and the ticker show NWS affected areas and
the bulletin expiration in the server's time zone. Advisories do not take over.
Regular programming returns after the last watch or warning expires or clears.
Open TCP sessions check the local cache each second, within the original time
and byte limits. Reopen the HTML export to receive newly issued alerts.
Information can be delayed, abbreviated,
or missing; **do not rely on Channel 73 for emergency warnings**.

**Offline test:** Choose **7 > 10** and connect to the local preview (default `127.0.0.1:8029`) within
five minutes. Choose the same option to stop the test early. Simulated alerts
do not appear on the live listener or in the TV exports.

## Files and updates

- `ch7.html` is a self-contained rotating TV display. Open it in a browser
  and click for fullscreen. Reload after updates.
- `ch7.vtx` is a raw Viewdata snapshot of the first page, not a live feed.
- `bulletin_data.json` holds your settings and cards. Back it up before
  upgrading. `weather_cache.json` stores fetched weather locally.

Generated files and local settings are excluded from Git. See the
[operator quick reference](./Channel73.txt) for a shorter menu guide.
