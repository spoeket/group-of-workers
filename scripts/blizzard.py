"""Live WoW Forever data from Blizzard's Battle.net API.

Fresher than the armory site, which only refreshes a character when a person
looks them up. Needs a free API client from https://develop.battle.net, stored
as the repository secrets BLIZZARD_CLIENT_ID and BLIZZARD_CLIENT_SECRET.

The Forever API is not officially documented yet. Characters have a surname
instead of a realm, their slug is "first-last" in lowercase, and everything
lives in the profile-forever-{region} namespace. Every reader here is defensive
and returns None when a shape is not what we expect, so callers can fall back
to the armory.
"""

from __future__ import annotations

import base64
import json
import os
import ssl
import urllib.parse
import urllib.request
from pathlib import Path

REGION = os.environ.get("BLIZZARD_REGION", "eu")
GUILD_SLUG = os.environ.get("BLIZZARD_GUILD_SLUG", "group-of-workers")
API = "https://%s.api.blizzard.com" % REGION
NAMESPACE = "profile-forever-%s" % REGION
TOKEN_URL = "https://oauth.battle.net/token"
USER_AGENT = "group-of-workers-roster/1.0 (static site roster sync)"

CLASSES = {1: "Warrior", 2: "Paladin", 3: "Hunter", 4: "Rogue", 5: "Priest",
           7: "Shaman", 8: "Mage", 9: "Warlock", 11: "Druid"}
RACES = {1: "Human", 2: "Orc", 3: "Dwarf", 4: "Night Elf", 5: "Undead",
         6: "Tauren", 7: "Gnome", 8: "Troll"}

# Blizzard slot types -> the slot names the armory (and our cards) use.
SLOTS = {
    "HEAD": "Head", "NECK": "Neck", "SHOULDER": "Shoulders", "SHIRT": "Shirt",
    "CHEST": "Chest", "WAIST": "Waist", "LEGS": "Legs", "FEET": "Feet",
    "WRIST": "Wrist", "HANDS": "Hands", "FINGER_1": "Ring 1", "FINGER_2": "Ring 2",
    "TRINKET_1": "Trinket 1", "TRINKET_2": "Trinket 2", "BACK": "Back",
    "MAIN_HAND": "Main Hand", "OFF_HAND": "Off Hand", "RANGED": "Ranged",
    "TABARD": "Tabard", "AMMO": "Ammo",
}
# The slots that count towards average item level, empty ones as 0.
GEAR_SLOTS = 17


def ssl_context() -> ssl.SSLContext:
    try:
        import certifi
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


class Client:
    def __init__(self, client_id: str, secret: str):
        self.client_id = client_id
        self.secret = secret
        self.token = None
        self.items = ItemLevels()
        self.stat_names: set = set()  # every statistic name seen, for STATS_SEEN

    @classmethod
    def from_env(cls) -> "Client | None":
        client_id = os.environ.get("BLIZZARD_CLIENT_ID", "").strip()
        secret = os.environ.get("BLIZZARD_CLIENT_SECRET", "").strip()
        if not client_id or not secret:
            return None
        return cls(client_id, secret)

    def _token(self) -> str:
        if self.token:
            return self.token
        auth = base64.b64encode(("%s:%s" % (self.client_id, self.secret)).encode()).decode()
        request = urllib.request.Request(
            TOKEN_URL,
            data=b"grant_type=client_credentials",
            headers={"Authorization": "Basic " + auth, "User-Agent": USER_AGENT,
                     "Content-Type": "application/x-www-form-urlencoded"},
        )
        with urllib.request.urlopen(request, timeout=30, context=ssl_context()) as response:
            self.token = json.loads(response.read())["access_token"]
        return self.token

    def get(self, path: str, namespace: str = NAMESPACE) -> dict:
        query = urllib.parse.urlencode({"namespace": namespace, "locale": "en_US"})
        request = urllib.request.Request(
            "%s%s?%s" % (API, path, query),
            headers={"Authorization": "Bearer " + self._token(), "User-Agent": USER_AGENT},
        )
        with urllib.request.urlopen(request, timeout=30, context=ssl_context()) as response:
            return json.loads(response.read())


def display_name(character: dict) -> str:
    """'Mador Din', like the armory shows it."""
    name = (character.get("name") or "").strip()
    surname = (character.get("surname") or "").strip()
    return ("%s %s" % (name, surname)).strip()


def slug(display: str) -> str:
    return urllib.parse.quote(display.strip().lower().replace(" ", "-"))


def _id(value) -> int | None:
    if isinstance(value, dict):
        return value.get("id")
    return value


# ------------------------------------------------------------- item levels

# The Forever equipment endpoint often leaves out item levels, so we ask the
# item endpoint and remember the answer: an item's level never changes.
STATIC_NAMESPACES = ["static-forever-%s" % REGION, "static-classic1x-%s" % REGION,
                     "static-classic-%s" % REGION]


