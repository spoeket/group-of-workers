"""Christmas performance reviews: one card per worker, built from the armory.

Every character page on the armory carries its data as JSON in a
<script id="char-data"> tag: gearscore, average item level, every equipped
item, talents. We read that, keep a compact copy in reviews-data.json, and
render the cards between the <!--REVIEWS--> markers in index.html.

The armory only refreshes a character when a person looks them up on the site,
so a card can be weeks old. The card says when it was last checked and tells
the worker to look themselves up. A failed fetch keeps yesterday's copy, and
nothing here can stop the roster update.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

CHAR_URL = "https://armorywowforever.com/c/forever/eu/pvp/{slug}"
CHAR_DATA = re.compile(
    r'<script type="application/json" id="char-data">(.*?)</script>', re.S
)
STALE_DAYS = 14
PAUSE_SECONDS = 1.0  # be polite: one page a second

QUALITY = {
    "POOR": "poor",
    "COMMON": "common",
    "UNCOMMON": "unc",
    "RARE": "rare",
    "EPIC": "epic",
    "LEGENDARY": "legendary",
}

# Slots every worker is expected to fill, in the order Santa checks them.
UNIFORM = [
    ("Head", "a helmet"),
    ("Chest", "a chest piece"),
    ("Legs", "pants"),
    ("Feet", "shoes"),
    ("Main Hand", "a weapon"),
    ("Shoulders", "shoulders"),
    ("Hands", "gloves"),
    ("Waist", "a belt"),
    ("Wrist", "bracers"),
    ("Back", "a cloak"),
    ("Neck", "a necklace"),
    ("Ring 1", "a ring"),
    ("Ring 2", "a second ring"),
    ("Trinket 1", "a trinket"),
    ("Trinket 2", "a second trinket"),
]
ARMOUR = 10  # the first ten UNIFORM slots; rings and trinkets come later in life
NOT_GEAR = {"Shirt", "Tabard", "Ammo"}
# Left out of the wishlist too: relics (librams, totems) sit at ilvl 10 forever.
NOT_WISHED = NOT_GEAR | {"Ranged"}

RATINGS = [
    # (min item level / level, stars, verdict)
    (0.90, 5, "EXCEEDS EXPECTATIONS"),
    (0.60, 4, "Strong performer"),
    (0.48, 3, "Meets expectations"),
    (0.30, 2, "Needs improvement"),
    (0.0, 1, "SEE ME IN MY OFFICE"),
]

COMMENTS = {
    5: [
        "A role model for the company. Please stop making the rest of us look bad.",
        "Outstanding. Has been promoted to Holiday Party Planner (unpaid).",
        "HR has nothing to add. HR is a little scared.",
    ],
    4: [
        "Solid work this quarter. Keep it up and u might get a desk.",
        "Shows real initiative. Has been seen inside dungeons on purpose.",
        "Good numbers. Management is cautiously optimistic.",
    ],
    3: [
        "Does the job. Turns up to standup. No notes.",
        "Gear is fine. Fine is a word we use in reviews.",
        "Meets the bar. The bar is in Orgrimmar and it serves Thunder Ale.",
    ],
    2: [
        "Gear is behind the level. Please visit a vendor before the new year.",
        "We believe in u. Ur gear does not.",
        "Has potential. Has also been wearing the same boots since level 12.",
    ],
    1: [
        "Came to work in pyjamas. Again.",
        "HR has opened a ticket about ur equipment. Ticket priority: HIGH.",
        "We had to check twice to see if u were wearing anything at all.",
    ],
}

NAKED = "Turned up to work missing {n} pieces of uniform. HR has been notified."
NO_SHIRT = "VIOLATION (no shirt)"


# ------------------------------------------------------------------- fetch

def slug(name: str) -> str:
    return urllib.parse.quote(name.replace(" ", "-"))


def parse_character(document: str) -> dict | None:
    """The compact record we keep, or None when the page has no data yet."""
    match = CHAR_DATA.search(document)
    if not match:
        return None
    data = json.loads(match.group(1))
    if not data.get("items") and not data.get("gearscore"):
        return None
    groups = data.get("talents") or []
    active = next((g for g in groups if g.get("active")), groups[0] if groups else None)
    return {
        "level": data.get("level"),
        "fetchedAt": data.get("fetchedAt"),
        "lastLogin": data.get("lastLogin"),
        "gearscore": data.get("gearscore"),
        "ilvl": data.get("averageIlvl"),
        "ninja": bool(data.get("ninjaLooter")),
        "spec": [[t.get("name", ""), t.get("points", 0)] for t in (active or {}).get("trees", [])],
        "items": [
            [i.get("slotName", ""), i.get("name", ""), i.get("quality", ""), i.get("ilvl", 0)]
            for i in data.get("items", [])
        ],
    }


def refresh(members: list[dict], stored: dict, fetch: Callable[[str], str], live=None) -> dict:
    """Fetch every member: Blizzard's API first when `live` is a blizzard.Client,
    then the armory page. Keeps the old record for any that fail both."""
    fresh = {}
    now_ms = int(time.time() * 1000)
    for index, member in enumerate(members):
        name = member["name"]
        if index:
            time.sleep(PAUSE_SECONDS)
        record = None
        if live is not None:
            try:
                import blizzard
                record = blizzard.character(live, name, now_ms)
            except Exception as error:
                print("blizzard review failed for %s: %s" % (name, error))
        if record is None:
            try:
                record = parse_character(fetch(CHAR_URL.format(slug=slug(name))))
            except Exception as error:  # one bad page must not sink the rest
                print("armory review failed for %s: %s" % (name, error))
        if record is None:
            record = stored.get(name)
        if record is not None:
            fresh[name] = record
    return fresh


# ------------------------------------------------------------------ render

def pick(options: list[str], seed: str) -> str:
    digest = hashlib.md5(seed.encode("utf-8")).hexdigest()
    return options[int(digest, 16) % len(options)]


def spec_text(spec: list) -> str:
    if not spec or not any(points for _, points in spec):
        return "No talents picked (still in onboarding)"
    top = max(spec, key=lambda tree: tree[1])[0]
    return "%s (%s)" % (top, "/".join(str(points) for _, points in spec))


QUALITY_SCORE = {"POOR": 0, "COMMON": 1, "UNCOMMON": 2, "RARE": 3, "EPIC": 4, "LEGENDARY": 5}
# When item levels are missing we judge on item colour instead:
# (min average quality over the uniform slots, empty = 0, stars, verdict)
QUALITY_RATINGS = [(2.7, 5), (2.2, 4), (1.6, 3), (1.0, 2), (0.0, 1)]


def levels_known(items: list) -> bool:
    """True when most worn gear came with an item level."""
    gear = [item for item in items if item[0] not in NOT_GEAR]
    return bool(gear) and sum(1 for item in gear if item[3]) >= 0.75 * len(gear)


def quality_average(items: list) -> float:
    worn = {item[0]: item for item in items}
    slots = [slot for slot, _ in UNIFORM[:ARMOUR]]
    return sum(QUALITY_SCORE.get(worn[s][2], 1) if s in worn else 0 for s in slots) / len(slots)


def rating(record: dict) -> tuple[int, str]:
    items = record.get("items") or []
    verdicts = {stars: verdict for _, stars, verdict in RATINGS}
    if not levels_known(items):
        average = quality_average(items)
        for floor, stars in QUALITY_RATINGS:
            if average >= floor:
                return stars, verdicts[stars]
    level = record.get("level") or 1
    ratio = (record.get("ilvl") or 0) / level
    for floor, stars, verdict in RATINGS:
        if ratio >= floor:
            return stars, verdict
    return 1, RATINGS[-1][2]


def award_score(record: dict) -> tuple:
    # Gear colour first: it is there for everyone, item levels sometimes aren't.
    items = record.get("items") or []
    ilvl = (record.get("ilvl") or 0) if levels_known(items) else 0
    return (round(quality_average(items), 1), record.get("level") or 0, ilvl)


def item_html(item: list) -> str:
    slot, name, quality, ilvl = item
    text = '<span class="%s">[%s]</span>' % (QUALITY.get(quality, "common"), html.escape(name))
    if ilvl:
        text += " (ilvl %s)" % html.escape(str(ilvl))
    return text


def wishlist(items: list, seed: str) -> str:
    worn = {item[0] for item in items}
    gaps = [gift for slot, gift in UNIFORM[:ARMOUR] if slot not in worn]
    if gaps:
        return "%s (currently: NOTHING)" % pick(gaps, seed)
    gear = [item for item in items if item[0] not in NOT_WISHED]
    if not gear:
        return "literally anything"
    worst = min(gear, key=lambda item: (item[3], QUALITY_SCORE.get(item[2], 1)))
    slot = re.sub(r"\s*\d+$", "", worst[0]).lower()
    return "an upgrade for ur %s (currently: %s)" % (slot, item_html(worst))


def best_work(items: list) -> str:
    gear = [item for item in items if item[0] not in NOT_GEAR]
    if not gear:
        return "nothing. there is nothing."
    top = max(gear, key=lambda item: (QUALITY_SCORE.get(item[2], 1), item[3]))
    return item_html(top)


def dress_code(items: list) -> str:
    shirt = next((item for item in items if item[0] == "Shirt"), None)
    if shirt is None:
        return NO_SHIRT
    return '<span class="common">%s</span>' % html.escape(shirt[1])


def day(millis: int | None) -> str:
    if not millis:
        return "never"
    return datetime.fromtimestamp(millis / 1000, timezone.utc).strftime("%m/%d/%Y")


def money(copper: int) -> str:
    gold, rest = divmod(int(copper), 10000)
    return "%sg" % "{:,}".format(gold) if gold else "%ss" % (rest // 100)


def num(value: int) -> str:
    return "<b>%s</b>" % "{:,}".format(int(value))


# Timesheet lines, in the order we'd rather show them. Up to TIMESHEET_LINES.
TIMESHEET = [
    ("deaths", lambda s: "Workplace incidents: %s deaths%s" % (
        num(s["deaths"]),
        " (%s from falling. Mind the stairs)" % num(s["falls"]) if s.get("falls") else
        " (%s drowned. Swimming is not in ur job description)" % num(s["drowned"]) if s.get("drowned") else "")),
    ("quests", lambda s: "Tasks completed: %s quests%s" % (
        num(s["quests"]),
        " (%s abandoned)" % num(s["abandoned"]) if s.get("abandoned") else "")),
    ("gold", lambda s: "Salary: <b>%s</b> looted" % money(s["gold"])),
    ("kills", lambda s: "Customers handled: %s kills" % num(s["kills"])),
    ("drinks", lambda s: "Coffee breaks: %s drinks" % num(s["drinks"])),
    ("food", lambda s: "Lunch breaks: %s meals" % num(s["food"])),
    ("hearth", lambda s: "Went home early: %s hearthstones" % num(s["hearth"])),
    ("flights", lambda s: "Business trips: %s flights" % num(s["flights"])),
    ("hugs", lambda s: "HR complaints: %s hug%s" % (num(s["hugs"]), "" if s["hugs"] == 1 else "s")),
    ("lols", lambda s: "Laughed in meetings: %s times" % num(s["lols"])),
    ("summons", lambda s: "Summoned to the office: %s times" % num(s["summons"])),
    ("critters", lambda s: "Office pests removed: %s critters" % num(s["critters"])),
    ("duels_lost", lambda s: "Disputes with coworkers lost: %s duels" % num(s["duels_lost"])),
    ("fish", lambda s: "Team fishing trips: %s fish" % num(s["fish"])),
    ("bandages", lambda s: "First aid kit used: %s bandages" % num(s["bandages"])),
    ("rezzed", lambda s: "Brought back from the dead: %s times" % num(s["rezzed"])),
    ("points", lambda s: "Achievement points: %s" % num(s["points"])),
]
TIMESHEET_LINES = 6

# Guild-wide awards: (title, how to score a record). Highest score wins; 0 never.
AWARDS = [
    ("EMPLOYEE OF THE MONTH", lambda r: award_score(r)),
    ("MOST WORKPLACE INCIDENTS", lambda r: (r.get("stats") or {}).get("deaths", 0)),
    ("HARDEST WORKER", lambda r: (r.get("stats") or {}).get("quests", 0)),
    ("COFFEE ADDICT", lambda r: (r.get("stats") or {}).get("drinks", 0)),
    ("HIGHEST PAID", lambda r: (r.get("stats") or {}).get("gold", 0)),
    ("TEAM FISHERMAN", lambda r: (r.get("stats") or {}).get("fish", 0)),
    ("FREQUENT FLYER", lambda r: (r.get("stats") or {}).get("flights", 0)),
]


ALWAYS = ("deaths", "quests")
SPICY = ("hugs", "lols", "summons", "duels_lost", "critters", "fish")


def timesheet(stats: dict, seed: str = "") -> list[str]:
    """Deaths and quests for everyone, then the rarer fun ones, then a
    per-worker mix of the rest so the cards don't all read the same."""
    lines = {key: line for key, line in TIMESHEET}
    have = [key for key, _ in TIMESHEET if stats.get(key)]
    chosen = [key for key in ALWAYS if key in have]
    chosen += [key for key in SPICY if key in have][:2]
    rest = [key for key in have if key not in chosen]
    rest.sort(key=lambda key: hashlib.md5((seed + key).encode("utf-8")).hexdigest())
    chosen += rest[: max(0, TIMESHEET_LINES - len(chosen))]
    order = [key for key, _ in TIMESHEET]
    return [lines[key](stats) for key in sorted(chosen, key=order.index)]


