#!/usr/bin/env python3
"""Records the ROB RUN player count and Kefir's Steam posts about bans into data.json."""
import json
import os
import re
import time
import urllib.request
from datetime import datetime, timezone

APP_ID = 4262460
KEEP_DAYS = 180
DATA_FILE = "data.json"
COUNT_URL = f"https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayers/v1/?appid={APP_ID}"
NEWS_URL = f"https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/?appid={APP_ID}&count=30"

# ---------------------------------------------------------------------------
# ANNOUNCEMENTS ADDED BY HAND
# Kefir often posts ban news only on Discord or X, which this script cannot read.
# When you see one, copy a line below and change it. Time is UTC.
# total = the number of accounts Kefir quoted, or None if they gave no number.
# wave  = True if the post reports bans, False for other anti-cheat news.
# ---------------------------------------------------------------------------
MANUAL = [
    ("2026-11-11 11:59", "Over 4,000 cheat bans since launch", 4000, True,
     "https://robrun.fyi/anti-cheat"),
    ("2026-11-13 14:46", "Over 20,000 accounts banned", 20000, True,
     "https://robrunstatus.com/news/rob-run-20000-cheaters-banned"),
    ("2026-11-23 11:57", "Anti-Cheat Measures and Servers: new ban wave", 200000, True,
     "https://store.steampowered.com/news/app/4262460/view/712292668328117294"),
    ("2026-11-25 17:17", "Detection now reviews past activity", None, False,
     "https://robrun.fyi/patch-notes"),
    ("2026-11-27 12:46", "Hardware bans being tested on repeat offenders", None, False,
     "https://robrun.fyi/patch-notes"),
]

NUMBER = r"(\d{1,3}(?:[,.  ]\d{3})+|\d+(?:\.\d+)?\s?[kK]\b|\d+)"
QUALIFIER = r"(?:(?:more than|over|about|around|nearly|almost|another|an additional)\s+)?"
COUNT_PATTERNS = [
    re.compile(rf"\b(?:banned|blocked)\s+{QUALIFIER}{NUMBER}\+?\s+(?:\w+\s+)?(?:accounts|players|cheaters|users)", re.I),
    re.compile(rf"{NUMBER}\+?\s+(?:\w+\s+)?(?:accounts|players|cheaters|users)\s+(?:(?:have|has|were|was)\s+)?(?:been\s+)?(?:banned|blocked)", re.I),
]
WAVE = re.compile(r"\bban[\s-]?waves?\b|\bwaves? of bans\b", re.I)
RELATED = re.compile(r"anti[\s-]?cheat|\bcheat(?:s|er|ers|ing)?\b|\bbans?\b|\bbanned\b", re.I)


def get_json(url):
    request = urllib.request.Request(url, headers={"User-Agent": "robrun-tracker"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except Exception:
            if attempt == 2:
                raise
            time.sleep(5)


def to_number(text):
    text = text.strip()
    if text[-1] in "kK":
        return int(float(text[:-1]) * 1000)
    return int(re.sub(r"\D", "", text))


def read_post(title, body):
    """Returns None for unrelated posts, otherwise (total or None, reports_bans)."""
    text = re.sub(r"\[/?[^\]]*\]|<[^>]+>", " ", f"{title}. {body}")
    text = re.sub(r"\s+", " ", text)
    counts = [to_number(m.group(1)) for p in COUNT_PATTERNS for m in p.finditer(text)]
    counts = [c for c in counts if c >= 100]
    wave = bool(WAVE.search(text))
    # Patch notes that only mention cheating in passing are kept as "not a ban report".
    if not counts and not wave and not RELATED.search(text):
        return None
    return (max(counts) if counts else None, bool(counts) or wave)


def manual_posts():
    posts = []
    for when, title, total, wave, url in MANUAL:
        stamp = datetime.strptime(when, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
        posts.append({"date": int(stamp.timestamp()), "title": title, "total": total,
                      "wave": wave, "url": url, "source": "manual"})
    return posts


def day(stamp):
    return datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y-%m-%d")


def merge_posts(saved_steam, manual):
    """Hand-added entries win over a Steam post that reports the same thing on the same day."""
    merged = list(manual)
    for post in saved_steam:
        duplicate = any(
            day(m["date"]) == day(post["date"]) and m["wave"] == post["wave"]
            and (post["total"] is None or m["total"] == post["total"])
            for m in manual)
        if not duplicate:
            merged.append(post)
    return sorted(merged, key=lambda p: p["date"])


def main(now=None, fetch=get_json):
    now = int(now or time.time())
    data = {"samples": [], "steam_posts": []}
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, encoding="utf-8") as handle:
            data.update(json.load(handle))  # A damaged file stops the run so history is not overwritten.

    try:
        result = fetch(COUNT_URL)["response"]
        count = result["player_count"]
        if result.get("result") == 1 and count > 0:  # Zero is almost always an API glitch.
            data["samples"].append([now, count])
            print(f"Players now: {count}")
        else:
            print(f"::warning::Steam returned no usable player count: {result}")
    except Exception as error:
        print(f"::warning::Player count failed: {error}")

    try:
        known = {p["id"]: p for p in data["steam_posts"]}
        for item in fetch(NEWS_URL)["appnews"]["newsitems"]:
            if item.get("feedname") != "steam_community_announcements":
                continue  # Official posts only, not press articles.
            found = read_post(item.get("title", ""), item.get("contents", ""))
            if found:
                total, wave = found
                known[item["gid"]] = {"id": item["gid"], "date": item["date"], "title": item["title"],
                                      "total": total, "wave": wave, "url": item["url"], "source": "steam"}
        data["steam_posts"] = list(known.values())
        data["news_checked"] = now
    except Exception as error:
        print(f"::warning::Steam news check failed: {error}")

    data["samples"] = [s for s in data["samples"] if s[0] >= now - KEEP_DAYS * 86400]
    data["posts"] = merge_posts(data["steam_posts"], manual_posts())

    with open(DATA_FILE + ".tmp", "w", encoding="utf-8") as handle:
        json.dump(data, handle, separators=(",", ":"))
    os.replace(DATA_FILE + ".tmp", DATA_FILE)


if __name__ == "__main__":
    main()
