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
OPTIONS = dict(background="blue", hold=10, step=2, limit=90, location="", zipcode="")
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
        if type(d.setdefault(k, v)) is not type(v):
            raise ValueError("Invalid " + k)
    if d["background"] not in COLORS:
        raise ValueError("Unknown background")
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


def program(d):
    w = {} if d["manual"] else cached((d["station"], d["zone"]))
    temp = clean(w.get("temp", d["temp"]))[:18]
    alerts = [(msg, expiry) for msg, expiry in w.get("alerts", []) if expiry > time.time()]
    if PREVIEW in d:
        alerts.insert(0, ("TEST ONLY - SIMULATED WEATHER ALERT\n\n"
                          "Channel 73 local display test.\n\n"
                          "NOT AN ACTUAL WEATHER WARNING.\n"
                          "No action required.\n\n*** END OF TEST ***", d[PREVIEW]))
    ticker = clean("   *   ".join([a.splitlines()[0] for a, _ in alerts] + [d["ticker"]])).strip()
    cards = []
    items = [(msg, expiry, "red") for msg, expiry in alerts]
    for card in d["cards"]:
        body, color = card_parts(card)
        items.append((body, 0, color or d["background"]))
    for body, expiry, color in items:
        lines = wrap(body)
        for i in range(0, len(lines), 17):
            chunk = lines[i:i+17]
            top = (17-len(chunk))//2
            fg = "black" if color in ("green", "yellow", "cyan", "white") else "white"
            cards.append(([""]*top + chunk + [""]*(17-top-len(chunk)), expiry, color, fg))
    return temp, ticker, cards


def status(temp):
    clock = time.strftime("%a %b %d  %I:%M %p")
    return b"\x1bC" + (clock + " " + temp)[:39].ljust(39).encode()


def ribbon(ticker, tick):
    return b"\x1bG" + ticker[tick*6:tick*6+39].ljust(39).encode()


def panel(card):
    lines, _, color, fg = card
    bg = bytes((27, 64 + COLORS.index(color), 27, 93))
    ink = b"\x1b@" if fg == "black" else b"\x1bG"
    return [bg + (ink + b" " + s.encode().ljust(36) if s else b" "*38) for s in lines]


def page(temp, ticker, cards):
    # Each ESC pair takes one cell. Cell 40 advances to the next row.
    return HEADER + status(temp) + ribbon(ticker, 0) + RULE + b"".join(panel(cards[0])) + RULE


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


def schedule(d, ticker, cards):
    hold, step = d["hold"], d["step"]
    steps = (len(ticker)+5)//6
    duration = max(hold*len(cards), steps*step)
    for second in range(1, min(duration, d["limit"]-2)+1):
        tick = second//step if second % step == 0 and second <= steps*step else 0
        yield second, tick, min(second//hold, len(cards)-1)


def broadcast(conn, d, start):
    temp, ticker, cards = program(d)
    first = page(temp, ticker, cards)
    conn.sendall(first)
    used = len(first)
    last = status(temp)
    index = 0
    for second, tick, target in schedule(d, ticker, cards):
        if not wait(conn, start+second):
            return
        now = status(temp)
        update = b""
        if now != last:
            update = b"\x1e\n\n" + now
            last = now
        if tick:
            update += (b"" if update else b"\x1e\n\n\n") + ribbon(ticker, tick)
        if target != index:
            update += change(cards[index], cards[target])
            index = target
        # QtTermTCP replays the entire accumulated stream until user input.
        if used + len(update) + len(END) > 4000:
            print("Channel 73: Qt page limit reached; shorten the program", flush=True)
            break
        if update:
            conn.sendall(update)
            used += len(update)
    conn.sendall(END)
    wait(conn, min(start+d["limit"], time.monotonic()+2))


slots = threading.BoundedSemaphore(4)


def client(conn, start):
    try:
        with conn:
            conn.settimeout(2)
            d = load()
            if conn.getsockname() == ("127.0.0.1", 8029):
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
        return json.loads(response.read(262144))


WEATHER_ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, IndexError)


def poll(key):
    return refresh(key, True)


