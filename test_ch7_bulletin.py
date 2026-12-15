import time
import unittest
from unittest.mock import Mock, patch

import ch7_bulletin as ch


class BulletinWeatherTests(unittest.TestCase):
    def test_clock_and_alternating_conditions_fit_viewdata_rows(self):
        with patch.object(ch.time, "strftime", side_effect=["Sat Mar 23", "08:14 PM"]) as clock:
            row = ch.status(["70F"])
        self.assertEqual(clock.call_args_list[1][0][0], "%I:%M %p")
        self.assertEqual(row[2:].decode(), "SAT MAR 23                      8:14 PM")
        self.assertEqual(len(row[2:]), 39)
        weather = ["70F SUNNY", "WIND NW 8 MPH"]
        self.assertEqual(ch.conditions(weather, 0)[2:].decode().strip(), weather[0])
        self.assertEqual(ch.conditions(weather, 10)[2:].decode().strip(), weather[1])
        self.assertEqual(ch.conditions(weather, 20)[2:].decode().strip(), weather[0])

    def test_wind_conversion_missing_direction_and_calm(self):
        p = {"windSpeed": {"value": 16.0934, "unitCode": "wmoUnit:km_h-1"},
             "windDirection": {"value": 315}}
        self.assertEqual(ch.wind_text(p), "WIND NW 10 MPH")
        p["windDirection"]["value"] = None
        self.assertEqual(ch.wind_text(p), "WIND 10 MPH")
        p["windSpeed"]["value"] = 0
        self.assertEqual(ch.wind_text(p), "WIND CALM")
        self.assertEqual(ch.wind_text({}), "")
        p["windSpeed"] = {"value": 10, "unitCode": "unknown"}
        with self.assertRaises(ValueError):
            ch.wind_text(p)

    def test_refresh_replaces_stale_wind_with_current_observation(self):
        key = ("KCSV", "TNZ031", "", "")
        observation = {"temperature": {"value": 20}, "textDescription": "Clear",
                       "windSpeed": {"value": 16.0934, "unitCode": "wmoUnit:km_h-1"},
                       "windDirection": {"value": 315}}
        w = {"key": list(key), "wind": "OLD WIND"}
        with patch.object(ch, "cached", return_value=w), \
             patch.object(ch, "active_alerts", return_value=[]), \
             patch.object(ch, "fetch", return_value={"properties": observation}), \
             patch.object(ch, "forecast"), patch.object(ch, "write"):
            ch.refresh(key, True)
            self.assertEqual(w["wind"], "WIND NW 10 MPH")
            observation["windSpeed"]["value"] = None
            ch.refresh(key, True)
        self.assertNotIn("wind", w)

    def test_forecast_uses_nws_period_name(self):
        period = {"endTime": "2027-01-02T18:00:00-06:00",
                  "startTime": "2027-01-02T06:00:00-06:00",
                  "name": "Tomorrow", "temperature": 55, "temperatureUnit": "F",
                  "shortForecast": "Sunny"}
        w = {"grid": "gridpoints/TEST/1,1/forecast"}
        with patch.object(ch, "fetch", return_value={"properties": {"periods": [period]}}):
            ch.forecast(("KCSV", "TNZ031", "", ""), w)
        self.assertEqual(w["forecast"][0][1], "Tomorrow: 55F Sunny")

    def test_forecast_location_and_alert_priority(self):
        d = dict(ch.DEFAULT, **ch.OPTIONS)
        d.update(manual=False, location="Cookeville, TN")
        end = time.time() + 3600
        w = {"temp": "65F CLOUDY", "wind": "WIND S 5 MPH",
             "forecast": [(end, "Today: 70F Sunny"), (end, "Tonight: 45F Clear")]}
        with patch.object(ch, "cached", return_value=w):
            weather, ticker, _ = ch.program(d)
        self.assertEqual(weather, ["65F CLOUDY", "WIND S 5 MPH"])
        self.assertIn("Cookeville, TN forecast for Today: 70F Sunny", ticker)
        self.assertIn("Cookeville, TN forecast for Tonight: 45F Clear", ticker)
        d["location"] = ""
        w["alerts"] = [{"priority": True, "expiry": end, "ticker": "TORNADO WARNING",
                        "body": "TORNADO WARNING"}]
        with patch.object(ch, "cached", return_value=w):
            _, ticker, _ = ch.program(d)
        self.assertEqual(ticker, "TORNADO WARNING")
        w["alerts"] = []
        with patch.object(ch, "cached", return_value=w):
            _, ticker, _ = ch.program(d)
        self.assertIn("station KCSV forecast for Today:", ticker)

    def test_viewdata_updates_conditions_and_ticker_on_separate_rows(self):
        d = dict(ch.DEFAULT, **ch.OPTIONS)
        d.update(hold=12, step=2, limit=20)
        weather = ["70F SUNNY", "WIND NW 8 MPH"]
        cards = ch.pages([("TEST", 0, "blue")])
        conn = Mock()
        with patch.object(ch, "program", return_value=(weather, "HELLO", cards)), \
             patch.object(ch, "wait", return_value=True), \
             patch.object(ch, "status", return_value=b"\x1bC" + b" " * 39):
            ch.broadcast(conn, d, 0)
        stream = b"".join(call[0][0] for call in conn.sendall.call_args_list)
        first = conn.sendall.call_args_list[0][0][0]
        self.assertLess(first.index(ch.ribbon("HELLO", 0)), first.index(ch.conditions(weather, 0)))
        self.assertIn(b"\x1e\n\n\n\n" + ch.conditions(weather, 10), stream)
        self.assertIn(b"\x1e\n\n\n" + ch.ribbon("HELLO", 1), stream)

    def test_viewdata_clock_transmits_only_when_minute_changes(self):
        d = dict(ch.DEFAULT, **ch.OPTIONS)
        d.update(hold=4, step=2, limit=10)
        cards = ch.pages([("TEST", 0, "blue")])
        conn = Mock()
        first = b"\x1bC" + b"FIRST".ljust(39)
        second = b"\x1bC" + b"SECOND".ljust(39)
        with patch.object(ch, "program", return_value=(["70F"], "HI", cards)), \
             patch.object(ch, "wait", return_value=True), \
             patch.object(ch, "status", side_effect=[first, first, first, second, second, second]):
            ch.broadcast(conn, d, 0)
        stream = b"".join(call[0][0] for call in conn.sendall.call_args_list)
        self.assertEqual(stream.count(b"\x1e\n\n" + second), 1)
        self.assertNotIn(b"\x1e\n\n" + first, stream)


if __name__ == "__main__":
    unittest.main()
