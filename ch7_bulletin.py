"""Channel 73 Bulletin Board. Run with Python 3.7+; settings and exports live beside this file."""
import datetime
import json
import os
import select
import socket
import threading
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = "bulletin_data.json"
DEFAULT = dict(manual=True, station="KCSV", zone="TNZ031",
               temp="--F  LOCAL", ticker="WELCOME TO CHANNEL 73   *   AREDN COMMUNITY BULLETINS   *   73!",
               cards=["LOCAL ACCESS\n\nWelcome to Channel 73.\n\nCommunity news on packet radio.",
                      "STATION NOTES\n\nUse Q to sign off early.\n\nThanks for tuning in!"])
TITLE = "CHANNEL 73 BULLETIN BOARD"
END = b"\x1e" + b"\n"*23 + b"\x1bGEND OF BULLETIN - 73! DISCONNECTING.."
RULE = b"\x1bV" + b"\x7f"*39
HEADER = b"\x0c\x1bT\x1b]\x1bM\x1bC" + TITLE.center(40)[4:].encode() + b"\n"
COLORS = ("black", "red", "green", "yellow", "blue", "magenta", "cyan", "white")
OPTIONS = dict(background="blue", hold=10, step=2, limit=90, location="", zipcode="",
               point="", county="", nearby={},
               listen_address="0.0.0.0", live_port=8010, preview_port=8029, max_users=4)
CACHE = "weather_cache.json"
TEST_FLAG = ".ch73-preview"
PREVIEW = object()
ALERT_INTERVAL = 60
OBS_INTERVAL = 900


def test_until():
    try:
        return os.path.getmtime(path(TEST_FLAG)) + 300
    except FileNotFoundError:
        return 0


def card_parts(card):
    if isinstance(card, str):
        return card, None
    if isinstance(card, dict) and isinstance(card.get("text"), str) and card.get("color") in COLORS:
        return card["text"], card["color"]
    raise ValueError("Invalid card text or background")


def path(name):
    return os.path.join(ROOT, name)


def write(name, data):
    target = path(name)
    tmp = target + ".%d.tmp" % os.getpid()
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, target)


def validate(d):
    if not isinstance(d, dict) or any(type(d.get(k)) != type(v) for k, v in DEFAULT.items()):
        raise ValueError("Check required settings and field types")
    for key, size in (("station", 4), ("zone", 6)):
        s = d[key]
        if len(s) != size or not s.isascii() or not s.isalnum():
            raise ValueError("Invalid " + key)
    if not d["cards"] or not all(card_parts(c)[0].strip() for c in d["cards"]):
        raise ValueError("Provide at least one nonempty text card")
    for k, v in OPTIONS.items():
        if type(d.setdefault(k, {} if k == "nearby" else v)) is not type(v):
            raise ValueError("Invalid " + k)
    if len(d["nearby"]) > 12:
        raise ValueError("Select up to 12 nearby counties")
    if not all(isinstance(v, str) for v in d["nearby"].values()):
        raise ValueError("Nearby county names must be text")
    for code in list(d["nearby"]) + ([d["county"]] if d["county"] else []):
        if not (isinstance(code, str) and len(code) == 6 and code.isascii() and
                code[:2].isalpha() and code[2] == "C" and code[3:].isdigit()):
            raise ValueError("Invalid county identifier")
    if d["point"]:
        lat, lon = map(float, d["point"].split(","))
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError("Invalid NWS point")
    if d["background"] not in COLORS:
        raise ValueError("Unknown background")
    try:
        socket.inet_pton(socket.AF_INET, d["listen_address"])
    except (OSError, ValueError) as e:
        raise ValueError("Enter a numeric IPv4 listening address") from e
    if not all(1 <= d[k] <= 65535 for k in ("live_port", "preview_port")):
        raise ValueError("Ports must be between 1 and 65535")
    if d["live_port"] == d["preview_port"]:
        raise ValueError("Live and preview ports must be different")
    if not 1 <= d["max_users"] <= 32:
        raise ValueError("Maximum users must be between 1 and 32")
    if not (5 <= d["limit"] <= 90 and 1 <= d["hold"] <= d["limit"]-2 and 1 <= d["step"] <= d["limit"]-2):
        raise ValueError("Session must be 5-90 seconds; hold and step must fit before the 2-second sign-off")


