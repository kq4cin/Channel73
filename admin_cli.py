"""Channel 73 local/SSH administrator. Saves each accepted edit."""
import os
import time
import ch7_bulletin as ch


def index(items, prompt):
    n = int(input(prompt))
    if not 1 <= n <= len(items):
        raise ValueError("Number outside list")
    return n-1


def choose(items):
    for i, item in enumerate(items, 1):
        print("%2d. %s" % (i, item))
    return index(items, "Select number: ")


def locate(op):
    zipcode = ""
    if op == "4":
        lat, lon = float(input("Latitude: ")), float(input("Longitude (negative west): "))
        label = "%.4f, %.4f" % (lat, lon)
    else:
        print("US postal lookup via Zippopotam.us; coordinates sent to NWS.")
        if op == "2":
            zipcode = input("5-digit ZIP: ").strip()
            if len(zipcode) != 5 or not zipcode.isascii() or not zipcode.isdigit():
                raise ValueError("Expected five digits")
            route = zipcode
        else:
            city = input("City: ").strip()
            state = input("State abbreviation: ").strip().upper()
            if len(state) != 2 or not state.isascii() or not state.isalpha() or not city or not city.isascii() or not all(
                    c.isalpha() or c in " .-'" for c in city):
                raise ValueError("Enter a city and two-letter state")
            route = state.lower() + "/" + city.lower().replace(" ", "%20")
        result = ch.get_json("https://api.zippopotam.us/us/" + route)
        places = result["places"]
        labels = ["%s, %s %s" % (p["place name"], p.get("state abbreviation") or
                  result["state abbreviation"], p.get("post code", zipcode)) for p in places]
        place = places[choose(labels) if len(places) > 1 else 0]
        label = place["place name"] + ", " + (place.get("state abbreviation") or result["state abbreviation"])
        zipcode = place.get("post code", zipcode)
        lat, lon = float(place["latitude"]), float(place["longitude"])
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Invalid coordinates")
    point = ch.fetch("points/%.4f,%.4f" % (lat, lon))["properties"]
    zone = point["forecastZone"].rsplit("/", 1)[-1]
    route = point["observationStations"].split("api.weather.gov/")[-1]
    stations = ch.fetch(route)["features"]
    candidates = []
    # Scale longitude for local distances without importing additional modules.
    r = lat * 0.01745329252
    scale = 1 - r*r/2 + r**4/24 - r**6/720 + r**8/40320
    for s in stations:
        code = s["properties"]["stationIdentifier"]
        if len(code) == 4 and code.isalnum():
            x, y = s["geometry"]["coordinates"][:2]
            candidates.append(((lat-y)**2 + ((lon-x)*scale)**2, code))
    if not candidates:
        raise ValueError("No nearby four-character station; use manual station/zone")
    return dict(location=label, zipcode=zipcode, station=min(candidates)[1], zone=zone,
                point="%.4f,%.4f" % (lat, lon), county=point["county"].rsplit("/", 1)[-1])


def counties(d):
    selected = d["nearby"]
    codes = list(selected)
    for i, code in enumerate(codes, 1):
        print("%d. %s (%s)" % (i, selected[code], code))
    action = input("A: add county, R: remove county, Enter: back: ").strip().lower()
    if action == "r" and codes:
        del selected[codes[index(codes, "Number to remove: ")]]
        return True
    if action != "a":
        return None
    state = input("Two-letter state (e.g. TN): ").strip().upper()
    if len(state) != 2 or not state.isascii() or not state.isalpha():
        raise ValueError("Invalid state abbreviation")
    name = input("County name or partial name: ").strip().lower()
    data = ch.fetch("zones?type=county&area=%s&include_geometry=false" % state)
    matches = sorted((p["name"], p["id"]) for p in (f["properties"] for f in data["features"])
                     if name in (p["name"] + " county").lower())
    if not matches:
        raise ValueError("No matching county")
    label, code = matches[choose(["%s, %s (%s)" % (n, state, c) for n, c in matches])]
    if code in selected or code == d["county"]:
        raise ValueError("County already monitored")
    selected[code] = label + ", " + state
    return True


