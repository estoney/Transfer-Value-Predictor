"""
Transfer Value Dataset Builder
------------------------------
FBref        -> goals, assists, minutes, age, position
Transfermarkt -> market value (EUR)
Output       -> one merged CSV ready for regression

Install (in the terminal, not in this file):
    python3 -m pip install curl_cffi pandas beautifulsoup4 lxml rapidfuzz unidecode

Tip: run with ONE league first (edit LEAGUES_TO_RUN) to confirm everything
parses before scraping all five.
"""

import re
import time
import random
from io import StringIO

import os
from curl_cffi import requests as cffi_requests
import pandas as pd
from bs4 import BeautifulSoup, Comment
from rapidfuzz import process, fuzz
from unidecode import unidecode

# ----------------------------------------------------------------------------
# Config
# ----------------------------------------------------------------------------
HEADERS = {
    # Transfermarkt blocks the default python-requests user agent
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept-Language": "en-US,en;q=0.9",
}

FBREF_SEASON = "2025-2026"
TM_SEASON = 2025           # Transfermarkt uses the season's starting year

# name: (fbref_comp_id, fbref_slug, tm_slug, tm_code)
LEAGUES = {
    "Premier League": (9,  "Premier-League", "premier-league", "GB1"),
    "La Liga":        (12, "La-Liga",        "laliga",         "ES1"),
    "Serie A":        (11, "Serie-A",        "serie-a",        "IT1"),
    "Bundesliga":     (20, "Bundesliga",     "bundesliga",     "L1"),
    "Ligue 1":        (13, "Ligue-1",        "ligue-1",        "FR1"),
}
LEAGUES_TO_RUN = ["Premier League", "La Liga", "Serie A", "Bundesliga", "Ligue 1"]

# BACKUP OPTION: if FBref still blocks the script, open the FBref stats page in
# your browser, press Cmd + S, choose "Web Page, HTML Only" (or "Page Source"),
# save it into this project folder under the file name listed here. If the file
# isn't there, the script scrapes FBref normally.
LOCAL_HTML = {
    "Premier League": "fbref_premier_league.html",
    "La Liga": "fbref_la_liga.html",
    "Serie A": "fbref_serie_a.html",
    "Bundesliga": "fbref_bundesliga.html",
    "Ligue 1": "fbref_ligue_1.html",
}

MATCH_THRESHOLD = 85  # fuzzy name-match score (0-100) required to accept a match


def polite_get(url, delay=(6, 10)):
    """GET with a randomized pause. FBref temporarily bans IPs that go too fast.
    Uses curl_cffi to look like a real Chrome browser (plain requests gets 403)."""
    time.sleep(random.uniform(*delay))
    r = cffi_requests.get(url, impersonate="chrome", timeout=30)
    if r.status_code == 403:
        raise RuntimeError(
            f"403 Forbidden at {url}\n"
            "The site blocked the request. Use the backup option: save the page "
            "from your browser and set the matching LOCAL_HTML path in the config."
        )
    r.raise_for_status()
    return r.text


# ----------------------------------------------------------------------------
# FBref
# ----------------------------------------------------------------------------
def scrape_fbref(comp_id, slug, season=FBREF_SEASON, local_file=None):
    url = f"https://fbref.com/en/comps/{comp_id}/{season}/stats/{season}-{slug}-Stats"
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), local_file) if local_file else None
    if path and os.path.exists(path):
        print(f"[FBref] reading saved page {path}")
        with open(path, encoding="utf-8") as f:
            html = f.read()
    else:
        print(f"[FBref] {url}")
        html = polite_get(url)
    soup = BeautifulSoup(html, "lxml")

    # The player table is often hidden inside an HTML comment
    table = soup.find("table", id="stats_standard")
    if table is None:
        for c in soup.find_all(string=lambda t: isinstance(t, Comment)):
            if 'id="stats_standard"' in c:
                table = BeautifulSoup(c, "lxml").find("table", id="stats_standard")
                break
    if table is None:
        raise ValueError(f"stats_standard table not found at {url}")

    df = pd.read_html(StringIO(str(table)))[0]

    # Flatten the two-row header, e.g. ('Performance', 'Gls') -> 'Performance_Gls'
    df.columns = [b if a.startswith("Unnamed") else f"{a}_{b}" for a, b in df.columns]

    df = df[df["Player"] != "Player"]  # drop repeated header rows
    df = df.rename(columns={
        "Playing Time_Min": "minutes",
        "Performance_Gls": "goals",
        "Performance_Ast": "assists",
    })[["Player", "Pos", "Squad", "Age", "Born", "minutes", "goals", "assists"]]

    df["minutes"] = pd.to_numeric(df["minutes"].astype(str).str.replace(",", ""), errors="coerce")
    df["goals"] = pd.to_numeric(df["goals"], errors="coerce")
    df["assists"] = pd.to_numeric(df["assists"], errors="coerce")
    df["Age"] = pd.to_numeric(df["Age"].astype(str).str.split("-").str[0], errors="coerce")  # "24-123"
    df["Born"] = pd.to_numeric(df["Born"], errors="coerce")
    df["Pos"] = df["Pos"].astype(str).str.split(",").str[0]  # "MF,FW" -> "MF"

    # Players who moved mid-season appear once per club: combine them
    df = df.sort_values("minutes", ascending=False)
    df = df.groupby(["Player", "Born"], as_index=False).agg(
        Pos=("Pos", "first"), Squad=("Squad", "first"), Age=("Age", "max"),
        minutes=("minutes", "sum"), goals=("goals", "sum"), assists=("assists", "sum"),
    )
    return df