def refresh(key, conditions):
    w = cached(key)
    errors = [err for err in w.get("errors", []) if not conditions and err.startswith("Observation:")]
    try:
        alerts = []
        for feature in fetch("alerts/active?zone=" + key[1])["features"]:
            p = feature["properties"]
            if p["status"] != "Actual":
                continue
            until = p.get("ends") or p["expires"]
            expiry = datetime.datetime.fromisoformat(until.replace("Z", "+00:00")).timestamp()
            alerts.append((p["event"] + "\n\n" + (p.get("headline") or "") +
                           "\n\n" + (p.get("instruction") or p.get("description") or "")[:260], expiry))
        w["alerts"] = alerts
        w["alerts_updated"] = time.time()
    except WEATHER_ERRORS as e:
        errors.append("Alerts: " + str(e))
    if conditions:
        try:
            p = fetch("stations/%s/observations/latest" % key[0])["properties"]
            w["temp"] = "%dF %s" % (round(p["temperature"]["value"]*1.8+32), p["textDescription"])
            w["observed"] = p.get("timestamp", "")
            w["conditions_updated"] = time.time()
        except WEATHER_ERRORS as e:
            errors.append("Observation: " + str(e))
    w["errors"] = errors
    w["checked"] = time.time()
    w["updated"] = max(w.get(k, 0) for k in ("updated", "alerts_updated", "conditions_updated"))
    write(CACHE, json.dumps(w).encode())
    return w


TV = r"""<!doctype html><meta charset=utf-8><title>Channel 73 Bulletin Board</title>
<style>
body{margin:0;background:black;color:white;display:grid;height:100vh;place-items:center}
main{font:bold min(4vw,3.8vh) / 1 monospace;width:40ch;white-space:pre;overflow:hidden}
header{background:blue;text-align:center;color:yellow;line-height:2}
span{display:inline-block;transform:scaleY(1.8)}
#clock{color:yellow}article{background:blue;border-block:1em solid cyan;height:17em;padding-left:4ch}
</style><main><header><span>BOARD_TITLE</span></header><div id="clock"></div><div id="strip"></div><article></article></main>
<script>
const [temp,ticker,cards,hold,step]=DATASET,board=document.querySelector('article'),start=Date.now();
function show(){
 let d=new Date(),t=(d-start)/1000,h=d.getHours(),pad=n=>('0'+n).slice(-2);
 document.getElementById('clock').textContent=' '+d.toDateString().slice(0,10)+'  '+pad(h%12||12)+':'+pad(d.getMinutes())+(h<12?' AM ':' PM ')+temp;
 let active=cards.filter(c=>!c[1]||c[1]*1000>d);
 let [lines,expiry,bg,fg]=active[Math.floor(t/hold)%active.length];
 board.style.background=bg==='green'?'lime':bg;
 board.style.color=fg;
 board.textContent=lines.map(s=>s||' ').join('\n');
 let text=ticker,offset=6*(Math.floor(t/step)%(Math.ceil(text.length/6)+1));
 document.getElementById('strip').textContent=' '+text.slice(offset,offset+39);
}
show();setInterval(show,1000);
document.onclick=()=>document.documentElement.requestFullscreen();
</script>"""


def export(d):
    data = program(d)
    write("ch7.vtx", page(*data))
    payload = json.dumps(data + (d["hold"], d["step"]), separators=(",", ":")).replace("<", "\\u003c")
    write("ch7.html", TV.replace("BOARD_TITLE", TITLE).replace("DATASET", payload).encode())


def serve():
    if not os.path.exists(path(DATA)):
        save(DEFAULT)
    listeners = []
    for host, port in [("0.0.0.0", 8010), ("127.0.0.1", 8029)]:
        s = socket.socket()
        if os.name != "nt":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
        except OSError as e:
            s.close()
            if port == 8010:
                raise
            print("Preview unavailable:", e)
            continue
        s.listen(4)
        listeners.append(s)
        print("Channel 73 listening on %s:%d" % (host, port), flush=True)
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
                wanted = None if d["manual"] else (d["station"], d["zone"])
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
                cache_stamp = os.stat(path(CACHE)).st_mtime_ns if key and os.path.exists(path(CACHE)) else 0
                if not state or state[:2] != (stamp, cache_stamp):
                    w = cached(key) if key else {}
                current = (stamp, cache_stamp, sum(exp > time.time() for _, exp in w.get("alerts", [])))
                if state != current:
                    export(d)
                    state = current
            except (OSError, ValueError) as e:
                print("Channel 73:", e, flush=True)
        for server in select.select(listeners, [], [], max(0, check-time.monotonic()))[0]:
            conn, _ = server.accept()
            if slots.acquire(False):
                threading.Thread(target=client, args=(conn, time.monotonic()), daemon=True).start()
            else:
                conn.close()


if __name__ == "__main__":
    try:
        serve()
    except KeyboardInterrupt:
        pass
