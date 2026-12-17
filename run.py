"""Runs the pretend hotel for one day:  python run.py

Every second or so: read events, rebuild the picture, fix what needs fixing.
control.json is re-read all the time, so an operator can steer the running program.
"""
import json
import pathlib
import time

from hotel.api import Hotel, clock, minutes
from hotel.planner import SIZE, plan
from hotel.understand import read_comment, read_message, read_notice, write_reply

HERE = pathlib.Path(__file__).parent
KEY = (HERE / ".env").read_text().split("=", 1)[1].strip()


class Desk:
    def __init__(self):
        (HERE / "logs").mkdir(exist_ok=True)
        stamp = time.strftime("%m%d-%H%M%S")
        self.h = Hotel(KEY, HERE / f"logs/api-{stamp}.jsonl")
        self.out = open(HERE / f"logs/run-{stamp}.log", "a", encoding="utf-8")
        self.after, self.events, self.report, self.report_at = 0, {}, {}, -1
        self.rooms, self.b, self.control = [], {}, {}
        self.assigned = {}        # booking -> room we gave it
        self.replied, self.repairs = set(), []
        self.repairing, self.retry = None, {}
        self.auto_blocks = []     # rooms closed because of a notice
        self.said, self.held_until = set(), 0

    def save(self):
        """Remember what was done, so a restart in the middle of the day repeats nothing."""
        (HERE / "logs/state.json").write_text(json.dumps(dict(
            now=self.h.now, wall=time.time(), assigned=self.assigned, replied=sorted(self.replied),
            repairs=self.repairs, repairing=self.repairing)))

    def load(self):
        try:
            s = json.loads((HERE / "logs/state.json").read_text())
        except (OSError, ValueError):
            return
        if s["now"] <= self.h.now and time.time() - s["wall"] < 1800:     # same day, not a new one
            self.assigned, self.replied = s["assigned"], set(s["replied"])
            self.repairs, self.repairing = s["repairs"], s["repairing"]
            self.say(f"continuing the day from {clock(s['now'])}")

    def say(self, text, once=False):
        if once and text in self.said:
            return
        self.said.add(text)
        line = f"{clock(self.h.now)} {text}"
        print(line, flush=True)
        self.out.write(line + "\n")
        self.out.flush()

    # ---------- what is going on ----------
    def read(self):
        try:
            self.control = json.loads((HERE / "control.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        while True:
            d = self.h.get(f"/events?after={self.after}")
            if not d:
                break
            for e in d.get("events", []):
                if e["event_id"] not in self.events:   # the feed repeats old events
                    self.events[e["event_id"]] = e
                    self.say(f"EVENT {e['event_id']} {e['type']} {e.get('occurred_at')} "
                             + json.dumps(e["data"], ensure_ascii=False))
                    self.on_event(e)
            stuck = d.get("next", self.after) == self.after
            self.after = d.get("next", self.after)
            if stuck or len(d.get("events", [])) < 50:
                break
        d = self.h.get("/rooms")
        if d:
            self.rooms = d["rooms"]
        if self.report_at < 0 or self.h.now // 60 != self.report_at // 60:
            got = self.h.bookings()
            if got and got[0] != self.report_at:
                self.report_at = got[0]
                for x in got[1]:
                    self.report[x["booking_id"]] = x
                    if x.get("comment"):
                        self.say(f"COMMENT {x['booking_id']} {x['comment']!r} -> {read_comment(x['comment'])}", once=True)
        self.rebuild()

    def rebuild(self):
        """The report can be an hour old, so the events always win over it."""
        b = {k: dict(v) for k, v in self.report.items()}
        for e in sorted(self.events.values(), key=lambda e: (minutes(e["occurred_at"]), e["seq"])):
            d, t = e["data"], e["type"]
            bid = d.get("booking_id")
            if t == "booking.created":
                b.setdefault(bid, dict(d))
            elif bid and bid not in b:
                b[bid] = {"booking_id": bid}
            if t == "booking.changed":
                for part in [d] + [v for v in d.values() if isinstance(v, dict)]:
                    b[bid].update({k: v for k, v in part.items() if not isinstance(v, dict)})
            elif t == "booking.cancelled":
                b[bid]["status"] = "cancelled"
            elif t == "guest.arrived" and b[bid].get("status") not in ("cancelled",):
                b[bid].update(status="arrived", arrived=minutes(e["occurred_at"]))
            elif t == "guest.checked_out":
                b[bid]["status"] = "checked_out"
        self.b = b

    def on_event(self, e):
        d = e["data"]
        if e["type"] == "repair.finished":
            if self.repairing and self.repairing[0] == d["room"]:
                self.repairing = None
        elif e["type"] == "notice":
            b = read_notice(d.get("text"), minutes(e["occurred_at"]))
            self.say(f"*** NOTICE *** {d.get('text')} | read as {b}")
            if b:
                self.auto_blocks.append(dict(rooms=b["rooms"], floors=b["floors"],
                                             **{"from": clock(b["start"]), "to": clock(b["end"]), "due": clock(b["due"])}))
        elif e["type"] == "booking.created" and d.get("comment"):
            self.say(f"COMMENT {d['booking_id']} {d['comment']!r} -> {read_comment(d['comment'])}", once=True)

    def room_of(self, bid):
        return next((r["room"] for r in self.rooms if r["occupied_by"] == bid), None)

    def closures(self):
        """The operator's list replaces the automatic one as soon as it exists."""
        return self.control.get("blocked", self.auto_blocks)

    def blocks(self, at):
        """Rooms closed by the operator at minute `at` (looking a bit ahead)."""
        out = set()
        for x in self.closures():
            if (minutes(x.get("from")) or 0) <= at <= (minutes(x.get("to")) or 9999):
                out |= {r["room"] for r in self.rooms if r["room"] in x.get("rooms", []) or r["floor"] in x.get("floors", [])}
        return out

    def post(self, path, body, wait=4):
        """Send an action, but not the same failing one again and again."""
        k = path + json.dumps(body)[:60]
        if self.h.now < self.retry.get(k, 0):
            return None
        code, data = self.h.call("POST", path, body)
        ok = 200 <= code < 300
        self.say(f"{'OK  ' if ok else 'FAIL'} {path} {json.dumps(body, ensure_ascii=False)[:420]}"
                 + ("" if ok else f" -> {code} {data}"))
        self.retry[k] = self.h.now + wait
        self.h.last_error = None if ok else (code, str(data))
        return ok

    # ---------- rooms ----------
    def need(self, bid, x, at):
        w = read_comment(x.get("comment"))
        w.update(self.control.get("wishes", {}).get(bid, {}))
        size = max(SIZE.get(str(x.get("room_type", "single")).lower(), 1), w.get("min_size", 1))
        return dict(size=size, step_free=bool(x.get("step_free")) or bool(w.get("step_free")),
                    min_floor=w.get("min_floor", 1), max_floor=w.get("max_floor", 4),
                    avoid=set(w.get("avoid", [])), at=at)

    def give_rooms(self):
        now = self.h.now
        closed_now = self.blocks(now)
        needs, movers = {}, set()
        for bid, x in self.b.items():
            st, here = x.get("status"), self.room_of(bid)
            if st == "expected":
                at = minutes(x.get("arrival_time"))
                needs[bid] = self.need(bid, x, max(at if at is not None else now + 60, now))
            elif st == "arrived" and not here and now - x["arrived"] <= 40:
                needs[bid] = self.need(bid, x, now)
            elif here and st in ("in_house", "arrived"):
                must = here in self.blocks(now) or bid in self.control.get("move", [])
                if must and self.control.get("move_guests", True):
                    needs[bid] = self.need(bid, x, now)
                    needs[bid]["avoid"] |= {here}
                    movers.add(bid)
        ready, queue = {}, 0
        for r in self.rooms:
            n, occ = r["room"], r["occupied_by"]
            guest = self.b.get(occ, {}) if occ else {}
            if occ and guest.get("status") not in ("expected", "cancelled"):
                due = minutes(guest.get("checkout_due"))
                ready[n] = None if due is None else max(due, now) + (120 if due > now else 180)
            elif r["cleaner_inside"]:
                ready[n] = now + 25
            elif not r["clean"]:
                queue += 1
                ready[n] = now + 35 + 15 * (queue // 2)
            else:
                ready[n] = now
            for x in self.closures():
                if r["room"] in x.get("rooms", []) or r["floor"] in x.get("floors", []):
                    end = minutes(x.get("to"))
                    if now <= (end or 9999):
                        ready[n] = None if end is None or ready[n] is None else max(ready[n], end + 1)
            if n in (self.repairing or ())[:1] and not occ:
                ready[n] = max(ready[n] or now, now + 45)
        current = dict(self.assigned)
        self.plan = plan(needs, self.rooms, ready, current)
        for bid, n in self.control.get("assign", {}).items():
            if bid in needs:
                self.plan[bid] = n
        for bid in needs:
            if bid not in self.plan:
                self.say(f"WARN no suitable room for {bid} {needs[bid]}", once=True)
        self.needs = needs
        moved = False
        for bid in sorted(needs, key=lambda k: needs[k]["at"]):
            n = self.plan.get(bid)
            soon = needs[bid]["at"] - now <= 75
            if not n or not soon or ready[n] is None or ready[n] > now or n in closed_now:
                continue
            if self.assigned.get(bid) == n and self.b[bid].get("status") == "expected":
                continue
            holder = [b for b, r in self.assigned.items() if r == n and b != bid and b in needs]
            if holder and self.b[bid].get("status") == "expected":
                continue                        # wait until the other booking was moved away
            if self.post("/assign", {"booking_id": bid, "room": n}):
                self.assigned[bid] = n
                moved = moved or bid in movers
        if moved:                               # see the emptied rooms before sending cleaners
            d = self.h.get("/rooms")
            if d:
                self.rooms = d["rooms"]

    # ---------- cleaning ----------
    def clean(self):
        now = self.h.now
        busy = sum(r["cleaner_inside"] for r in self.rooms)
        since = {e["data"]["room"]: minutes(e["occurred_at"]) for e in self.events.values() if e["type"] == "guest.checked_out"}
        wanted = {n: self.needs[b]["at"] for b, n in self.plan.items()}
        dirty = [r["room"] for r in self.rooms if not r["clean"] and not r["cleaner_inside"] and not r["occupied_by"]
                 and r["room"] not in self.control.get("no_clean", [])]
        for x in self.closures():               # rooms a notice wants ready go before everything else
            for r in self.rooms:
                if r["room"] in x.get("rooms", []) or r["floor"] in x.get("floors", []):
                    wanted[r["room"]] = min(wanted.get(r["room"], 9999), (minutes(x.get("due")) or now) - 1440)
        dirty.sort(key=lambda n: min(since.get(n, 360) + 200, wanted.get(n, 9999) - 40))
        for n in dirty:
            if busy >= self.control.get("cleaners", 2):
                break
            if self.post("/clean", {"room": n}):
                busy += 1

    # ---------- guests ----------
    def messages(self):
        for e in list(self.events.values()):
            if e["type"] != "message.received":
                continue
            d = e["data"]
            mid, bid = d["message_id"], d["booking_id"]
            if mid in self.replied:
                continue
            r = read_message(d["text"])
            mine = self.control.get("replies", {}).get(mid)
            age = self.h.now - minutes(e["occurred_at"])
            if mine:
                r.update({k: v for k, v in mine.items() if k in ("topics", "escalate", "repair")})
            elif age < (10 if "safety" in r["topics"] else self.control.get("hold", 0 if r["sure"] else 22)):
                self.say(f"{'HOLD' if r['sure'] else 'UNSURE'} {mid} {d['text']!r} would be {r['topics']} "
                         f"repair={r['repair']} escalate={r['escalate']}", once=True)
                continue
            body = dict(message_id=mid, text=(mine or {}).get("text") or write_reply(d["text"], r["topics"]),
                        topics=r["topics"], escalate=r["escalate"])
            ok = self.post("/reply", body)
            if ok is False and "already has a reply" in self.h.last_error[1] and age > 60:
                r["repair"] = False             # answered before a restart, so repair was sent too
            if ok or (ok is False and 400 <= self.h.last_error[0] < 500):
                self.replied.add(mid)
            if r["repair"] and not any(x[1] == mid for x in self.repairs):
                self.repairs.append([bid, mid, minutes(e["occurred_at"]), "safety" in r["topics"], False])

    def repair(self):
        if self.repairing and self.h.now - self.repairing[1] > 55:
            self.repairing = None               # the finished event never came
        if self.repairing:
            return
        todo = sorted((x for x in self.repairs if not x[4]), key=lambda x: (not x[3], x[2]))
        for n in self.control.get("repair", []):
            if n not in self.said:
                todo.insert(0, [None, n, 0, False, False])
        for x in todo:
            room = self.room_of(x[0]) if x[0] else x[1]
            if not room:
                last = [e["data"]["room"] for e in self.events.values()
                        if e["type"] == "guest.checked_out" and e["data"]["booking_id"] == x[0]]
                room = last[0] if last else None
            if not room:
                self.say(f"WARN repair asked by {x[0]} but it has no room", once=True)
                continue
            ok = self.post("/repair", {"room": room})
            if ok is False and "busy until" in self.h.last_error[1]:
                free = minutes(self.h.last_error[1].split("busy until")[1][:6])
                self.repairing = ("?", free - 55)   # look again when that job is over
                return
            if ok:
                self.repairing, x[4] = (room, self.h.now), True
                for y in self.repairs:          # one visit covers every fault reported so far
                    if self.room_of(y[0]) == room:
                        y[4] = True
                if not x[0]:
                    self.said.add(x[1])
            return

    def run(self):
        self.h.get("/status")
        self.say("program started")
        self.load()
        while True:
            s = self.h.get("/status") if time.time() > self.held_until else {}
            if s:
                self.held_until = time.time() + 10
                if s.get("finished"):
                    self.say(f"day finished {s}")
                    return
            for step in (self.read, self.messages, self.repair, self.give_rooms, self.clean):
                try:
                    step()
                except Exception as err:         # one odd answer must not stop the hotel
                    self.say(f"ERROR {step.__name__}: {err!r}")
            self.save()
            time.sleep(0.2)


def wait_for_day():
    """Return once a day is running, so the program can be started before the day is."""
    h, told = Hotel(KEY, HERE / "logs/waiting.jsonl"), False
    while True:
        code, d = h.call("GET", "/status", tries=1)
        if code == 200 and d.get("finished") is False:
            return
        if not told:
            print(f"waiting for a day to start ({code} {d})", flush=True)
            told = True
        time.sleep(1.5)


if __name__ == "__main__":
    (HERE / "logs").mkdir(exist_ok=True)
    wait_for_day()
    Desk().run()
