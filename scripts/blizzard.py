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

    def get(self, path: str) -> dict:
        query = urllib.parse.urlencode({"namespace": NAMESPACE, "locale": "en_US"})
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
        items.append([
            slot,
            item.get("name") or (item.get("item") or {}).get("name") or "?",
            (item.get("quality") or {}).get("type", "COMMON"),
            (item.get("level") or {}).get("value", 0),
        ])

    try:
        spec = _spec(client.get(base + "/specializations"))
    except Exception:
        spec = []

    worn = [i[3] for i in items if i[0] not in ("Shirt", "Tabard", "Ammo")]
    ilvl = profile.get("equipped_item_level") or profile.get("average_item_level")
    if not ilvl:
        ilvl = round(sum(worn) / GEAR_SLOTS) if worn else 0

    return {
        "level": profile.get("level"),
        "fetchedAt": now_ms,
        "lastLogin": profile.get("last_login_timestamp"),
        "gearscore": None,
        "ilvl": ilvl,
        "ninja": False,
        "spec": spec,
        "items": items,
        "source": "blizzard",
    }