class ItemLevels:
    def __init__(self):
        self.levels: dict[str, int] = {}
        self.namespace: str | None = None
        self.errors: list[str] = []
        self.by_name: dict[str, int] = {}
        self.missing: set[str] = set()

    def load(self, path: Path, known: dict) -> None:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            self.levels = {str(k): v for k, v in data.get("levels", {}).items()}
            self.namespace = data.get("namespace")
            self.missing = set(data.get("missing", []))
        # Last resort: levels we already saw for the same item name.
        for record in known.values():
            for item in record.get("items", []):
                if len(item) > 3 and item[3]:
                    self.by_name.setdefault(item[1], item[3])

    def save(self, path: Path) -> None:
        path.write_text(json.dumps({
            "_comment": "Item id -> item level, cached from Blizzard's item endpoint. Safe to delete.",
            "namespace": self.namespace,
            "errors": self.errors[-5:],
            "missing": sorted(self.missing, key=int),
            "levels": dict(sorted(self.levels.items(), key=lambda kv: int(kv[0]))),
        }, indent=1) + "\n", encoding="utf-8")

    def lookup(self, client: "Client", item_id, name: str) -> int:
        if item_id is None:
            return self.by_name.get(name, 0)
        key = str(item_id)
        if key in self.levels:
            return self.levels[key]
        if key in self.missing or (len(self.errors) >= 30 and not self.namespace):
            return self.by_name.get(name, 0)  # known miss, or the endpoint isn't working
        # The namespace that worked last time first, then the others: newer
        # Forever-only items are not in the classic namespace.
        spaces = ([self.namespace] if self.namespace else []) + [
            n for n in STATIC_NAMESPACES if n != self.namespace]
        for namespace in spaces:
            try:
                data = client.get("/data/wow/item/%s" % key, namespace)
            except Exception as error:
                self.errors.append("%s %s: %s" % (namespace, key, error))
                continue
            level = data.get("level") or 0
            if level:
                self.namespace = self.namespace or namespace
                self.levels[key] = level
                return level
        self.missing.add(key)
        return self.by_name.get(name, 0)


# ------------------------------------------------------------------ roster

def roster(client: Client) -> list[dict] | None:
    """Members in the same shape as the armory parser gives, or None."""
    data = client.get("/data/wow/guild/%s/roster" % GUILD_SLUG)
    members = []
    for entry in data.get("members", []):
        character = entry.get("character", {})
        name = display_name(character)
        klass = CLASSES.get(_id(character.get("playable_class")), "")
        if not name or not klass:
            continue
        rank = entry.get("rank")
        members.append({
            "name": name,
            "level": str(character.get("level", "")),
            "race": RACES.get(_id(character.get("playable_race")), ""),
            "klass": klass,
            "rank": "Guild Master" if rank == 0 else "Rank %s" % rank,
        })
    members.sort(key=lambda m: (0 if m["rank"] == "Guild Master" else int(m["rank"].split()[-1]), -int(m["level"] or 0)))
    return members or None


# ------------------------------------------------------------- fun stats

# Our key -> words that must all appear in the Blizzard statistic's name
# (lowercase). First match wins, so the most specific pattern goes first.
STAT_PATTERNS = [
    ("falls", ["deaths from falling"]),
    ("deaths", ["total deaths"]),
    ("quests", ["quests completed"]),
    ("gold", ["gold looted"]),
    ("gold", ["total gold acquired"]),
    ("kills", ["creatures killed"]),
    ("kills", ["total kills"]),
    ("hearth", ["times hearthed"]),
    ("hearth", ["hearthstone"]),
    ("flights", ["flight paths taken"]),
    ("drinks", ["beverages consumed"]),
    ("drinks", ["drinks consumed"]),
    ("food", ["food eaten"]),
    ("fish", ["fish caught"]),
    ("hugs", ["hugged"]),
    ("hugs", ["hugs"]),
    ("dungeons", ["dungeons entered"]),
    ("bandages", ["bandages used"]),
    ("potions", ["health potions consumed"]),
    ("rezzed", ["resurrected by priests"]),
    ("lols", ["times lol'd"]),
    ("waves", ["total waves"]),
    ("cheers", ["total cheers"]),
    ("summons", ["summons accepted"]),
    ("drowned", ["deaths from drowning"]),
    ("duels_lost", ["duels lost"]),
    ("duels_won", ["duels won"]),
    ("abandoned", ["quests abandoned"]),
    ("camped", ["times camped"]),
    ("critters", ["critters killed"]),
    ("pets", ["vanity pets owned"]),
    ("mounts", ["mounts owned"]),
]


