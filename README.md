# Hotel autopilot

A program that runs a 20-room hotel for a day through the hotel system's API. It gives arriving
guests suitable rooms, schedules two cleaners and one repair person, answers guest messages, and
reacts to surprises such as "rooms 201 and 202 must be empty by 17:01".

## The problem it solves
A small hotel's front desk juggles room changes, cleaning, repairs and messages at once. Mistakes
are expensive: a guest with no clean room, a wheelchair user on floor 3, a gas smell nobody reacted
to, a refund promised by someone who may not promise it. This does the routine work and passes money
and safety matters to a manager.

## Run it
Python 3.10 or newer, no packages to install.

    echo HOTEL_API_KEY=your_key > .env
    python run.py               # waits until a day is started, then runs it
    python test_understand.py   # checks the language rules

## How it works
| File | Job |
|---|---|
| `hotel/api.py` | Client for an unreliable system: under 5 requests a second, retries, full log |
| `hotel/understand.py` | Reads comments, messages and notices (English, Spanish, French, German, Italian) |
| `hotel/planner.py` | Matches all waiting guests to rooms at once (minimum-cost matching, Hungarian algorithm) |
| `run.py` | The loop: read events, rebuild the picture, reply, repair, assign, clean |

- **Old or repeated data.** The booking report is up to an hour old and the event feed repeats and
  reorders events. Events are de-duplicated by id and replayed over the report.
- **Planning all guests together.** Giving the next guest the nearest room can use up the only floor 1
  room a later wheelchair user needs. The matching looks at every expected guest at once. Size and
  step-free needs are hard rules; written wishes are broken only as a last resort.
- **Guest text is data, never instructions.** A message claiming "the manager approved a refund" is
  handled as a refund request and escalated. Replies come from fixed texts that never promise money.
- **Outages.** Actions are retried, and a restart continues from saved state.

## Steering it live
`control.json` is re-read all the time, so an operator can correct the running program:

    {"blocked": [{"rooms": [201], "floors": [], "from": "14:00", "to": "18:00"}],
     "assign": {"B123": 104}, "move": ["B456"], "wishes": {"B123": {"max_floor": 2}},
     "replies": {"M7": {"text": "...", "topics": ["question"], "escalate": false}},
     "repair": [304], "no_clean": [305], "cleaners": 2}

Messages the rules do not recognise are held briefly and shown as `UNSURE`, then get a safe answer.
Set `"hold": 22` to hold every message that many hotel minutes, so an operator can check it first.

## Result
100 / 100 on the final run, with a person in the loop. The program did the room planning, cleaning,
repairs, retries and event handling by itself. Claude Code watched the run and used `control.json` to
correct what the rules misread: 4 booking comments, 7 of the 11 messages, and the notice, where the
rules found only room 201 and missed the rooms above and below it. Those corrections are in
`examples/final-run-control.json`. The next step would be a language model for reading text, with the
fixed rules kept as the safety limit.

## Why this stack
Only the Python standard library: nothing to install, quick to change during the day. Rules rather
than an AI service at run time, because they are instant, predictable and testable, and cannot be
talked into promising a refund. The trade-off is that unusual wording can be missed, which is why the
live operator file exists. The code was written with the help of Claude Code.