def save(d):
    validate(d)
    write(DATA, (json.dumps(d, indent=2) + "\n").encode())
    export(d)


def load():
    with open(path(DATA), encoding="utf-8-sig") as f:
        d = json.load(f)
    validate(d)
    return d


def clean(s):
    return "".join(c if " " <= c <= "~" else " " if c.isspace() else "?" for c in s)


def wrap(body):
    lines = []
    for line in body.splitlines():
        text = clean(line).rstrip()
        while len(text) > 35:
            n = text.rfind(" ", 1, 36)
            if n < 1:
                n = 35
            lines.append(text[:n])
            text = text[n:].lstrip()
        lines.append(text)
    return lines


def cached(key):
    try:
        with open(path(CACHE), encoding="utf8") as f:
            w = json.load(f)
        if isinstance(w, dict) and w.get("key") == list(key):
            return w
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as e:
        print("Weather cache:", e, flush=True)
    return {"key": list(key)}


def weather_key(d):
    codes = sorted(set(d["nearby"]) | ({d["county"]} if d["county"] else set()))
    return d["station"], d["zone"], d["point"], ",".join(codes)


def pages(items):
    cards = []
    for body, expiry, color in items:
        lines = wrap(body)
        for i in range(0, len(lines), 17):
            chunk = lines[i:i+17]
            top = (17-len(chunk))//2
            fg = "black" if color in ("green", "yellow", "cyan", "white") else "white"
            cards.append(([""]*top + chunk + [""]*(17-top-len(chunk)), expiry, color, fg))
    return cards


def lineup(d):
    w = {} if d["manual"] else cached(weather_key(d))
    weather = [clean(w.get("temp", d["temp"]))[:39]]
    if w.get("wind"):
        weather.append(clean(w["wind"])[:39])
    now = time.time()
    alerts = [a for a in w.get("alerts", []) if a["expiry"] > now]
    if d.get(PREVIEW, 0) > now:
        alerts.insert(0, dict(priority=True, expiry=d[PREVIEW],
                              ticker="TEST ONLY - SIMULATED WEATHER ALERT",
                              body="TEST ONLY - SIMULATED WEATHER ALERT\n\n"
                                   "Channel 73 local display test.\n\n"
                                   "NOT AN ACTUAL WEATHER WARNING.\n"
                                   "No action required.\n\n*** END OF TEST ***"))
    groups = [(a["priority"], a["expiry"], clean(a["ticker"]),
               pages([(a["body"], a["expiry"], "red")])) for a in alerts]
    regular = pages([(text, 0, color or d["background"])
                     for text, color in map(card_parts, d["cards"])])
    location = clean(d["location"] or ("station " + d["station"])).strip()
    periods = [(end, location + " forecast for " + clean(text))
               for end, text in w.get("forecast", []) if end > now]
    return weather, groups, regular, periods, clean(d["ticker"]).strip()


def select_program(data):
    temp, groups, regular, periods, custom = data
    urgent = [g for g in groups if g[0]]
    showing = urgent or groups
    parts = [g[2] for g in showing]
    cards = [card for g in showing for card in g[3]]
    if not urgent:
        parts.extend(text for _, text in periods[:4])
        parts.append(custom)
        cards.extend(regular)
    return temp, "   *   ".join(filter(bool, parts)), cards


def program(d):
    return select_program(lineup(d))


def status(temp):
    date = time.strftime("%a %b %d").upper()
    clock = time.strftime("%I:%M %p").lstrip("0")
    return b"\x1bC" + (date + clock.rjust(39-len(date))).encode()


