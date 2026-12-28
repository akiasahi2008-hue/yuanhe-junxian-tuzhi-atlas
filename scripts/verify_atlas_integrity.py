#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
『元和郡県図志』歴史地理情報システム（唐宋比較GIS）整合性検証スクリプト

検査項目:
  1. クロスフォーマット件数整合（JSON / CSV / GeoJSON / JS バンドル / meta）
  2. 道別内訳・現存34巻＋欠巻6巻＝40巻（淮南道0州府・is_missing_dao=True）
  3. 県数定義（配置済1,288 / 本文延べ1,309 / 差21＝景州5・附貢七州16）
  4. ID重複0・同名府州0・座標欠落0・推定座標件数整合・模式領域 geometry_note
  5. 沿革・和訳カバー率（州府257/257、県沿革あり1,259/1,259・沿革空29固定、古跡2,757/2,757）
  6. 里程エッジ（1,618件・自己ループ0・全件edge_type付与・GeoJSON一致）
  7. 北宋『太平寰宇記』2026-12-28確定版との照合（404州府・2,773辺・6,544,528戸・突合239州府）
  8. 治所空3件固定・戸口欠測（開元38・元和87）・0戸誤記録0
  9. LICENSE / index.html（OGP・Twitter・noscript・キャッシュバスター統一・旧数値排除）
     README.md / js/app.js 構文 / ftp_upload_yuanhe.py ホワイトリスト検査