def summary(d):
    w = ch.cached(ch.weather_key(d))
    print("\n" + ch.TITLE, "|", "MANUAL" if d["manual"] else "NWS")
    print(d["location"] or "Custom station/zone", d["zipcode"], "|", d["station"], d["zone"])
    print("On air:", " / ".join(ch.program(d)[0]), "| Manual fallback:", d["temp"])
    if w.get("checked"):
        errors = w["errors"]
        print("Last NWS check:", time.ctime(w["checked"]), "ERRORS" if errors else "OK")
        for name in ("alerts", "conditions", "forecast"):
            if w.get(name + "_updated"):
                print(name.title(), "last received:", time.ctime(w[name + "_updated"]))
        if w.get("updated"):
            print("Last data update:", time.ctime(w["updated"]))
        if w.get("observed"):
            print("Observation:", w["observed"])
        for error in errors:
            print(error)
    else:
        print("NWS: not checked for this station and zone")


def weather(d):
    until = ch.test_until()
    if until > time.time():
        print("LOCAL TEST active until", time.ctime(until))
    print("Automatic: alerts every 60 seconds; conditions and forecast every 15 minutes.")
    print("Local county:", d["county"] or "Set via ZIP/city/coordinates")
    print("Nearby:", "; ".join(d["nearby"].values()) or "None")
    print("""1. Toggle automatic NWS     2. US ZIP
3. City and state           4. Coordinates
5. ICAO station             6. NWS zone
7. Manual weather text      8. Refresh NWS cache now
9. Test NWS connection     10. Start/stop local test alert (5 min)
11. Add/remove nearby counties      0. Back""")
    op = input("Weather: ").strip()
    if op == "1":
        d["manual"] = not d["manual"]
    elif op in ("2", "3", "4"):
        found = locate(op)
        print(found["location"], found["zipcode"], "| Station:", found["station"],
              "| Zone:", found["zone"], "| County:", found["county"])
        if input("Save location? [y/N] ").lower() != "y":
            return None
        d.update(found)
    elif op in ("5", "6"):
        key = "station" if op == "5" else "zone"
        d[key] = input(key + ": ").strip().upper()
        d["location"] = d["zipcode"] = d["point"] = d["county"] = ""
    elif op == "7":
        text = input("Temperature and sky (18 cells): ")
        if len(text) > 18:
            raise ValueError("Maximum 18 characters")
        d["temp"] = text
    elif op == "8":
        ch.poll(ch.weather_key(d))
        ch.export(d)
        return None
    elif op == "9":
        print("NWS reachable:", ch.fetch("stations/" + d["station"])["properties"]["name"])
        print("Forecast zone:", ch.fetch("zones/forecast/" + d["zone"])["properties"]["name"])
        return None
    elif op == "10":
        if ch.test_until() > time.time():
            os.remove(ch.path(ch.TEST_FLAG))
            print("Test stopped. Reconnect for normal playback.")
        else:
            ch.write(ch.TEST_FLAG, b"Local preview only\n")
            print("TEST ONLY: connect to 127.0.0.1:%d within 5 minutes." % d["preview_port"])
        return None
    elif op == "11":
        return counties(d)
    elif op != "0":
        raise ValueError("Unknown option")
    return op != "0"


def list_cards(cards):
    for i, card in enumerate(cards, 1):
        text, color = ch.card_parts(card)
        print("%d. [%s] %s" % (i, color or "default", text.strip().splitlines()[0][:50]))


def edit(d, op):
    cards = d["cards"]
    if op == "6":
        d["ticker"] = input("Ticker: ")
        return
    list_cards(cards)
    if op == "2":
        pos, color = len(cards), None
    else:
        pos = index(cards, "Card number: ")
        body, color = ch.card_parts(cards[pos])
        print(body)
    if op == "4":
        if input("Delete? [y/N] ").lower() == "y":
            del cards[pos]
        return
    if op == "5":
        dest = index(cards, "New position: ")
        cards.insert(dest, cards.pop(pos))
        return
    if op == "color":
        colors = ("use default",) + ch.COLORS
        n = choose(colors)
        color = colors[n] if n else None
    else:
        print("Paste replacement text. End with a period alone on a line.")
        body = "\n".join(iter(input, "."))
    cards[pos:pos+1] = [dict(text=body, color=color) if color else body]


def display(d):
    print("1. Default background   2. Individual card background")
    print("3. Card duration        4. Ticker interval   5. Session limit   0. Back")
    op = input("Display: ").strip()
    if op == "1":
        d["background"] = ch.COLORS[choose(ch.COLORS)]
    elif op == "2":
        edit(d, "color")
    elif op in ("3", "4", "5"):
        d[{"3": "hold", "4": "step", "5": "limit"}[op]] = int(input("Seconds: "))
    elif op != "0":
        raise ValueError("Unknown option")
    return op != "0"


