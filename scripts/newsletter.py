"""The Company Newsletter sidebar box: recent guild achievements and boss kills
from Blizzard's guild activity feed, kept in guild-news.json between runs."""

from __future__ import annotations

import hashlib
import html
import json
from datetime import datetime, timezone
from pathlib import Path

SHOW = 6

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
    for event in (news.get("events") or [])[:SHOW]:
        what = html.escape(event["what"])
        seed = "%s%s%s" % (event.get("who"), event["what"], event.get("when"))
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