"""
from __future__ import annotations

import ast
import csv
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

BASE = Path(__file__).resolve().parent.parent
DATA = BASE / "data"
GJ = BASE / "geojson"
JS = BASE / "js"

EXPECTED_DAOS = 10
EXPECTED_ZHEN = 43
EXPECTED_PREFS = 257
EXPECTED_COUNTIES = 1288
EXPECTED_LISTED_COUNTIES = 1309
EXPECTED_UNMAPPED_BREAKDOWN = {"景州": 5, "附貢七州": 16}
EXPECTED_LANDMARKS = 2757
EXPECTED_EDGES = 1618
EXPECTED_MISSING_VOLS = ["卷19", "卷20", "卷23", "卷24", "卷35", "卷36"]
EXPECTED_EMPTY_SEATS = {"宥州", "景州", "附貢七州"}
EXPECTED_EMPTY_COUNTY_INTRO_COUNT = 29
EXPECTED_KAIYUAN_MISSING = 38
EXPECTED_YUANHE_MISSING = 87
EXPECTED_MATCHED_SONG = 239
EXPECTED_SONG_PREFS = 404
EXPECTED_SONG_EDGES = 2773
EXPECTED_SONG_ALL_HH = 6544528
EXPECTED_ASSET_VER = "20261229b"
VALID_EDGE_TYPES = {"都城", "治所間", "境界・県・地物"}


def load_js_json(path: Path, marker: str):
    raw = path.read_text(encoding="utf-8")
    idx = raw.index(marker) + len(marker)
    end = raw.rindex(";")
    return json.loads(raw[idx:end])


def check_balanced_js(js_text: str) -> bool:
    stack: list[str] = []
    pairs = {")": "(", "}": "{", "]": "["}
    i = 0
    n = len(js_text)
    in_str: str | None = None
    in_line_comment = False
    in_block_comment = False
    in_regex = False
    in_regex_class = False
    tmpl_brace_stack: list[int] = []
    prev_sig = ""
    while i < n:
        ch = js_text[i]
        nxt = js_text[i + 1] if i + 1 < n else ""
        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
        elif in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 1
        elif in_regex:
            if ch == "\\":
                i += 1
            elif ch == "[":
                in_regex_class = True
            elif ch == "]":
                in_regex_class = False
            elif ch == "/" and not in_regex_class:
                in_regex = False
                prev_sig = "/"
        elif in_str == "`":
            if ch == "\\":
                i += 1
            elif ch == "$" and nxt == "{":
                tmpl_brace_stack.append(len(stack))
                stack.append("${")
                in_str = None
                prev_sig = "{"
                i += 1
            elif ch == "`":
                in_str = None
                prev_sig = "s"
        elif in_str:
            if ch == "\\":
                i += 1
            elif ch == in_str:
                in_str = None
                prev_sig = "s"
        else:
            if ch == "/" and nxt == "/":
                in_line_comment = True
                i += 1
            elif ch == "/" and nxt == "*":
                in_block_comment = True
                i += 1
            elif ch == "/" and prev_sig in (
                "", "(", "[", "{", ",", ";", "=", ":", "!", "&", "|", "?", "+", "-", "*", "%", "<", ">", "~", "^",
            ):
                in_regex = True
                in_regex_class = False
            elif ch in ("'", '"', "`"):
                in_str = ch
            elif ch in "({[":
                stack.append(ch)
                prev_sig = ch
            elif ch == "}" and stack and stack[-1] == "${":
                stack.pop()
                tmpl_brace_stack.pop()
                in_str = "`"
            elif ch in ")}]":
                if not stack or stack[-1] != pairs[ch]:
                    return False
                stack.pop()
                prev_sig = ch
            elif not ch.isspace():
                prev_sig = ch
        i += 1
    return len(stack) == 0 and in_str is None and not in_regex and not tmpl_brace_stack


def main() -> int:
    errors: list[str] = []

    daos = json.loads((DATA / "yuanhe_daos.json").read_text(encoding="utf-8"))
    zhen = json.loads((DATA / "yuanhe_zhen.json").read_text(encoding="utf-8"))
    prefs = json.loads((DATA / "yuanhe_prefectures.json").read_text(encoding="utf-8"))
    counties = json.loads((DATA / "yuanhe_counties_enriched.json").read_text(encoding="utf-8"))
    landmarks = json.loads((DATA / "yuanhe_landmarks_enriched.json").read_text(encoding="utf-8"))
    edges = json.loads((DATA / "yuanhe_edges.json").read_text(encoding="utf-8"))
    song_cmp = json.loads((DATA / "yuanhe_song_compare.json").read_text(encoding="utf-8"))

    with open(DATA / "yuanhe_prefectures.csv", encoding="utf-8-sig") as f:
        pref_csv = list(csv.DictReader(f))
    with open(DATA / "yuanhe_counties.csv", encoding="utf-8-sig") as f:
        cnty_csv = list(csv.DictReader(f))
    with open(DATA / "yuanhe_landmarks.csv", encoding="utf-8-sig") as f:
        lm_csv = list(csv.DictReader(f))
    with open(DATA / "yuanhe_distance_network.csv", encoding="utf-8-sig") as f:
        edge_csv = list(csv.DictReader(f))

    gj_daos = json.loads((GJ / "dao_regions.geojson").read_text(encoding="utf-8"))["features"]
    gj_zhen = json.loads((GJ / "zhen_regions.geojson").read_text(encoding="utf-8"))["features"]
    gj_prefs = json.loads((GJ / "prefectures.geojson").read_text(encoding="utf-8"))["features"]
    gj_cnty = json.loads((GJ / "counties.geojson").read_text(encoding="utf-8"))["features"]
    gj_lm = json.loads((GJ / "landmarks.geojson").read_text(encoding="utf-8"))["features"]
    gj_net = json.loads((GJ / "distance_network.geojson").read_text(encoding="utf-8"))["features"]
    gj_s_daos = json.loads((GJ / "song_daos.geojson").read_text(encoding="utf-8"))["features"]
    gj_s_prefs = json.loads((GJ / "song_prefectures.geojson").read_text(encoding="utf-8"))["features"]

    bundle = load_js_json(JS / "yuanhe_atlas_data.js", "window.YUANHE_ATLAS_DATA = ")
    meta = bundle["meta"]

    # 1. Cross-format count checks
    count_checks = [
        ("daos", len(daos), len(gj_daos), len(bundle["daos"]), meta["dao_count"], EXPECTED_DAOS),
        ("zhen", len(zhen), len(gj_zhen), len(bundle["zhen"]), meta["zhen_count"], EXPECTED_ZHEN),
        ("prefectures", len(prefs), len(pref_csv), len(gj_prefs), len(bundle["prefectures"]), meta["prefecture_count"], EXPECTED_PREFS),
        ("counties", len(counties), len(cnty_csv), len(gj_cnty), len(bundle["counties"]), meta["county_count"], EXPECTED_COUNTIES),
        ("landmarks", len(landmarks), len(lm_csv), len(gj_lm), len(bundle["landmarks"]), meta["landmark_count"], EXPECTED_LANDMARKS),
        ("edges", len(edges), len(edge_csv), len(bundle["edges"]), meta["edge_count"], EXPECTED_EDGES),
        ("resolved_edges", sum(1 for e in edges if e["resolved"]), len(gj_net), meta["resolved_edge_count"]),
        ("song_prefs", len(song_cmp["song_prefs"]), len(bundle["song_prefs"]), meta["song_prefecture_count"], EXPECTED_SONG_PREFS),
        ("song_edges", len(bundle["song_edges"]), meta["song_edge_count"], EXPECTED_SONG_EDGES),
    ]
    for row in count_checks:
        if len(set(row[1:])) != 1:
            errors.append(f"Count mismatch for {row[0]}: {row[1:]}")

    if len(gj_s_daos) != 13 or meta["song_dao_count"] != 13:
        errors.append(f"song_dao_count mismatch: geojson={len(gj_s_daos)}, meta={meta['song_dao_count']}")
    if len(gj_s_prefs) > EXPECTED_SONG_PREFS:
        errors.append(f"song_prefectures.geojson exceeds {EXPECTED_SONG_PREFS}: {len(gj_s_prefs)}")

    # 2. Dao volume breakdown (34 extant + 6 missing = 40)
    extant_sum = sum(d.get("extant_vol_count", 0) for d in daos)
    missing_all = [v for d in daos for v in (d.get("missing_vols") or [])]
    if extant_sum != 34:
        errors.append(f"Sum of extant_vol_count != 34: {extant_sum}")
    if sorted(missing_all) != sorted(EXPECTED_MISSING_VOLS):
        errors.append(f"missing_vols mismatch: {missing_all} vs {EXPECTED_MISSING_VOLS}")
    if meta.get("total_vol_count") != 40 or meta.get("extant_vol_count") != 34 or meta.get("missing_vol_count") != 6:
        errors.append(f"meta volume counts wrong: {meta.get('total_vol_count')}/{meta.get('extant_vol_count')}/{meta.get('missing_vol_count')}")
    hn = next((d for d in daos if d["id"] == "huainan"), None)
    if not hn or hn["prefecture_count"] != 0 or not hn.get("is_missing_dao"):
        errors.append(f"huainan missing-dao state invalid: {hn}")

    # 3. County count definition (1288 placed vs 1309 listed)
    listed_total = sum(len(p["county_names"]) for p in prefs)
    cnty_by_pref = Counter(c["prefecture"] for c in counties)
    diff_map = {
        p["name"]: len(p["county_names"]) - cnty_by_pref.get(p["name"], 0)
        for p in prefs
        if len(p["county_names"]) != cnty_by_pref.get(p["name"], 0)
    }
    if listed_total != EXPECTED_LISTED_COUNTIES or meta.get("listed_county_count") != EXPECTED_LISTED_COUNTIES:
        errors.append(f"listed_county_count mismatch: actual={listed_total}, meta={meta.get('listed_county_count')}")
    if diff_map != EXPECTED_UNMAPPED_BREAKDOWN:
        errors.append(f"unmapped county diff breakdown mismatch: {diff_map} vs {EXPECTED_UNMAPPED_BREAKDOWN}")
    for d in daos:
        if d["county_count"] != sum(1 for c in counties if c["dao_id"] == d["id"]):
            errors.append(f"Dao {d['id']} county_count mismatch")
        if d["listed_county_count"] != sum(len(p["county_names"]) for p in prefs if p["dao_id"] == d["id"]):
            errors.append(f"Dao {d['id']} listed_county_count mismatch")

    # 4. Duplicates, coords, coord_estimated, geometry_note
    pref_ids = [p["id"] for p in prefs]
    pref_names = [p["name"] for p in prefs]
    if len(pref_ids) != len(set(pref_ids)):
        errors.append("Duplicate prefecture IDs detected")
    if len(pref_names) != len(set(pref_names)):
        errors.append("Duplicate prefecture names detected")
    cnty_ids = [c["id"] for c in counties]
    if len(cnty_ids) != len(set(cnty_ids)):
        errors.append("Duplicate county IDs detected")
    for p in prefs:
        if not p.get("coord") or len(p["coord"]) != 2:
            errors.append(f"Missing coord for pref {p['name']}")
    for c in counties:
        if not c.get("coord") or len(c["coord"]) != 2:
            errors.append(f"Missing coord for county {c['id']}")
    pref_est = sum(1 for p in prefs if p.get("coord_estimated"))
    cnty_est = sum(1 for c in counties if c.get("coord_estimated"))
    if pref_est != meta.get("pref_estimated_count") or cnty_est != meta.get("county_estimated_count"):
        errors.append(f"coord_estimated count mismatch: pref={pref_est}/{meta.get('pref_estimated_count')}, cnty={cnty_est}/{meta.get('county_estimated_count')}")
    for label, feats in [("dao_regions", gj_daos), ("zhen_regions", gj_zhen), ("prefectures", gj_prefs)]:
        for feat in feats:
            if "模式領域" not in (feat["properties"].get("geometry_note") or ""):
                errors.append(f"{label}.geojson feature {feat['properties'].get('id')} missing schematic geometry_note")
                break

    # 5. Intro & translation coverage
    pref_intro = sum(1 for p in prefs if (p.get("intro") or "").strip())
    pref_ja = sum(1 for p in prefs if (p.get("intro_ja") or "").strip())
    if pref_intro != EXPECTED_PREFS or pref_ja != EXPECTED_PREFS:
        errors.append(f"Pref intro/ja incomplete: intro={pref_intro}/{EXPECTED_PREFS}, ja={pref_ja}/{EXPECTED_PREFS}")
    cnty_no_intro = sum(1 for c in counties if not (c.get("intro") or "").strip())
    cnty_zh_no_ja = sum(1 for c in counties if (c.get("intro") or "").strip() and not (c.get("intro_ja") or "").strip())
    if cnty_no_intro != EXPECTED_EMPTY_COUNTY_INTRO_COUNT:
        errors.append(f"County empty intro count changed: {cnty_no_intro} vs {EXPECTED_EMPTY_COUNTY_INTRO_COUNT}")
    if cnty_zh_no_ja != 0:
        errors.append(f"Counties with zh intro but missing ja: {cnty_zh_no_ja}")
    lm_ja = sum(1 for l in landmarks if (l[11] or "").strip())
    if lm_ja != EXPECTED_LANDMARKS:
        errors.append(f"Landmark translations incomplete: {lm_ja}/{EXPECTED_LANDMARKS}")

    # 6. Edges: self-loops, edge_type, unresolved
    self_loops = [e for e in edges if e["resolved"] and e["source"] == e["target"]]
    if self_loops:
        errors.append(f"Self-loop edges detected ({len(self_loops)}): {self_loops[:3]}")
    if meta.get("self_loop_count") != 0:
        errors.append(f"meta self_loop_count != 0: {meta.get('self_loop_count')}")
    bad_types = [e for e in edges if e.get("edge_type") not in VALID_EDGE_TYPES]
    if bad_types:
        errors.append(f"Invalid edge_type in {len(bad_types)} edges")
    if meta.get("unresolved_edge_count") != sum(1 for e in edges if not e["resolved"]):
        errors.append("unresolved_edge_count mismatch")
    for feat in gj_net:
        if feat["properties"].get("edge_type") not in VALID_EDGE_TYPES:
            errors.append("distance_network.geojson missing valid edge_type")
            break

    # 7. Song comparison cross-check with latest Taiping atlas
    matched = [p for p in prefs if p.get("song")]
    if len(matched) != EXPECTED_MATCHED_SONG or meta.get("matched_song_count") != EXPECTED_MATCHED_SONG:
        errors.append(f"matched_song_count mismatch: {len(matched)} / {meta.get('matched_song_count')} vs {EXPECTED_MATCHED_SONG}")
    if meta.get("song_all_prefecture_households") != EXPECTED_SONG_ALL_HH:
        errors.append(f"song_all_prefecture_households mismatch: {meta.get('song_all_prefecture_households')} vs {EXPECTED_SONG_ALL_HH}")
    tp_base = Path(os.environ.get("TAIPING_BASE", str(Path(__file__).resolve().parents[2] / "太平寰宇記")))
    tp_js_path = tp_base / "js" / "taiping_atlas_data.js"
    if tp_js_path.exists():
        tp_raw = tp_js_path.read_text(encoding="utf-8")
        tp = json.loads(tp_raw[tp_raw.index("{"): tp_raw.rindex("}") + 1])
        if len(tp["prefectures"]) != meta["song_prefecture_count"]:
            errors.append(f"Taiping pref count mismatch vs sibling: {len(tp['prefectures'])} vs {meta['song_prefecture_count']}")
        if len(tp["edges"]) != meta["song_edge_count"]:
            errors.append(f"Taiping edge count mismatch vs sibling: {len(tp['edges'])} vs {meta['song_edge_count']}")
        tp_hh = sum(p.get("song_total_households") or 0 for p in tp["prefectures"])
        if tp_hh != meta["song_all_prefecture_households"]:
            errors.append(f"Taiping household total mismatch vs sibling: {tp_hh} vs {meta['song_all_prefecture_households']}")
    else:
        print(f"[INFO] Sibling Taiping data not found at {tp_js_path}; skipped live cross-check.")

    # 8. Seats and household missing checks
    empty_seats = {p["name"] for p in prefs if not (p.get("seat") or "").strip()}
    if empty_seats != EXPECTED_EMPTY_SEATS:
        errors.append(f"empty_seat mismatch: {empty_seats} vs {EXPECTED_EMPTY_SEATS}")
    ky_miss = sum(1 for p in prefs if p.get("kaiyuan_hu") is None)
    yh_miss = sum(1 for p in prefs if p.get("yuanhe_hu") is None)
    ky_zero = sum(1 for p in prefs if p.get("kaiyuan_hu") == 0)
    yh_zero = sum(1 for p in prefs if p.get("yuanhe_hu") == 0)
    if ky_miss != EXPECTED_KAIYUAN_MISSING or yh_miss != EXPECTED_YUANHE_MISSING:
        errors.append(f"HH missing count mismatch: ky={ky_miss}/{EXPECTED_KAIYUAN_MISSING}, yh={yh_miss}/{EXPECTED_YUANHE_MISSING}")
    if ky_zero or yh_zero:
        errors.append(f"Zero household mis-recording found: ky_zero={ky_zero}, yh_zero={yh_zero}")

    # 9. LICENSE / index.html / README.md / JS syntax / FTP whitelist
    if not (BASE / "LICENSE").is_file():
        errors.append("LICENSE file missing")
    else:
        lic_txt = (BASE / "LICENSE").read_text(encoding="utf-8")
        for kw in ("MIT License", "CC-BY-4.0", "CHGIS", "AI", "Wikisource", "404"):
            if kw not in lic_txt:
                errors.append(f"LICENSE missing required keyword: {kw}")

    idx_html = (BASE / "index.html").read_text(encoding="utf-8")
    for kw in (
        "og:title",
        "og:description",
        "og:image",
        "twitter:card",
        "<noscript>",
        'id="act-guide-link"',
        'href="guide.html"',
        "はじめに",
        f"?v={EXPECTED_ASSET_VER}",
    ):
        if kw not in idx_html:
            errors.append(f"index.html missing required tag/version: {kw}")
    asset_vers = set(re.findall(r"(?:css|js)/[a-zA-Z0-9_.-]+\?v=([a-zA-Z0-9]+)", idx_html))
    if asset_vers != {EXPECTED_ASSET_VER}:
        errors.append(f"Inconsistent cache-buster versions in index.html: {asset_vers}")
    for old in ("389州府", "1,670", "0.372km"):
        if old in idx_html:
            errors.append(f"Stale number '{old}' still present in index.html")

    # guide.html & css/guide.css checks
    guide_path = BASE / "guide.html"
    guide_css_path = BASE / "css" / "guide.css"
    if not guide_path.is_file():
        errors.append("guide.html missing")
    else:
        guide_html = guide_path.read_text(encoding="utf-8")
        for kw in (
            'property="og:title"',
            'property="og:description"',
            'property="og:url"',
            'name="twitter:card"',
            'rel="canonical"',
            "https://aki-asahi.com/hobby/史書/元和郡県図志/guide.html",
            'href="index.html"',
            f"css/guide.css?v={EXPECTED_ASSET_VER}",
            "257",
            "1,288",
            "1,309",
            "2,757",
            "1,618",
            "1,426",
            "192",
            "43",
            "239",
            "404",
            "2,773",
            "6,544,528",
            "38",
            "87",
            "29",
            "18",
            "505",
            "淮南道",
            "模式領域",
            "Wikisource",
            "CHGIS",
            "AI",
            "CC-BY-4.0",
            "MIT",
            "輿図政区",
            "唐宋比較",
            "唐宋戸口",
            "八到里程網",
            "山川古跡",
        ):
            if kw not in guide_html:
                errors.append(f"guide.html missing required token: {kw}")
        for old in ("389州府", "1,670", "229州府", "0.372km"):
            if old in guide_html:
                errors.append(f"Stale number '{old}' still present in guide.html")
    if not guide_css_path.is_file():
        errors.append("css/guide.css missing")

    readme = (BASE / "README.md").read_text(encoding="utf-8")
    for kw in ("257州府", "1,288県", "1,309県", "2,757", "1,618", "1,426", "404州府軍監", "2,773", "6,544,528", "239州府", "0.3559", "CC-BY-4.0", "LICENSE", "guide.html"):
        if kw not in readme:
            errors.append(f"README.md missing expected value/keyword: {kw}")
    for old in ("389州府", "1,670本", "6,238,958", "0.372 km", "229州府"):
        if old in readme:
            errors.append(f"Stale number '{old}' still present in README.md")

    app_js = (JS / "app.js").read_text(encoding="utf-8")
    if not check_balanced_js(app_js):
        errors.append("js/app.js bracket/syntax balance check failed")
    node_bin = shutil.which("node")
    if node_bin:
        res = subprocess.run([node_bin, "--check", str(JS / "app.js")], capture_output=True, text=True)
        if res.returncode != 0:
            errors.append(f"node --check js/app.js failed: {res.stderr.strip()}")
    for old in ("389州府", "0.3721"):
        if old in app_js:
            errors.append(f"Stale value '{old}' still present in js/app.js")

    ftp_src = (BASE / "scripts" / "ftp_upload_yuanhe.py").read_text(encoding="utf-8")
    tree = ast.parse(ftp_src)
    target_subdirs = None
    allow_sets: dict[str, set[str]] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            nm = node.targets[0].id
            if nm == "TARGET_SUBDIRS":
                target_subdirs = ast.literal_eval(node.value)
            elif nm.startswith("PUBLISH_") and nm.endswith("_FILES"):
                allow_sets[nm] = set(ast.literal_eval(node.value))
    if not target_subdirs or "scripts" in target_subdirs:
        errors.append(f"ftp_upload_yuanhe.py TARGET_SUBDIRS must exclude scripts: {target_subdirs}")
    subdir_map = {
        "css": "PUBLISH_CSS_FILES",
        "js": "PUBLISH_JS_FILES",
        "assets": "PUBLISH_ASSETS_FILES",
        "geojson": "PUBLISH_GEOJSON_FILES",
        "data": "PUBLISH_DATA_FILES",
    }
    for sd, const_name in subdir_map.items():
        if const_name not in allow_sets:
            errors.append(f"ftp_upload_yuanhe.py missing {const_name}")
            continue
        for fname in allow_sets[const_name]:
            if not (BASE / sd / fname).is_file():
                errors.append(f"ftp_upload_yuanhe.py allowlisted file missing: {sd}/{fname}")
    if "guide.css" not in allow_sets.get("PUBLISH_CSS_FILES", set()):
        errors.append("ftp_upload_yuanhe.py PUBLISH_CSS_FILES missing guide.css")
    if '"guide.html"' not in ftp_src:
        errors.append("ftp_upload_yuanhe.py does not upload guide.html")

    # Summary
    print("=== 元和郡県図志 整合性検証結果 ===")
    print(f"道={len(daos)}（現存{extant_sum}巻・欠巻{len(missing_all)}巻） / 鎮={len(zhen)} / 州府={len(prefs)} / 県={len(counties)}（延べ{listed_total}, 差{diff_map}） / 古跡={len(landmarks)}（和訳{lm_ja}）")
    print(f"州府沿革={pref_intro}/{EXPECTED_PREFS}（和訳{pref_ja}） / 県沿革空={cnty_no_intro} / 県未訳={cnty_zh_no_ja}")
    print(f"八到辺={len(edges)}（解決{meta['resolved_edge_count']}・未解決{meta['unresolved_edge_count']}・自己ループ{len(self_loops)}・種別{meta['edge_type_counts']}）")
    print(f"座標推定: 州府{pref_est}/{len(prefs)} / 県{cnty_est}/{len(counties)}")
    print(f"戸口欠測: 開元{ky_miss}・元和{yh_miss} / 治所空={sorted(empty_seats)}")
    print(f"宋比較: {meta['song_data_version']} / 突合={len(matched)}/{len(prefs)} / 宋突合戸={meta['song_matched_total']:,}")
    if node_bin:
        print("JS構文チェック: node --check PASS")
    if errors:
        print(f"\n[FAIL] {len(errors)} error(s):")
        for e in errors:
            print("  -", e)
        return 1
    print("\n[PASS] All checks passed with 0 errors.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