def card(member: dict, record: dict | None, slug_class: str, now: float, awards: list[str]) -> str:
    name = html.escape(member["name"])
    armory = html.escape(CHAR_URL.format(slug=slug(member["name"])))
    level = max(int(member["level"] or 0), int((record or {}).get("level") or 0))
    award = "".join(' <span class="new">%s</span>' % title for title in awards)
    head = '<p class="rv-name"><span class="cname %s">%s</span> &middot; lvl %d %s%s</p>' % (
        slug_class,
        name,
        level,
        '<span class="%s">%s</span>' % (slug_class, html.escape(member["klass"])),
        award,
    )

    if record is None:
        return (
            '        <div class="review pending">\n'
            "          %s\n"
            '          <p><b>Review pending.</b> HR cannot find ur file!!! '
            '<a href="%s">Look urself up on the armory</a> and the robot will review u tomorrow.</p>\n'
            "        </div>" % (head, armory)
        )

    stars, verdict = rating(record)
    items = record.get("items") or []
    worn = {item[0] for item in items}
    missing = sum(1 for slot, _ in UNIFORM[:ARMOUR] if slot not in worn)
    comment = (
        NAKED.format(n=missing)
        if missing >= 2
        else pick(COMMENTS[stars], member["name"] + str(record.get("fetchedAt")))
    )

    sheet = timesheet(record.get("stats") or {}, member["name"])
    if not sheet and levels_known(items):  # no statistics: fall back to gear numbers
        sheet = ["Item level: <b>%s</b>" % html.escape(str(record.get("ilvl") or 0))]
    lines = [
        "Spec: %s" % html.escape(spec_text(record.get("spec") or [])),
        'Rating: <span class="stars">%s</span> <b>%s</b>'
        % ("&#9733;" * stars + "&#9734;" * (5 - stars), verdict),
        *sheet,
        "Best work: %s" % best_work(items),
        "Dress code: %s" % dress_code(items),
        "&#127873; Santa's wishlist: %s" % wishlist(items, member["name"]),
        "Manager's comment: <i>&quot;%s&quot;</i>" % html.escape(comment),
    ]
    if record.get("ninja"):
        lines.append('<span class="neg">HR NOTE: flagged as a NINJA LOOTER.</span>')

    checked = record.get("fetchedAt") or 0
    age_days = (now * 1000 - checked) / 86_400_000 if checked else 999
    footer = "Checked %s at level %s." % (day(checked), html.escape(str(record.get("level"))))
    if age_days > STALE_DAYS:
        footer += ' Old review!!! <a href="%s">Look urself up on the armory</a> to get re-reviewed.' % armory
    else:
        footer += ' <a href="%s">Armory</a>' % armory

    body = "\n".join("            <li>%s</li>" % line for line in lines)
    return (
        '        <div class="review%s">\n'
        "          %s\n"
        "          <ul>\n%s\n          </ul>\n"
        '          <p class="hint">%s</p>\n'
        "        </div>" % (" star" if awards else "", head, body, footer)
    )


def render(members: list[dict], records: dict, class_slug: dict, now: float | None = None) -> str:
    now = time.time() if now is None else now
    scored = [m for m in members if m["name"] in records]
    winners: dict[str, list[str]] = {}
    for title, score in AWARDS:
        best = max(scored, key=lambda m: score(records[m["name"]]), default=None)
        if best is not None and score(records[best["name"]]):
            winners.setdefault(best["name"], []).append(title)
    cards = [
        card(
            member,
            records.get(member["name"]),
            class_slug.get(member["klass"].lower(), ""),
            now,
            winners.get(member["name"], []),
        )
        for member in members
    ]
    return "\n".join(cards)


def load(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8")).get("members", {})


def save(path: Path, records: dict) -> None:
    path.write_text(
        json.dumps({"members": records}, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
