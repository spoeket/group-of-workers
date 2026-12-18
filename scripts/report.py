"""The Company Report: trophy room, accident report, skills matrix, company
perks and the ticker totals, all from the raw Blizzard statistics that
reviews.py keeps per worker (record["raw"]: statistic name -> number)."""

from __future__ import annotations

import html
import re

BOSS = re.compile(r"^(.+?) [Kk]ills \((.+)\)$")

ACCIDENTS = [
    ("Deaths from falling", "Slipped on the stairs"),
    ("Deaths from drowning", "Drowned at the team-building swim"),
    ("Deaths from fatigue", "Worked until exhausted (fatigue)"),
    ("Total deaths from other players", "Workplace violence (other players)"),
    ("Total deaths from opposite faction", "Hostile takeover (Alliance)"),
    ("Total deaths in 5-player dungeons", "Died in a dungeon meeting"),
    ("Total deaths in 10-player raids", "Died at the all-hands (raids)"),
]

# (statistic, job title, unit) -- best value in the guild gets the title.
SKILLS = [
    ("Cooking skill", "Head Chef", "cooking"),
    ("Fishing skill", "Fishmonger", "fishing"),
    ("First Aid skill", "Certified First Aider", "first aid"),
    ("Highest Alchemy skill", "Lab Technician", "alchemy"),
    ("Highest Blacksmithing skill", "Facilities (Blacksmith)", "blacksmithing"),
    ("Highest Engineering skill", "IT Department", "engineering"),
    ("Highest Enchanting skill", "Marketing (Enchanting)", "enchanting"),
    ("Highest Leatherworking skill", "Upholstery", "leatherworking"),
    ("Highest Tailoring skill", "Dress Code Officer", "tailoring"),
    ("Highest Herbalism skill", "Office Plants", "herbalism"),
    ("Highest Mining skill", "Mining (actual mining)", "mining"),
    ("Highest Skinning skill", "Leather Procurement", "skinning"),
]

PERKS = [
    ("Mounts owned", "Biggest company car fleet", "mounts"),
    ("Vanity pets owned", "Most office pets", "pets"),
    ("Most factions at Exalted", "Best client relationships", "factions at Exalted"),
    ("Most Horde factions at Exalted", "Best client relationships", "Horde factions at Exalted"),
    ("Total Honorable Kills", "Top of the sales board", "honorable kills"),
    ("Duels won", "Wins the most arguments", "duels won"),
    ("Duels lost", "Loses the most arguments", "duels lost"),
    ("Battlegrounds won", "Most away-days won", "battlegrounds won"),
    ("Epic items looted", "Best expense account", "epics looted"),
    ("Summons accepted", "Most often summoned to the office", "summons"),
    ("Times camped", "Most remote work", "times camped"),
    ("Total times LOL'd", "Office comedian", "LOLs"),
    ("Number of hugs", "Most HR complaints", "hugs"),
]

TICKER = [
    ("Creatures killed", "{n} customers handled"),
    ("Quests completed", "{n} tickets closed"),
    ("Total deaths", "{n} workplace incidents"),
    ("Beverages consumed", "{n} coffees"),
    ("Food eaten", "{n} lunches"),
    ("Fish caught", "{n} fish"),
    ("Flight paths taken", "{n} business trips"),
    ("Number of hugs", "{n} hugs (HR is aware)"),
]


def fmt(n: int) -> str:
    return "{:,}".format(int(n))


def _raws(records: dict) -> dict:
    return {name: r["raw"] for name, r in records.items() if r.get("raw")}


def _who(name: str, classes: dict) -> str:
    return '<span class="%s">%s</span>' % (classes.get(name, ""), html.escape(name))


def _top(raws: dict, stat: str):
    """(name, value) of the best worker for a statistic, or None."""
    best = max(raws.items(), key=lambda kv: kv[1].get(stat, 0), default=None)
    if best is None or not best[1].get(stat):
        return None
    return best[0], best[1][stat]


def _table(head: list[str], rows: list[list[str]]) -> str:
    out = ['          <div class="scroll"><table class="wow">',
           "            <thead><tr>%s</tr></thead>" % "".join("<th>%s</th>" % h for h in head),
           "            <tbody>"]
    for row in rows:
        out.append("              <tr>%s</tr>" % "".join(
            '<td class="num">%s</td>' % c if i == len(row) - 1 and c[:1].isdigit() else "<td>%s</td>" % c
            for i, c in enumerate(row)))
    out += ["            </tbody>", "          </table></div>"]
    return "\n".join(out)


def trophy_room(raws: dict, classes: dict) -> str:
    bosses = {}
    for name, raw in raws.items():
        for stat, count in raw.items():
            match = BOSS.match(stat)
            if match and count:
                entry = bosses.setdefault(stat, {"boss": match.group(1), "where": match.group(2),
                                                 "total": 0, "top": ("", 0)})
                entry["total"] += count
                if count > entry["top"][1]:
                    entry["top"] = (name, count)
    if not bosses:
        return "          <p>No bosses killed yet. Projects are behind schedule.</p>"
    rows = [
        ["<b>%s</b>" % html.escape(b["boss"]), html.escape(b["where"]),
         "%s (%s)" % (_who(b["top"][0], classes), fmt(b["top"][1])), fmt(b["total"])]
        for b in sorted(bosses.values(), key=lambda b: (-b["total"], b["boss"]))
    ]
    return _table(["Project", "Site", "Lead", "Delivered"], rows)


def accident_report(raws: dict, classes: dict) -> str:
    rows = []
    for stat, label in ACCIDENTS:
        total = sum(raw.get(stat, 0) for raw in raws.values())
        top = _top(raws, stat)
        if total and top:
            rows.append([label, "%s (%s)" % (_who(top[0], classes), fmt(top[1])), fmt(total)])
    if not rows:
        return "          <p>No accidents reported. Suspicious.</p>"
    return _table(["Incident", "Repeat offender", "Total"], rows)


def _titles(raws: dict, classes: dict, table: list) -> str:
    seen, lines = set(), []
    for stat, title, unit in table:
        top = _top(raws, stat)
        if top is None or title in seen:
            continue
        seen.add(title)
        lines.append("            <li><b>%s:</b> %s (%s %s)</li>" % (
            html.escape(title), _who(top[0], classes), fmt(top[1]), html.escape(unit)))
    if not lines:
        return "          <p>Nobody has any skills. HR is shocked.</p>"
    return '          <ul class="rules">\n%s\n          </ul>' % "\n".join(lines)


def render(members: list[dict], records: dict, class_slug: dict) -> str:
    classes = {m["name"]: class_slug.get(m["klass"].lower(), "") for m in members}
    raws = _raws(records)
    if not raws:
        return "        <p>The report is being written. Check back after the next update.</p>"
    return "\n".join([
        '        <h3 class="sub">&#127942; Trophy Room (projects delivered)</h3>',
        trophy_room(raws, classes),
        '        <h3 class="sub">&#128657; Accident Report</h3>',
        accident_report(raws, classes),
        '        <h3 class="sub">&#128188; Skills Matrix</h3>',
        _titles(raws, classes, SKILLS),
        '        <h3 class="sub">&#128663; Company Perks</h3>',
        _titles(raws, classes, PERKS),
    ])


def ticker(records: dict) -> str:
    raws = _raws(records)
    parts = []
    for stat, text in TICKER:
        total = sum(raw.get(stat, 0) for raw in raws.values())
        if total:
            parts.append(text.format(n=fmt(total)))
    if not parts:
        return ""
    return " *** COMPANY TOTALS: %s" % html.escape(", ".join(parts)) + " "