def preview(d):
    temp, ticker, cards = ch.program(d)
    print("Full ticker:", ticker)
    for i, (lines, _, bg, fg) in enumerate(cards, 1):
        print("Page %d/%d | %s on %s" % (i, len(cards), fg, bg))
        print(ch.TITLE.center(40))
        print(" " + ch.status(temp)[2:].decode())
        print(" " + ticker[:39])
        print(" " + ch.conditions(temp, 0)[2:].decode(), "="*40, sep="\n")
        for line in lines:
            print("    " + line.ljust(36))
        print("="*40)
        if i < len(cards) and input("Enter: next, Q: back ").lower() == "q":
            break


def timing(d):
    temp, ticker, cards = ch.program(d)
    print("%d cards / %d pages | %s | hold %ds, ticker %ds, limit %ds" %
          (len(d["cards"]), len(cards), d["background"], d["hold"], d["step"], d["limit"]))
    steps = (len(ticker)+5)//6
    if max(len(cards)*d["hold"], steps*d["step"]) > d["limit"]-2:
        print("Warning: full rotation or ticker exceeds session limit.")
    size = len(ch.page(temp, ticker, cards)) + len(ch.END) + steps*45
    size += sum(len(ch.change(a, b)) for a, b in zip(cards, cards[1:]))
    if size + 88 > 4000:
        print("Warning: Qt page buffer may end the show early. Use fewer color changes or shorter text.")


def network(d):
    fields = (("listen_address", "Live IPv4 address"), ("live_port", "Live TCP port"),
              ("preview_port", "Preview port (127.0.0.1)"), ("max_users", "Maximum users (1-32)"),
              ("limit", "Session timeout (5-90 seconds)"))
    draft = d.copy()
    while True:
        print("\nNETWORK SETTINGS - restart server after changing options 1-4")
        for i, (key, label) in enumerate(fields, 1):
            print("%d. %s: %s" % (i, label, draft[key]))
        op = input("0. Save and return   Q. Cancel   Select: ").strip().lower()
        if op == "q":
            return
        if op == "0":
            try:
                ch.validate(draft)
            except ValueError as e:
                print("Not saved:", e)
                continue
            restart = any(draft[k] != d[k] for k, _ in fields[:4])
            current = ch.load()
            current.update({k: draft[k] for k, _ in fields})
            ch.save(current)
            print("Saved. Restart Channel 73 to apply network changes." if restart else
                  "Saved. Timeout applies to new connections.")
            return
        if op not in ("1", "2", "3", "4", "5"):
            print("Unknown option")
            continue
        key, label = fields[int(op)-1]
        value = input(label + " (Enter keeps current): ").strip()
        if value:
            try:
                draft[key] = value if key == "listen_address" else int(value)
            except ValueError:
                print("Enter a whole number.")


def main():
    if not os.path.exists(ch.path(ch.DATA)):
        ch.save(ch.DEFAULT.copy())
    menu = "main"
    while True:
        d = ch.load()
        summary(d)
        timing(d)
        try:
            if menu != "main":
                handler = weather if menu == "7" else display
                changed = handler(d)
                if changed is False:
                    menu = "main"
                if not changed:
                    continue
            else:
                print("Ticker:", d["ticker"])
                print("""1. List cards     2. Add card       3. Edit card
4. Delete card    5. Move card      6. Edit ticker
7. Weather        8. Colors/timing  9. Preview
10. Network settings                0. Exit""")
                op = input("Select: ").strip().lower()
                op = {"a":"2", "e":"3", "d":"4", "t":"6", "s":"7"}.get(op, op)
                if op in ("0", "q"):
                    return
                if op in ("10", "n"):
                    network(d)
                    continue
                if op in ("7", "8"):
                    menu = op
                    continue
                if op == "1":
                    list_cards(d["cards"])
                    continue
                if op == "9":
                    preview(d)
                    continue
                if op in ("2", "3", "4", "5", "6"):
                    edit(d, op)
                elif op == "m":
                    d["manual"] = not d["manual"]
                elif op == "w":
                    d["temp"] = input("Manual weather: ")[:18]
                else:
                    raise ValueError("Unknown option")
            ch.save(d)
            print("Saved.")
        except ch.WEATHER_ERRORS as e:
            print("Could not complete operation:", e)


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        print()
