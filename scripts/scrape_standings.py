#!/usr/bin/env python3
"""Scrape the Big East men's basketball standings into standings.json.

Run by the GitHub Action in .github/workflows/standings.yml. If anything about the
page looks wrong, the script exits with an error and leaves standings.json alone, so
the site keeps showing the last good standings.
"""
import datetime
import json
import os
import re
import sys
import time

import requests
from bs4 import BeautifulSoup

URL = "https://www.bigeast.com/standings.aspx?path=mbball"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "standings.json")
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-US,en;q=0.9",
}

TEAM_KEYS = [
    ("uconn", "UConn"), ("connecticut", "UConn"), ("st. john", "St. John's"), ("st john", "St. John's"),
    ("creighton", "Creighton"), ("villanova", "Villanova"), ("seton hall", "Seton Hall"),
    ("xavier", "Xavier"), ("marquette", "Marquette"), ("providence", "Providence"),
    ("depaul", "DePaul"), ("georgetown", "Georgetown"), ("butler", "Butler"),
]
WL = re.compile(r"^\d+-\d+$")
PCT = re.compile(r"^(1\.000|\.\d{3})$")
STREAK = re.compile(r"^[WL]\d+$")
# Column layout of the page as of 2026-27, used only if the header row can't be read.
FIXED = dict(conf=2, cpct=4, chome=6, caway=8, overall=10, opct=11, home=12, away=13, neutral=14, streak=15)


def canon(text):
    if len(text) > 40:
        return None
    s = re.sub(r"[\u2018\u2019`]", "'", text).lower().strip()
    for key, name in TEAM_KEYS:
        if key in s:
            return name
    return None


def header_map(header):
    def first(name, start=0):
        for i in range(start, len(header)):
            if header[i] == name:
                return i
        return None
    ov = first("OVERALL")
    if ov is None:
        return None
    m = dict(conf=first("CONF"), cpct=first("CPCT."), chome=first("CONF HOME"), caway=first("CONF AWAY"),
             overall=ov, opct=first("PCT.", ov + 1), home=first("HOME"), away=first("AWAY"),
             neutral=first("NEUTRAL"), streak=first("STREAK"))
    return m if all(v is not None for v in m.values()) else None


def wl(s):
    w, l = s.split("-")
    return int(w), int(l)


def validate(row):
    team, conf, cpct, chome, caway, overall, opct, home, away, neutral, streak = row
    for x in (conf, chome, caway, overall, home, away, neutral):
        if not WL.match(x):
            raise ValueError(f"{team}: bad record {x!r}")
    for x in (cpct, opct):
        if not PCT.match(x):
            raise ValueError(f"{team}: bad pct {x!r}")
    if not STREAK.match(streak):
        raise ValueError(f"{team}: bad streak {streak!r}")
    cw, cl = wl(conf)
    if (wl(chome)[0] + wl(caway)[0], wl(chome)[1] + wl(caway)[1]) != (cw, cl):
        raise ValueError(f"{team}: conf home + away != conf")
    for rec, pct, label in ((conf, cpct, "conf"), (overall, opct, "overall")):
        w, l = wl(rec)
        expect = w / (w + l) if w + l else 0.0
        if abs(expect - float(pct)) > 0.0011:
            raise ValueError(f"{team}: {label} pct {pct} does not match {rec}")
    ow, ol = wl(overall)
    if (wl(home)[0] + wl(away)[0] + wl(neutral)[0], wl(home)[1] + wl(away)[1] + wl(neutral)[1]) != (ow, ol):
        print(f"warning: {team}: home+away+neutral != overall", file=sys.stderr)


def parse(html):
    soup = BeautifulSoup(html, "html.parser")
    for table in soup.find_all("table"):
        header, cols, rows, seen = None, None, [], set()
        for tr in table.find_all("tr"):
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
            if not cells:
                continue
            if header is None and "STREAK" in [c.upper() for c in cells]:
                header = [c.upper() for c in cells]
                cols = header_map(header)
                continue
            team = canon(cells[0])
            if not team or team in seen:
                continue
            m = cols or FIXED
            if len(cells) <= max(m.values()):
                continue
            seen.add(team)
            row = [team] + [cells[m[k]] for k in
                            ("conf", "cpct", "chome", "caway", "overall", "opct", "home", "away", "neutral", "streak")]
            validate(row)
            rows.append(row)
        if len(rows) == 11:
            return rows
    raise ValueError("Could not find a standings table with all 11 teams")


def fetch():
    last = None
    for attempt in range(3):
        try:
            r = requests.get(URL, headers=HEADERS, timeout=30)
            r.raise_for_status()
            return r.text
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(5 * (attempt + 1))
    raise last


def main():
    rows = parse(fetch())
    old = None
    if os.path.exists(OUT):
        with open(OUT, encoding="utf-8") as f:
            old = json.load(f)
    if old and old.get("rows") == rows:
        print("Standings unchanged.")
        return
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    body = ",\n".join("  " + json.dumps(r, ensure_ascii=False) for r in rows)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write('{\n "updated": "%s",\n "source": "%s",\n "rows": [\n%s\n ]\n}\n' % (now, URL, body))
    print("Standings updated.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        print(f"Scrape failed, keeping the old standings: {e}", file=sys.stderr)
        sys.exit(1)
