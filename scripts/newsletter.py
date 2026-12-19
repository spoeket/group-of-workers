"""The Company Newsletter sidebar box: recent guild achievements and boss kills
from Blizzard's guild activity feed, kept in guild-news.json between runs."""

from __future__ import annotations

import hashlib
import html
import json
from datetime import datetime, timezone
from pathlib import Path

SHOW = 6
KEEP_DIARY = 12

# What changed in a worker's stats since the last run, most newsworthy first:
# (stat key, smallest change worth a line, line)
DIARY = [
    ("hugs", 1, "{who} hugged a coworker. HR has been notified."),
    ("lols", 3, "{who} LOL'd {n} times in a meeting. Please be professional."),
    ("falls", 1, "{who} fell to their death {n}x. The stairs have been removed."),
    ("drowned", 1, "{who} drowned {n}x. Swimming is not in ur job description."),
    ("deaths", 3, "{who} died {n} times. Workplace safety has been informed."),
    ("summons", 1, "{who} accepted {n} summons. Thank ur warlocks."),
    ("fish", 10, "{who} caught {n} fish. Friday is fish day."),
    ("dungeons", 2, "{who} went to {n} dungeon meetings. Could have been an email."),
    ("quests", 10, "{who} closed {n} tickets (quests). Productivity is UP."),
    ("drinks", 30, "{who} had {n} drinks. The coffee machine is empty."),
    ("kills", 500, "{who} handled {n} customers. Permanently."),
    ("flights", 5, "{who} took {n} business trips. Expense report pending."),
]


def diary(before: dict, after: dict, when_ms: int) -> list[dict]:
    """One line per worker for the most newsworthy stat that moved."""
    found = []
    for name, record in after.items():
        old = (before.get(name) or {}).get("stats") or {}
        new = record.get("stats") or {}
        if not old:  # first time we see their stats: nothing to compare
            continue
        for rank, (key, least, line) in enumerate(DIARY):
            if key not in old:  # newly tracked stat: no "before" to compare
                continue
            change = int(new.get(key) or 0) - int(old.get(key) or 0)
            if change >= least:
                found.append((rank, -change, {"kind": "diary", "who": name, "key": key,
                                              "n": change, "when": when_ms}))
                break
    found.sort(key=lambda entry: entry[:2])
    return [entry[2] for entry in found]

ACHIEVED = [
    "{who} earned <b>{what}</b>. A certificate has been printed.",
    "{who} got <b>{what}</b>!!! Mention it in ur next 1-2-1.",
    "Congratulations {who} on <b>{what}</b>. Cake in the break room.",
    "{who}: <b>{what}</b>. HR has added it to ur file.",
]
BOSS = [
    "The team took down <b>{what}</b>{mode}. Retro on Monday.",
    "<b>{what}</b>{mode} is DOWN. Overtime approved.",
]


def pick(options: list[str], seed: str) -> str:
    digest = hashlib.md5(seed.encode("utf-8")).hexdigest()
    return options[int(digest, 16) % len(options)]


def day(millis) -> str:
    if not millis:
        return ""
    return datetime.fromtimestamp(millis / 1000, timezone.utc).strftime("%m/%d")


def render(news: dict, members: list[dict], class_slug: dict) -> str:
    classes = {m["name"]: class_slug.get(m["klass"].lower(), "") for m in members}
    lines = []
    events = (news.get("events") or []) + (news.get("diary") or [])
    events.sort(key=lambda event: event.get("when") or 0, reverse=True)
    for event in events[:SHOW]:
        what = html.escape(event.get("what", ""))
        seed = "%s%s%s" % (event.get("who"), event.get("what"), event.get("when"))
        if event["kind"] == "diary":
            line = next((l for k, _, l in DIARY if k == event.get("key")), None)
            if not line:
                continue
            who = '<span class="%s">%s</span>' % (classes.get(event["who"], ""), html.escape(event["who"]))
            lines.append('          <li><span class="small">%s</span> %s</li>' % (
                day(event.get("when")), line.format(who=who, n="{:,}".format(event["n"]))))
            continue
        if event["kind"] == "achievement":
            who = '<span class="%s">%s</span>' % (
                classes.get(event["who"], ""), html.escape(event["who"] or "Someone"))
            text = pick(ACHIEVED, seed).format(who=who, what=what)
        else:
            mode = " (%s)" % html.escape(event["mode"]) if event.get("mode") else ""
            text = pick(BOSS, seed).format(what=what, mode=mode)
        lines.append('          <li><span class="small">%s</span> %s</li>' % (day(event.get("when")), text))
    if not lines:
        lines.append("          <li>Nothing to report. Everyone is in a meeting.</li>")

    summary = news.get("summary") or {}
    extra = []
    if summary.get("founded"):
        extra.append("Company founded: <b>%s</b>" % datetime.fromtimestamp(
            summary["founded"] / 1000, timezone.utc).strftime("%m/%d/%Y"))
    if summary.get("points"):
        extra.append("Company achievement points: <b>%s</b>" % "{:,}".format(summary["points"]))
    foot = "".join('\n          <p class="small">%s</p>' % line for line in extra)
    return "        <ul class=\"feed\">\n%s\n        </ul>%s" % ("\n".join(lines), foot)


def load(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def save(path: Path, news: dict) -> None:
    path.write_text(json.dumps(news, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