def _walk_statistics(node, out: dict) -> None:
    for stat in node.get("statistics", []) or []:
        name = (stat.get("name") or "").strip()
        if name and isinstance(stat.get("quantity"), (int, float)):
            out[name] = stat["quantity"]
    for key in ("categories", "sub_categories"):
        for child in node.get(key, []) or []:
            _walk_statistics(child, out)


def fun_stats(client: "Client", base: str, seen: set, raw_out: dict | None = None) -> dict:
    """A few workplace-friendly numbers, from whatever Blizzard has."""
    stats = {}
    try:
        summary = client.get(base + "/achievements")
        if summary.get("total_points") is not None:
            stats["points"] = summary["total_points"]
    except Exception as error:
        print("no achievements for %s: %s" % (base, error))
    raw = {}
    try:
        _walk_statistics(client.get(base + "/achievements/statistics"), raw)
    except Exception as error:
        print("no statistics for %s: %s" % (base, error))
    seen.update(raw)
    if raw_out is not None:
        raw_out.update({name: int(q) for name, q in raw.items() if q})
    for name, quantity in raw.items():
        lower = name.lower()
        for key, words in STAT_PATTERNS:
            if key not in stats and all(word in lower for word in words):
                stats[key] = int(quantity)
                break
    return stats


# ------------------------------------------------------------------ review

def _spec(data: dict) -> list:
    groups = data.get("specialization_groups") or []
    group = next((g for g in groups if g.get("is_active")), groups[0] if groups else None)
    if not group:
        return []
    trees = []
    for spec in group.get("specializations", []):
        name = spec.get("specialization_name") or (spec.get("specialization") or {}).get("name") or ""
        trees.append([name, spec.get("spent_points", 0)])
    return trees


def character(client: Client, display: str, now_ms: int) -> dict | None:
    """The compact record reviews.py keeps, or None when Blizzard has nothing."""
    base = "/profile/wow/character/%s" % slug(display)
    profile = client.get(base)
    equipment = client.get(base + "/equipment")

    items = []
    for item in equipment.get("equipped_items", []):
        slot = SLOTS.get((item.get("slot") or {}).get("type", ""))
        if not slot:
            continue
        name = item.get("name") or (item.get("item") or {}).get("name") or "?"
        level = (item.get("level") or {}).get("value", 0)
        if not level and slot not in ("Shirt", "Tabard"):
            level = client.items.lookup(client, (item.get("item") or {}).get("id"), name)
        items.append([
            slot,
            name,
            (item.get("quality") or {}).get("type", "COMMON"),
            level,
        ])

    try:
        spec = _spec(client.get(base + "/specializations"))
    except Exception:
        spec = []

    # Average over the gear slots, empty ones as 0. Items whose level we
    # couldn't find are left out rather than counted as 0.
    worn = [i[3] for i in items if i[0] not in ("Shirt", "Tabard", "Ammo")]
    unknown = sum(1 for level in worn if not level)
    ilvl = profile.get("equipped_item_level") or profile.get("average_item_level")
    if not ilvl:
        ilvl = round(sum(worn) / max(1, GEAR_SLOTS - unknown)) if worn else 0

    raw: dict = {}  # every non-zero statistic, by Blizzard's name, for report.py
    return {
        "level": profile.get("level"),
        "fetchedAt": now_ms,
        "lastLogin": profile.get("last_login_timestamp"),
        "gearscore": None,
        "ilvl": ilvl,
        "ninja": False,
        "spec": spec,
        "items": items,
        "stats": fun_stats(client, base, client.stat_names, raw),
        "raw": raw,
        "source": "blizzard",
    }


# ------------------------------------------------------------------- guild

def guild_news(client: Client) -> dict:
    """Guild summary and the recent activity feed, flattened for the page."""
    base = "/data/wow/guild/%s" % GUILD_SLUG
    summary = {}
    try:
        data = client.get(base)
        summary = {
            "points": data.get("achievement_points"),
            "members": data.get("member_count"),
            "founded": data.get("created_timestamp"),
        }
    except Exception as error:
        print("no guild summary: %s" % error)

    events = []
    data = client.get(base + "/activity")
    for entry in data.get("activities", []) or []:
        when = entry.get("timestamp")
        if "character_achievement" in entry:
            body = entry["character_achievement"] or {}
            events.append({
                "kind": "achievement",
                "who": display_name(body.get("character") or {}),
                "what": (body.get("achievement") or {}).get("name", ""),
                "when": when,
            })
        elif "encounter_completed" in entry:
            body = entry["encounter_completed"] or {}
            events.append({
                "kind": "boss",
                "who": "",
                "what": (body.get("encounter") or {}).get("name", ""),
                "mode": (body.get("mode") or {}).get("name", ""),
                "when": when,
            })
    return {"summary": summary, "events": [e for e in events if e["what"]]}