def conditions(weather, elapsed):
    return b"\x1bG" + weather[(elapsed//10) % len(weather)].center(39).encode()


def ribbon(ticker, tick):
    return b"\x1bG" + ticker[tick*6:tick*6+39].ljust(39).encode()


def panel(card):
    lines, _, color, fg = card
    bg = bytes((27, 64 + COLORS.index(color), 27, 93))
    ink = b"\x1b@" if fg == "black" else b"\x1bG"
    return [bg + (ink + b" " + s.encode().ljust(36) if s else b" "*38) for s in lines]


def page(temp, ticker, cards):
    # Each ESC pair takes one cell. Cell 40 advances to the next row.
    return HEADER + status(temp) + ribbon(ticker, 0) + conditions(temp, 0) + b"".join(panel(cards[0])) + RULE


def change(old, new):
    out = bytearray(b"\x1e")
    row = 0
    for i, (a, b) in enumerate(zip(panel(old), panel(new)), 5):
        if a != b:
            out.extend(b"\n"*(i-row) + b)
            row = i+1
    return bytes(out)


def wait(conn, when):
    while True:
        delay = when-time.monotonic()
        if delay <= 0 or not select.select([conn], [], [], delay)[0]:
            return True
        data = conn.recv(512)
        # Client identification (e.g. QtTermTCP) is not a quit command.
        if not data or any(line.strip().lower() == b"q" for line in data.splitlines()):
            return False


def cache_stamp():
    try:
        return os.stat(path(CACHE)).st_mtime_ns
    except FileNotFoundError:
        return 0


def broadcast(conn, d, start):
    stamp = cache_stamp()
    temp, ticker, cards = program(d)
    first = page(temp, ticker, cards)
    conn.sendall(first)
    used = len(first)
    last = status(temp)
    last_conditions = conditions(temp, 0)
    current = cards[0]
    origin = 0
    for second in range(1, d["limit"]-1):
        if not wait(conn, start+second):
            return
        elapsed = second-origin
        changed = False
        new_stamp = cache_stamp() if not d["manual"] else stamp
        if new_stamp != stamp or any(c[1] and c[1] <= time.time() for c in cards):
            stamp = new_stamp
            temp, text, new_cards = program(d)
            if (ticker, cards) != (text, new_cards):
                ticker, cards = text, new_cards
                origin, elapsed, changed = second, 0, True
        steps = (len(ticker)+5)//6
        tick = elapsed//d["step"]
        target = cards[min(elapsed//d["hold"], len(cards)-1)]
        now = status(temp)
        update = b""
        if now != last:
            update = b"\x1e\n\n" + now
            last = now
        current_conditions = conditions(temp, elapsed)
        if current_conditions != last_conditions:
            update += b"\x1e\n\n\n\n" + current_conditions
            last_conditions = current_conditions
        if changed or (elapsed % d["step"] == 0 and tick <= steps):
            update += b"\x1e\n\n\n" + ribbon(ticker, tick)
        if target != current:
            update += change(current, target)
            current = target
        # QtTermTCP replays the entire accumulated stream until user input.
        if used + len(update) + len(END) > 4000:
            print("Channel 73: Qt page limit reached; shorten the program", flush=True)
            break
        if update:
            conn.sendall(update)
            used += len(update)
        if elapsed >= max(d["hold"]*len(cards), steps*d["step"]):
            break
    conn.sendall(END)
    wait(conn, min(start+d["limit"], time.monotonic()+2))


def client(conn, start, slots, preview):
    try:
        with conn:
            conn.settimeout(2)
            d = load()
            if preview:
                until = test_until()
                if until > time.time():
                    d[PREVIEW] = until
            broadcast(conn, d, start)
    except (ConnectionError, socket.timeout):
        pass
    except (OSError, ValueError) as e:
        print("Channel 73:", e, flush=True)
    finally:
        slots.release()


def fetch(route):
    return get_json("https://api.weather.gov/" + route)


def get_json(url):
    import urllib.request
    req = urllib.request.Request(url,
                                 headers={"User-Agent": "Channel73-Viewdata/1.0"})
    with urllib.request.urlopen(req, timeout=8) as response:
        return json.loads(response.read(1048576))


WEATHER_ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, IndexError)


def poll(key):
    return refresh(key, True)


def nws_time(value):
    return datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))


def forecast(key, w):
    route = w.get("grid")
    if not route:
        point = key[2]
        if not point:
            x, y = fetch("stations/" + key[0])["geometry"]["coordinates"][:2]
            point = "%.4f,%.4f" % (y, x)
        route = fetch("points/" + point)["properties"]["forecast"].split("api.weather.gov/")[1]
    periods = []
    for p in fetch(route)["properties"]["periods"][:6]:
        end = nws_time(p["endTime"]).timestamp()
        start = nws_time(p["startTime"])
        label = p.get("name") or start.strftime("%a")
        text = "%s: %s%s %s" % (label, p["temperature"], p["temperatureUnit"], p["shortForecast"])
        periods.append((end, text))
    if not periods:
        raise ValueError("No NWS forecast periods")
    w.update(grid=route, forecast=periods, forecast_updated=time.time())


def active_alerts(key):
    zones = ",".join(filter(bool, (key[1], key[3])))
    alerts = []
    seen = set()
    for feature in fetch("alerts/active?zone=" + zones)["features"]:
        p = feature["properties"]
        if p["status"] != "Actual" or p.get("messageType") == "Cancel":
            continue
        end = min(nws_time(p[field]) for field in ("expires", "ends") if p.get(field))
        event = p["event"].upper()
        areas = "; ".join(a.strip() for a in (p.get("areaDesc") or zones).split(";"))
        identity = p.get("id") or (event, areas, end)
        if end.timestamp() <= time.time() or identity in seen:
            continue
        seen.add(identity)
        warning = "WARNING" in event
        priority = warning or "WATCH" in event
        rank = 0 if event == "TORNADO WARNING" else 1 if warning else 2 if priority else 3
        until = end.astimezone().strftime("%a %H:%M %Z")
        info = " ".join((p.get("instruction") or p.get("headline") or p.get("description") or "").split())
        body = "%s\nUntil %s\n\n%s\n\n%s" % (event, until, areas, info[:260])
        alerts.append(dict(priority=priority, rank=rank, expiry=end.timestamp(), body=body,
                           ticker="%s: %s - until %s" % (event, areas, until)))
    return sorted(alerts, key=lambda a: (a["rank"], a["expiry"]))


def wind_text(properties):
    wind = properties.get("windSpeed") or {}
    speed = wind.get("value")
    if speed is None:
        return ""
    factors = {"wmoUnit:km_h-1": 0.621371, "wmoUnit:m_s-1": 2.23694,
               "wmoUnit:mi_h-1": 1}
    unit = wind.get("unitCode")
    if unit not in factors:
        raise ValueError("Unsupported wind speed unit: " + str(unit))
    mph = round(speed * factors[unit])
    if mph == 0:
        return "WIND CALM"
    direction = (properties.get("windDirection") or {}).get("value")
    compass = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
    bearing = compass[int((direction % 360 + 22.5) // 45) % 8] + " " if direction is not None else ""
    return "WIND %s%d MPH" % (bearing, mph)


def refresh(key, conditions):
    w = cached(key)
    errors = [err for err in w.get("errors", []) if not conditions and not err.startswith("Alerts:")]
    try:
        w["alerts"] = active_alerts(key)
        w["alerts_updated"] = time.time()
    except WEATHER_ERRORS as e:
        errors.append("Alerts: " + str(e))
    if conditions:
        w.update(errors=errors, checked=time.time())
        write(CACHE, json.dumps(w).encode())
        try:
            p = fetch("stations/%s/observations/latest" % key[0])["properties"]
            w["temp"] = "%dF %s" % (round(p["temperature"]["value"]*1.8+32), p["textDescription"])
            w["observed"] = p.get("timestamp", "")
            w["conditions_updated"] = time.time()
            w.pop("wind", None)
            try:
                wind = wind_text(p)
                if wind:
                    w["wind"] = wind
            except WEATHER_ERRORS as e:
                errors.append("Observation wind: " + str(e))
        except WEATHER_ERRORS as e:
            errors.append("Observation: " + str(e))
        try:
            forecast(key, w)
        except WEATHER_ERRORS as e:
            w.pop("grid", None)
            errors.append("Forecast: " + str(e))
    w["errors"] = errors
    w["checked"] = time.time()
    w["updated"] = max(w.get(k, 0) for k in ("updated", "alerts_updated", "conditions_updated", "forecast_updated"))
    write(CACHE, json.dumps(w).encode())
    return w


TV = r"""<!doctype html><meta charset=utf-8><title>Channel 73 Bulletin Board</title>
<style>
body{margin:0;background:black;color:white;display:grid;height:100vh;place-items:center}
main{font:bold min(4vw,3.8vh) / 1 monospace;width:40ch;white-space:pre;overflow:hidden}
header{background:blue;text-align:center;color:yellow;line-height:2}
header span{display:inline-block;transform:scaleY(1.8)}
#clock{color:yellow;display:flex;justify-content:space-between;padding:0 1ch}
#conditions{text-align:center}
article{background:blue;border-block:1em solid cyan;height:17em;padding-left:4ch}
</style><main><header><span>BOARD_TITLE</span></header><div id="clock"><div id="date"></div><div id="time"></div></div><div id="strip"></div><div id="conditions"></div><article></article></main>
<script>
const [weather,groups,regular,periods,custom,hold,step]=DATASET,board=document.querySelector('article');
let start=Date.now(),previous=null;
function show(){
 let d=new Date(),t=(d-start)/1000,h=d.getHours(),pad=n=>('0'+n).slice(-2);
 document.getElementById('date').textContent=d.toDateString().slice(0,10).toUpperCase();
 document.getElementById('time').textContent=(h%12||12)+':'+pad(d.getMinutes())+(h<12?' AM':' PM');
 document.getElementById('conditions').textContent=weather[Math.floor(t/10)%weather.length];
 let live=groups.filter(a=>a[1]*1000>d),urgent=live.filter(a=>a[0]);
 let showing=urgent.length?urgent:live,active=[],parts=[];
 for(let a of showing){active.push(...a[3]);parts.push(a[2])}
 if(!urgent.length){
  active.push(...regular);
  parts.push(...periods.filter(p=>p[0]*1000>d).slice(0,4).map(p=>p[1]),custom);
 }
 let text=parts.filter(Boolean).join('   *   ');
 if(previous!==text){previous=text;start=+d;t=0}
 let [lines,expiry,bg,fg]=active[Math.floor(t/hold)%active.length];
 board.style.background=bg==='green'?'lime':bg;
 board.style.color=fg;
 board.textContent=lines.map(s=>s||' ').join('\n');
 let offset=6*(Math.floor(t/step)%(Math.ceil(text.length/6)+1));
 document.getElementById('strip').textContent=' '+text.slice(offset,offset+39);
}
show();setInterval(show,1000);
document.onclick=()=>document.documentElement.requestFullscreen();
</script>"""


def export(d):
    data = lineup(d)
    write("ch7.vtx", page(*select_program(data)))
    payload = json.dumps(data + (d["hold"], d["step"]), separators=(",", ":")).replace("<", "\\u003c")
    write("ch7.html", TV.replace("BOARD_TITLE", TITLE).replace("DATASET", payload).encode())


def serve():
    if not os.path.exists(path(DATA)):
        save(DEFAULT)
    settings = load()
    slots = threading.BoundedSemaphore(settings["max_users"])
    listeners = {}
    for host, port, preview in [(settings["listen_address"], settings["live_port"], False),
                                ("127.0.0.1", settings["preview_port"], True)]:
        s = socket.socket()
        if os.name != "nt":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
        except OSError as e:
            s.close()
            if not preview:
                raise OSError("Cannot bind live listener %s:%d: %s" % (host, port, e)) from e
            print("Preview unavailable on 127.0.0.1:%d:" % port, e, flush=True)
            continue
        s.listen(settings["max_users"])
        listeners[s] = preview
        print("Channel 73 %s listening on %s:%d" %
              ("preview" if preview else "live", host, port), flush=True)
    state = key = None
    worker = None
    due = conditions_due = check = 0
    while True:
        if time.monotonic() >= check:
            check = time.monotonic()+2
            try:
                stamp = os.stat(path(DATA)).st_mtime_ns
                if not state or stamp != state[0]:
                    d = load()
                wanted = None if d["manual"] else weather_key(d)
                if wanted != key:
                    key, due, conditions_due = wanted, 0, 0
                now = time.monotonic()
                if key and now >= due and not (worker and worker.is_alive()):
                    conditions = now >= conditions_due
                    worker = threading.Thread(target=refresh, args=(key, conditions), daemon=True)
                    worker.start()
                    if conditions:
                        conditions_due = now + OBS_INTERVAL
                    due = min(now + ALERT_INTERVAL, conditions_due)
                version = cache_stamp() if key else 0
                if not state or state[:2] != (stamp, version):
                    w = cached(key) if key else {}
                current = (stamp, version, sum(a["expiry"] > time.time() for a in w.get("alerts", [])),
                           sum(end > time.time() for end, _ in w.get("forecast", [])))
                if state != current:
                    export(d)
                    state = current
            except (OSError, ValueError) as e:
                print("Channel 73:", e, flush=True)
        for server in select.select(list(listeners), [], [], max(0, check-time.monotonic()))[0]:
            conn, _ = server.accept()
            if slots.acquire(False):
                args = (conn, time.monotonic(), slots, listeners[server])
                threading.Thread(target=client, args=args, daemon=True).start()
            else:
                conn.close()


if __name__ == "__main__":
    try:
        serve()
    except KeyboardInterrupt:
        pass