# ----------------------------------------------------------------------------
# Transfermarkt
# ----------------------------------------------------------------------------
def parse_value(text):
    """'€80.00m' -> 80000000.0, '€500k' -> 500000.0"""
    s = text.strip().replace("€", "").replace(",", "")
    if not s or s == "-":
        return None
    for suffix, mult in (("bn", 1e9), ("m", 1e6), ("k", 1e3), ("Th.", 1e3)):
        if s.endswith(suffix):
            return float(s[: -len(suffix)]) * mult
    try:
        return float(s)
    except ValueError:
        return None


def get_tm_clubs(tm_slug, tm_code, season=TM_SEASON):
    url = f"https://www.transfermarkt.us/{tm_slug}/startseite/wettbewerb/{tm_code}/saison_id/{season}"
    print(f"[TM] {url}")
    soup = BeautifulSoup(polite_get(url, delay=(3, 6)), "lxml")
    clubs = {}
    for a in soup.select("table.items td.hauptlink a[href*='/startseite/verein/']"):
        m = re.match(r"/([^/]+)/startseite/verein/(\d+)", a["href"])
        if m:
            clubs[m.group(2)] = m.group(1)  # id -> slug (dict removes duplicates)
    return clubs


def scrape_tm_squad(club_slug, club_id, season=TM_SEASON):
    url = f"https://www.transfermarkt.us/{club_slug}/kader/verein/{club_id}/saison_id/{season}/plus/1"
    print(f"[TM]   {club_slug}")
    soup = BeautifulSoup(polite_get(url, delay=(3, 6)), "lxml")
    rows = []
    for tr in soup.select("table.items > tbody > tr"):
        name_tag = tr.select_one("td.hauptlink a")
        value_tag = tr.select_one("td.rechts.hauptlink")
        if not name_tag:
            continue
        # Date of birth cell looks like "Jul 21, 2000 (24)"
        dob_text = next((td.get_text(" ", strip=True) for td in tr.find_all("td", class_="zentriert")
                         if re.search(r"\d{4}", td.get_text())), "")
        year = re.search(r"(\d{4})", dob_text)
        rows.append({
            "tm_name": name_tag.get_text(strip=True),
            "tm_club": club_slug,
            "birth_year": int(year.group(1)) if year else None,
            "market_value_eur": parse_value(value_tag.get_text()) if value_tag else None,
        })
    return pd.DataFrame(rows)


def scrape_transfermarkt(tm_slug, tm_code):
    clubs = get_tm_clubs(tm_slug, tm_code)
    frames = [scrape_tm_squad(slug, cid) for cid, slug in clubs.items()]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


# ----------------------------------------------------------------------------
# Merge
# ----------------------------------------------------------------------------
def norm(name):
    """'Martin Ødegaard' -> 'martin odegaard'"""
    return re.sub(r"[^a-z ]", "", unidecode(str(name)).lower()).strip()


def merge_sources(fb, tm, threshold=MATCH_THRESHOLD):
    fb = fb.copy()
    tm = tm.dropna(subset=["market_value_eur"]).copy()
    fb["key"] = fb["Player"].map(norm)
    tm["key"] = tm["tm_name"].map(norm)

    matched, unmatched = [], []
    for i, row in fb.iterrows():
        # Only compare against players born within a year: avoids namesake mix-ups
        cands = tm[(tm["birth_year"] - row["Born"]).abs() <= 1]
        best = process.extractOne(row["key"], cands["key"], scorer=fuzz.token_sort_ratio) \
            if not cands.empty else None
        if best and best[1] >= threshold:
            matched.append({**row.to_dict(), **tm.loc[best[2]].to_dict(), "match_score": best[1]})
        else:
            unmatched.append(row.to_dict())

    return pd.DataFrame(matched), pd.DataFrame(unmatched)


# ----------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------
def main():
    # Save all CSVs in the same folder as this script
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    all_matched, all_unmatched = [], []
    for league in LEAGUES_TO_RUN:
        comp_id, fb_slug, tm_slug, tm_code = LEAGUES[league]
        fb = scrape_fbref(comp_id, fb_slug, local_file=LOCAL_HTML.get(league))
        tm = scrape_transfermarkt(tm_slug, tm_code)

        # Raw backups so you never have to re-scrape just to fix the merge
        fb.to_csv(f"raw_fbref_{tm_code}.csv", index=False)
        tm.to_csv(f"raw_tm_{tm_code}.csv", index=False)

        matched, unmatched = merge_sources(fb, tm)
        matched["league"] = league
        unmatched["league"] = league
        all_matched.append(matched)
        all_unmatched.append(unmatched)
        print(f"{league}: {len(matched)} matched, {len(unmatched)} unmatched")

    df = pd.concat(all_matched, ignore_index=True)
    df = df[df["Pos"] != "GK"]  # model only has DF / MF / FW
    df["is_midfielder"] = (df["Pos"] == "MF").astype(int)
    df["is_forward"] = (df["Pos"] == "FW").astype(int)

    final = df[["Player", "Squad", "league", "Pos", "Age", "goals", "assists",
                "minutes", "is_midfielder", "is_forward", "market_value_eur", "match_score"]]
    final.to_csv("transfer_value_dataset.csv", index=False)
    pd.concat(all_unmatched, ignore_index=True).to_csv("unmatched_players.csv", index=False)
    print(f"\nSaved {len(final)} rows -> transfer_value_dataset.csv")


if __name__ == "__main__":
    main()
