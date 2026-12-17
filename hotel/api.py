"""Careful client for the old hotel system: rate limit, retries, time tracking, full log."""
import json
import re
import time
import urllib.error
import urllib.request

BASE = "https://ai-interview.azzurrohotels.com/api/hotel/v1"


def minutes(value):
    """Turn '17:35', '6:35pm', '1735' or an ISO timestamp into minutes after midnight."""
    if value is None:
        return None
    s = str(value).strip().lower().replace(".", ":")
    m = re.search(r"(\d{1,2}):?(\d{2})?\s*([ap])?:?(?:m\b)?", s.split("t")[-1])
    if not m:
        return None
    h, mi = int(m[1]), int(m[2] or 0)
    if m[3] == "p" and h < 12:
        h += 12
    if m[3] == "a" and h == 12:
        h = 0
    return h * 60 + mi


def clock(m):
    return "--:--" if m is None else f"{int(m) // 60:02d}:{int(m) % 60:02d}"


class Hotel:
    GAP = 0.23  # stay under 5 requests a second

    def __init__(self, key, log_path):
        self.key, self.now, self.last = key, 360, 0.0
        self.log = open(log_path, "a", encoding="utf-8")

    def call(self, method, path, body=None, tries=6):
        """Return (status, data). Retries outages, rate limits and unreadable answers."""
        code, data = 0, {}
        for attempt in range(tries):
            time.sleep(max(0, self.last + self.GAP - time.time()))
            self.last = time.time()
            req = urllib.request.Request(
                BASE + path, method=method,
                data=None if body is None else json.dumps(body).encode(),
                headers={"Authorization": "Bearer " + self.key,
                         "Content-Type": "application/json"})
            retry_after = 0
            try:
                with urllib.request.urlopen(req, timeout=8) as r:
                    code, raw = r.status, r.read().decode()
            except urllib.error.HTTPError as e:
                code, raw = e.code, e.read().decode(errors="replace")
                try:
                    retry_after = float(e.headers.get("Retry-After") or 0)
                except ValueError:
                    pass
            except Exception as e:  # timeouts, resets
                code, raw = 0, json.dumps({"error": repr(e)})
            self.log.write(json.dumps([time.time(), method + " " + path, body, code, raw]) + "\n")
            self.log.flush()
            try:
                data = json.loads(raw)
            except ValueError:
                data, code = {"error": "unreadable answer"}, 0
            if isinstance(data, dict) and data.get("hotel_time"):
                self.now = max(self.now, minutes(data["hotel_time"]))
            if code and code != 429 and code < 500:
                break
            time.sleep(min(5, max(retry_after, 0.4 * (attempt + 1))))
        return code, data

    def get(self, path):
        code, data = self.call("GET", path)
        return data if code == 200 else None

    def bookings(self):
        """All pages of the report, or None if any page failed or the report rolled over."""
        out, page, pages, stamp = [], 1, 1, None
        while page <= pages:
            d = self.get(f"/bookings?page={page}")
            if not d or stamp not in (None, d.get("report_time")):
                return None
            stamp, pages = d.get("report_time"), d.get("pages", 1)
            out += d.get("bookings", [])
            page += 1
        return minutes(stamp), out
