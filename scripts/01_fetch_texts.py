#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Wikimedia Wikisource『元和郡縣圖志』（李吉甫撰・唐）全現存34巻のwikitextを
MediaWiki API 経由で取得し、原文/ に保存するスクリプト。
欠巻: 19, 20, 23, 24, 26, 35, 36（清四庫本系テキストの欠落巻）。
"""
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
RAW_DIR = BASE_DIR / "原文"
RAW_DIR.mkdir(parents=True, exist_ok=True)

API_URL = "https://zh.wikisource.org/w/api.php"
BOOK_PREFIX = "元和郡縣圖志"
VOLUMES = list(range(1, 19)) + [21, 22, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 37, 38, 39, 40]


def fetch_wikitext(title: str) -> str:
    params = {
        "action": "parse",
        "page": title,
        "prop": "wikitext",
        "format": "json",
        "formatversion": "2",
    }
    url = API_URL + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": "YuanheJunxianTuzhiGIS/1.0 (Historical Atlas Research; educational)"})
    for attempt in range(6):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return data.get("parse", {}).get("wikitext", "")
        except urllib.error.HTTPError as e:
            if e.code in (429, 503):
                wait = 8 * (attempt + 1)
                print(f"  HTTP {e.code}: wait {wait}s")
                time.sleep(wait)
            else:
                raise
    return ""


def main():
    # 目録ページも保存
    toc = fetch_wikitext(BOOK_PREFIX)
    (RAW_DIR / "目録.wikitext").write_text(toc, encoding="utf-8")

    for i in VOLUMES:
        fname = f"卷{i:02d}.wikitext"
        fpath = RAW_DIR / fname
        if fpath.exists() and fpath.stat().st_size > 200:
            print(f"[skip] {fname}")
            continue
        title = f"{BOOK_PREFIX}/卷{i:02d}"
        txt = fetch_wikitext(title)
        if txt:
            fpath.write_text(txt, encoding="utf-8")
            print(f"[ok] {fname} ({len(txt)} chars)")
        else:
            print(f"[missing] {title}")
        time.sleep(2.0)
    print("done")


if __name__ == "__main__":
    main()
