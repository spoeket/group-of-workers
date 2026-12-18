# &lt;Group of workers&gt;

The guild homepage, as it would have looked in 2004.

Live at **https://spoeket.github.io/group-of-workers/**

## How the site keeps itself current

`.github/workflows/roster.yml` runs once a day, reads the guild from
Blizzard's Battle.net API (`scripts/blizzard.py`) and rewrites only the marked
regions of `index.html` (`<!--ROSTER_*-->`, `<!--AUTO_NEWS-->`, `<!--REVIEWS-->`,
`<!--REPORT-->`, `<!--GUILD_NEWS-->`, `<!--TICKER-->`). Everything else on the
page is left alone.

It needs a free API client from https://develop.battle.net, stored as the
repository secrets `BLIZZARD_CLIENT_ID` and `BLIZZARD_CLIENT_SECRET`. Blizzard
updates a character when they log out (from level 10).

**The roster** — table, member count, and the Paladins/Priests lines in the
sidebar — is rebuilt every run. A character's own level wins over a lagging
guild roster level.

**The news** — each run compares the roster against the last snapshot and, if
anything happened, adds one post in the Guild Master's voice covering dings,
new members, promotions and leavers. One post per run, so a busy week can't
flood the page. The last 10 posts are kept, in `news-auto.json`.

**The Christmas performance reviews** — one card per worker: spec, a star
rating, a timesheet of fun statistics, best item, shirt, Santa's wishlist and
a manager's comment, plus guild-wide awards. Kept in `reviews-data.json`;
wording lives in `scripts/reviews.py`. Item levels Blizzard leaves out are
looked up once and cached in `item-levels.json`.

**The Company Report, ticker and newsletter** — `scripts/report.py` and
`scripts/newsletter.py` build the trophy room, accident report, skills matrix,
perks, the marquee's company totals, and a daily diary of what changed in
everyone's statistics. `stats-seen.json` lists every statistic Blizzard offers.

It refuses to write anything if the secrets are missing, the roster can't be
fetched, or Blizzard's names stop matching the roster (rather than posting
that everyone quit and rejoined). A failed character keeps yesterday's card.

Run it by hand from the Actions tab ("Update site" -> "Run workflow"), or
locally:

```
python3 scripts/update_site.py
```

## Discord

`discord/` holds the server: the structure as data, a script that builds it, and
every post to paste in. Start at [discord/README.md](discord/README.md).

Once `DISCORD_WEBHOOK_URL` is set as a repository secret, the daily job also
posts each news item to Discord. Without the secret it skips that step silently.

## Editing

| What | Where |
| --- | --- |
| Everything hand-written on the page | `index.html` |
| The joke note after each member's name | `roster-notes.json` |
| Rank names (Middle Mgmt, Worker, Intern) | `roster-notes.json` |
| How dings, welcomes and goodbyes are phrased | the word pools in `scripts/update_site.py` |
| Levels, classes, who's in the guild | nothing — Blizzard decides |

New members get the `default_note` from `roster-notes.json` until you write
them one. The script prints the names it has no note for.

Each phrasing is picked by a hash of the member and level, not at random, so
re-running never reshuffles wording that has already been published.

`roster-data.json` is the last armory snapshot and `news-auto.json` the stored
posts. Both are written by the job — edit them only to undo something.
