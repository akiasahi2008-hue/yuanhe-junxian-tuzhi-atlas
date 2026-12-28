#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
『元和郡県図志』×『太平寰宇記』唐宋比較GISデータ構築スクリプト
- data/yuanhe_states.json / counties / landmarks を読み込み
- 太平寰宇記 JS バンドル（宋初十三道・州府・戸口・四至八到）と突合
- 座標・州府ポリゴン・節度使/觀察使ハル・県・古跡座標を付与
- data/yuanhe_*.json, CSV, geojson/*.geojson, js/yuanhe_atlas_data.js を出力
"""
from __future__ import annotations
import json, re, math, hashlib, csv, sys, os
from pathlib import Path
from collections import defaultdict, Counter

BASE = Path(__file__).resolve().parent.parent
DATA = BASE / "data"
GEO = BASE / "geojson"
JS = BASE / "js"
for p in (DATA, GEO, JS):
    p.mkdir(exist_ok=True)

# 兄弟プロジェクト『太平寰宇記』のデータ（環境変数 TAIPING_BASE で上書き可能）
TP_BASE = Path(os.environ.get("TAIPING_BASE", str(Path(__file__).resolve().parents[2] / "太平寰宇記")))
TP_JS = TP_BASE / "js" / "taiping_atlas_data.js"
TP_REF = TP_BASE / "data" / "reference_geo.json"

TANG_LI_KM = 0.45  # 唐里→km の概算換算

# 沿革（原典）の現代語訳データ（任意。存在すれば intro_ja としてバンドルに含める）
INTRO_JA_PATH = DATA / "yuanhe_intro_ja.json"
INTRO_JA = {"prefectures": {}, "counties": {}}
if INTRO_JA_PATH.exists():
    _ja = json.loads(INTRO_JA_PATH.read_text(encoding="utf-8"))
    INTRO_JA["prefectures"] = _ja.get("prefectures") or {}
    INTRO_JA["counties"] = _ja.get("counties") or {}
    print(f"loaded intro_ja: prefectures={len(INTRO_JA['prefectures'])} counties={len(INTRO_JA['counties'])}")

# 山川古跡の解説現代語訳（任意。存在すれば desc_ja としてバンドルに含める）
LANDMARKS_JA_PATH = DATA / "yuanhe_landmarks_ja.json"
LANDMARKS_JA = {}
if LANDMARKS_JA_PATH.exists():
    _lja = json.loads(LANDMARKS_JA_PATH.read_text(encoding="utf-8"))
    LANDMARKS_JA = _lja.get("landmarks") or {}
    print(f"loaded landmark translations: {len(LANDMARKS_JA)}")

def landmark_ja_key(lm):
    raw = f"{lm.get('state', '')}|{lm.get('county', '')}|{lm.get('name', '')}|{lm.get('desc', '')}"
    return hashlib.md5(raw.encode("utf-8")).hexdigest()

# ------------------------------------------------------------------ 基本ユーティリティ
def haversine(lon1, lat1, lon2, lat2):
    R = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(min(1.0, math.sqrt(a)))


def stable_hash(s: str) -> int:
    return int(hashlib.md5(s.encode("utf-8")).hexdigest()[:8], 16)


def make_circle_ring(lon, lat, radius=0.3, n=8):
    pts = []
    kx = 1.0 / max(0.35, math.cos(math.radians(lat)))
    for i in range(n):
        a = 2 * math.pi * i / n
        pts.append([round(lon + math.cos(a) * radius * kx, 4), round(lat + math.sin(a) * radius, 4)])
    pts.append(pts[0][:])
    return pts


def convex_hull(points):
    pts = sorted(set((round(x, 5), round(y, 5)) for x, y in points))
    if len(pts) <= 2:
        return [[p[0], p[1]] for p in pts]
    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    lower = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    hull = lower[:-1] + upper[:-1]
    return [[p[0], p[1]] for p in hull]


def expand_ring(ring, factor=1.08):
    if not ring:
        return ring
    cx = sum(p[0] for p in ring) / len(ring)
    cy = sum(p[1] for p in ring) / len(ring)
    out = []
    for x, y in ring:
        out.append([round(cx + (x - cx) * factor, 4), round(cy + (y - cy) * factor, 4)])
    if out:
        out.append(out[0][:])
    return out


def shape_to_rings(shape):
    """GeoJSON Polygon / MultiPolygon → [[ [lon,lat], ... ], ...]"""
    if not shape:
        return []
    t = shape.get("type")
    c = shape.get("coordinates") or []
    if t == "Polygon":
        return [r for r in c if r and len(r) >= 3]
    if t == "MultiPolygon":
        rings = []
        for poly in c:
            if poly:
                rings.append(poly[0])
        return rings
    return []


# ------------------------------------------------------------------ 漢数字
CN_DIGIT = {"零": 0, "〇": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "两": 2, "兩": 2}
CN_UNIT = {"十": 10, "百": 100, "千": 1000}

def cn2int(s):
    if not s:
        return None
    s = s.strip()
    if s.isdigit():
        return int(s)
    total, section, num, seen = 0, 0, 0, False
    for ch in s:
        if ch in CN_DIGIT:
            num = CN_DIGIT[ch]; seen = True
        elif ch in CN_UNIT:
            if num == 0 and ch == "十":
                num = 1
            section += num * CN_UNIT[ch]; num = 0; seen = True
        elif ch == "萬":
            section += num
            total += (section or 1) * 10000
            section = 0; num = 0; seen = False
        else:
            return None
    if not seen and total == 0:
        return None
    return total + section + num


# ------------------------------------------------------------------ 入力読み込み
print("loading inputs...")
states = json.loads((DATA / "yuanhe_states.json").read_text(encoding="utf-8"))
counties_raw = json.loads((DATA / "yuanhe_counties.json").read_text(encoding="utf-8"))
landmarks_raw = json.loads((DATA / "yuanhe_landmarks.json").read_text(encoding="utf-8"))

tp_js = TP_JS.read_text(encoding="utf-8")
song = json.loads(tp_js[tp_js.index("{"): tp_js.rindex("}") + 1])
ref = json.loads(TP_REF.read_text(encoding="utf-8"))

song_prefs = {p["name"]: p for p in song["prefectures"]}
song_pref_list = song["prefectures"]
song_dao_by_id = {d["id"]: d for d in song["daos"]}

# 唐→宋の州名改称・異体字マッピング（比較可能な範囲で対応）
ALIAS = {
    "京兆府": "雍州",      # 唐・京兆府＝宋・雍州（京兆郡）
    "汴州": "開封府",      # 唐・汴州＝宋・開封府（東京）
    "太原府": "并州",      # 唐・太原府＝宋・并州（太原郡）
    "河中府": "蒲州",      # 唐・河中府＝宋・蒲州（河中府）
    "成都府": "益州",      # 唐・成都府＝宋・益州（成都府）
    "礠州": "磁州",
    "虔州": "䖍州",
    "黃州": "黄州",
    "巂州": "嶲州",
    "鬆州": "松州",
    "靜州": "静州",
    "滬州": "瀘州",
    "申州": "信陽軍",      # 唐・申州→宋・信陽軍
    "沔州": "漢陽軍",      # 唐・沔州（漢陽）→宋・漢陽軍
    "沁州": "威勝軍",      # 唐・沁州→宋・威勝軍
    "恒州": "鎮州",        # 唐・恒州→宋・鎮州
    "單于大都護府": "振武軍",  # 唐・單于大都護府＝振武節度使理所→宋・振武軍
    "儀州": "遼州",        # 唐・河東道 儀州＝宋・河東道 遼州（樂平郡）
    "安南": "交州",        # 唐・安南都護府＝宋・嶺南道 交州（交趾郡）
    "峰州": "峯州",        # 異体字（承化郡・嘉寧）
    "武州": "階州",        # 唐・隴右道 武州→景福元年改称・宋・隴右道 階州（武都郡）
}

# 宋側データ欠損（太平寰宇記JSに州府エントリなし）の唐州について、
# 座標のみ歴史地理から推定・補完する（戸口・距離比較は「宋側記録なし」とする）
MANUAL_COORDS = {
    "同州": [110.10, 35.11],
    "邠州": [108.18, 35.16],
    "扶州": [104.20, 33.26],
    "宣州": [118.75, 30.95],
    "珍州": [107.40, 28.55],
    "錦州": [109.62, 27.85],
    "敘州": [109.56, 26.91],
    "溪州": [109.81, 28.98],
    "旋州": [109.30, 27.20],
    "雅州": [102.96, 30.25],
    "柘州": [103.20, 31.60],
    "姚州": [101.23, 25.52],
    "協州": [104.00, 27.20],
    "曲州": [103.60, 26.90],
    "龍州": [104.70, 32.40],
    "廣州": [113.26, 23.13],
    "嚴州": [109.20, 23.70],
    "富州": [111.30, 24.80],
    "思唐州": [110.40, 23.60],
    "巒州": [109.30, 22.90],
    "安南": [105.85, 21.03],
    "峰州": [105.20, 21.30],
    "附貢七州": [105.30, 20.90],
    "武州": [104.93, 33.39],
    "芳州": [103.80, 34.00],
    "臨州": [103.86, 35.38],
    "儀州": [113.38, 37.07],   # 唐・河東道 儀州（遼州）＝宋データの隴右・儀州とは別地
    "景州": [116.51, 37.70],   # 唐・河北道 滄景節度使 景州（宋 데이터의 嶺南・景州とは別地）
}

# 宋側データに同名異地の州があり、そのまま突合すると位置を誤るもの
FORCE_UNMATCHED = {"景州"}

GEOMETRY_NOTE = "模式領域（CHGIS参照または所属州府の凸包・簡易円による近似領域。実際の唐代行政界ではない）"

# 道別の現存巻・欠巻内訳（原文/目録.wikitext に照合、全40巻＝現存34巻＋欠巻6巻）
DAO_VOL_META = {
    "guannei": {"extant_vol_count": 4, "missing_vols": [], "missing_note": "", "is_missing_dao": False},
    "henan":   {"extant_vol_count": 7, "missing_vols": [], "missing_note": "", "is_missing_dao": False},
    "hedong":  {"extant_vol_count": 4, "missing_vols": [], "missing_note": "", "is_missing_dao": False},
    "hebei":   {"extant_vol_count": 3, "missing_vols": ["卷19"], "missing_note": "卷18半欠・卷19（河北道四）全闕", "is_missing_dao": False},
    "shannan": {"extant_vol_count": 2, "missing_vols": ["卷20", "卷23"], "missing_note": "卷20（山南道一）・卷23（山南道四・山南西道節度下）全闕", "is_missing_dao": False},
    "huainan": {"extant_vol_count": 0, "missing_vols": ["卷24"], "missing_note": "卷24（淮南道）全闕のため府州0件（申・光は河南道蔡州節度使、蘄・黃・安は江南道鄂岳觀察使に附見）", "is_missing_dao": True},
    "jiangnan":{"extant_vol_count": 6, "missing_vols": [], "missing_note": "卷25二頁欠（四庫提要に卷26闕と記すが底本Wikisourceには卷26浙東觀察使が現存）", "is_missing_dao": False},
    "jiannan": {"extant_vol_count": 3, "missing_vols": [], "missing_note": "", "is_missing_dao": False},
    "lingnan": {"extant_vol_count": 3, "missing_vols": ["卷35", "卷36"], "missing_note": "卷35（嶺南道二・嶺南節度使下）・卷36（嶺南道三）全闕", "is_missing_dao": False},
    "longyou": {"extant_vol_count": 2, "missing_vols": [], "missing_note": "", "is_missing_dao": False},
}

# 宋側にポリゴンが存在する推定州（reference prefPolys が正しい位置のもの）
MANUAL_POLY_KEYS = {"宣州": "宣州", "敘州": "叙州", "溪州": "溪州", "廣州": "广州"}

# ------------------------------------------------------------------ 道（唐十道）
DAO_DEFS = [
    # id, name, short, vols, capital, tint, anchor, desc, tangRegion titles, song dao ids
    ("guannei", "關內道", "關內", "卷01–04", "京兆府（上都・長安）", "#b5452f", [108.3, 36.2],
     "唐の首都・長安（京兆府）を擁する王畿。京兆府・鳳翔・涇原・邠寧・鄜坊・靈武・夏綏銀・振武・天德軍の各鎮を管轄し、關中平原から河套・鄂爾多斯南縁に及ぶ。",
     ["关内道"], ["guanxi"]),
    ("henan", "河南道", "河南", "卷05–11", "河南府（東都・洛陽）", "#b06a2c", [115.2, 34.4],
     "東都・河南府（洛陽）を中心に、汴宋・鄭滑・陳許・徐泗・蔡州・淄青・陝虢の各鎮を擁する中原。黃河下流から山東半島・淮北に及ぶ。",
     ["河南道"], ["henan"]),
    ("hedong", "河東道", "河東", "卷12–15", "太原府（北都・晉陽）", "#7c5a38", [112.4, 37.6],
     "河中・河東（太原）・澤潞の各節度使を置く。太行山脈と黃河に挾まれた山西高原の要衝で、北都太原府を擁する。",
     ["河东道"], ["hedong"]),
    ("hebei", "河北道", "河北", "卷16–18（卷19闕）", "魏州・鎮州・幽州", "#5c6b45", [116.0, 38.4],
     "河陽三城・魏博・恒冀・易定・滄景の各鎮。河北三鎮は唐代中葉以降の藩鎮体制の中核をなし、太行山東麓から渤海沿岸・遼西に及ぶ。卷18は半欠、卷19（河北道四）は闕巻のため17州のみの収録。",
     ["河北道"], ["hebei"]),
    ("shannan", "山南道", "山南", "卷21–22（卷20・23闕）", "襄州・興元府（梁州）", "#87486d", [110.8, 31.8],
     "襄陽節度使・山南西道節度使（興元府＝梁州）。漢水流域から秦嶺南麓・四川盆地北縁に及び、唐十道のうち山南東道・山南西道に分かれる。卷20（山南道一）・卷23（山南道四・山南西道節度下）は闕巻。",
     ["山南东道", "山南西道"], ["shannan_e", "shannan_w"]),
    ("huainan", "淮南道", "淮南", "卷24（闕）", "揚州（闕巻）", "#684c7d", [117.8, 32.2],
     "淮河と長江の間にあたる淮南の地。本図は卷第24（淮南道）が全闕のため、揚州・楚州・廬州・壽州等の条を収録しない（府州0件）。申・光は河南道蔡州節度使、蘄・黃・安は江南道鄂岳觀察使の条に附見する。",
     ["淮南道"], ["huainan"]),
    ("jiangnan", "江南道", "江南", "卷25–30", "潤州・越州・洪州・潭州・福州", "#2e5f85", [116.0, 28.4],
     "浙西・浙東・鄂岳・江南西道・宣歙・湖南・福建・黔州の各觀察使。長江デルタから福建・江西・湖南・貴州東部に及び、唐十道のうち江南東道・江南西道・黔中道に分かれる。卷25に二頁欠がある（四庫提要に卷26闕と記すが底本Wikisourceには卷26浙東觀察使が現存）。",
     ["江南东道", "江南西道", "黔中道"], ["jiangnan_e", "jiangnan_w"]),
    ("jiannan", "劍南道", "劍南", "卷31–33", "成都府・梓州", "#3b7366", [104.3, 30.0],
     "西川・東川の両節度使。成都平原を中心とする四川盆地と、西は吐蕃・南は西南夷に接する邊防の地。",
     ["剑南道"], ["jiannan_w", "jiannan_e"]),
    ("lingnan", "嶺南道", "嶺南", "卷34・37・38（卷35・36闕）", "廣州・桂州・邕州・安南", "#4d784e", [110.4, 23.4],
     "嶺南（廣州）・桂管・邕管・安南都護府。南嶺以南の沿海部から紅河デルタ（交州＝安南）に及び、南海貿易の門戶をなす。卷35（嶺南道二）・卷36（嶺南道三）は闕巻。",
     ["岭南道"], ["lingnan"]),
    ("longyou", "隴右道", "隴右", "卷39–40", "秦州・涼州・沙州", "#a86832", [100.2, 37.8],
     "秦州以下の隴右諸州と河西回廊（涼州・甘州・肅州・沙州・瓜州・伊州・西州・庭州）。秦嶺西端から河西走廊・西域東端に及ぶ。",
     [], ["longyou"]),
]
DAO_ORDER = [d[0] for d in DAO_DEFS]
DAO_NAME = {d[0]: d[1] for d in DAO_DEFS}
DAO_TINT = {d[0]: d[5] for d in DAO_DEFS}
DAO_ID_BY_NAME = {d[1]: d[0] for d in DAO_DEFS}

SONG_TITLE_TRAD = {
    "关内道": "關內道", "河南道": "河南道", "河东道": "河東道", "河北道": "河北道",
    "山南东道": "山南東道", "山南西道": "山南西道", "淮南道": "淮南道",
    "江南东道": "江南東道", "江南西道": "江南西道", "黔中道": "黔中道",
    "剑南道": "劍南道", "岭南道": "嶺南道",
}
tang_region_map = {r["title"]: r for r in ref.get("tangRegions", [])}

def region_rings(titles):
    rings = []
    for t in titles:
        r = tang_region_map.get(t)
        if not r:
            continue
        rings.extend(shape_to_rings(r.get("shape")))
    return rings

# ------------------------------------------------------------------ 節度使・觀察使（鎮）定義
ZHEN_DESC = {
    "京兆府（上都）": "唐の上都・長安を中心とする京畿。京兆府・華州・同州を管轄し、關中の核心をなす。",
    "鳳翔節度使": "隴右の要衝・鳳翔府を理所とし、隴州を管轄。",
    "涇原節度使": "涇州・原州を管轄し、吐蕃に對する西北邊防の要。",
    "邠寧節度使": "邠州・寧州・慶州を管轄する關中北部の防衛線。",
    "鄜坊觀察使": "鄜州・坊州・丹州・延州を管轄する陝北の觀察使。",
    "靈武節度使": "靈州を理所とし、會州・鹽州を管轄する朔方の要鎮。",
    "夏綏銀節度使": "夏州を理所とし、綏州・銀州・宥州を管轄する河套南縁の節度使。",
    "振武節度使": "單于大都護府を理所とする北邊の節度使。",
    "天德軍都防禦使": "豐州・天德軍を管轄する河套北縁の防禦使。",
    "河南府（東都）": "唐の東都・洛陽（河南府）を中心とする都畿。",
    "陝虢觀察使": "陝州・虢州・汝州を管轄し、兩京間の水陸要路を扼する。",
    "汴宋節度使": "汴州を理所とし、宋州・亳州・潁州を管轄する河南東部の要鎮（宣武軍）。",
    "鄭滑節度使": "滑州を理所とし、鄭州を管轄する黃河渡河点の要鎮。",
    "陳許節度使": "許州を理所とし、陳州を管轄する河南中部の節度使（忠武軍）。",
    "徐泗節度使": "徐州を理所とし、宿州・泗州・濠州を管轄する淮北の要鎮（武寧軍）。",
    "蔡州節度使": "蔡州を理所とし、申州・光州を管轄する淮西の節度使（淮西・彰義軍）。",
    "淄青節度使": "鄆州を理所とし、河南道東部12州を管轄する平盧・淄青の大鎮。",
    "河中節度使": "河中府を理所とし、絳州・晉州・慈州・隰州を管轄する黃河中流の要鎮。",
    "河東節度使": "太原府を理所とし、汾州以下11州を管轄する北都の節度使。",
    "澤潞節度使": "潞州を理所とし、澤州・邢州・洺州・磁州を管轄する太行山脈の要鎮（昭義軍）。",
    "河陽三城懷州節度使": "懷州を理所とする河陽三城の節度使。",
    "魏博節度使": "魏州を理所とし、相州・博州・衛州・貝州・澶州を管轄する河北三鎮の雄。",
    "恒冀節度使": "恒州（宋・鎮州）を理所とし、冀州・深州・趙州・德州・棣州を管轄する成德軍の地。",
    "易定節度使": "定州・易州を管轄する義武軍の地。",
    "滄景節度使": "滄州・景州を管轄する橫海軍の地。",
    "襄陽節度使": "襄州を理所とし、鄧州・復州・郢州・唐州・隨州・均州・房州を管轄する漢水流域の重鎮（山南東道）。",
    "山南西道節度使": "興元府（梁州）を理所とし、洋州・利州・鳳州・興州・成州・文州・扶州を管轄。",
    "浙西觀察使": "潤州を理所とし、常州・蘇州・杭州・湖州・睦州を管轄する浙西の觀察使（鎮海軍）。",
    "浙東觀察使": "越州を理所とし、婺州・衢州・處州・溫州・台州・明州を管轄する浙東の觀察使。",
    "鄂岳觀察使": "鄂州を理所とし、沔州・安州・黃州・蘄州・岳州を管轄する長江中流の觀察使（武昌軍）。",
    "江南西道觀察使": "洪州を理所とし、饒州・虔州・吉州・江州・袁州・信州・撫州を管轄する江西の觀察使。",
    "宣歙觀察使": "宣州を理所とし、歙州・池州を管轄する宣歙の觀察使（宣歙池觀察使）。",
    "湖南觀察使": "潭州を理所とし、衡州・郴州・永州・連州・道州・邵州を管轄する湖南の觀察使。",
    "福建觀察使": "福州を理所とし、建州・泉州・漳州・汀州を管轄する福建の觀察使。",
    "黔州觀察使": "黔州を理所とし、涪州以下15州を管轄する黔中の經略使。",
    "西川節度使": "成都府を理所とし、四川盆地西部26州を管轄する劍南の重鎮。",
    "東川節度使": "梓州を理所とし、四川盆地東部12州を管轄する東川の節度使。",
    "嶺南節度使": "廣州を理所とし、嶺南沿海7州を管轄する嶺南五府の首鎮。",
    "桂管經略使": "桂州を理所とし、桂北・桂中の12州を管轄する桂管經略使。",
    "邕管經略使": "邕州を理所とし、桂南・廣西沿海の8州を管轄する邕管經略使。",
    "安南都護府": "交州（安南）を中心に、愛州・驩州・峰州・陸州・演州を管轄する安南都護府。",
    "隴右節度使": "秦州・渭州・蘭州・河州・鄯州など隴右13州を管轄する隴右節度使。",
    "河西節度使": "涼州・甘州・肅州・沙州・瓜州・伊州・西州・庭州の河西回廊8州を管轄する河西節度使。",
}

ZHEN_PALETTE = [
    "#b5452f", "#c06a2e", "#b08a2e", "#7c8a34", "#4f8a4f", "#2f8273", "#2e7590", "#3c6393",
    "#5e5896", "#7b4f8e", "#9b477e", "#a64b5f", "#8a5a2b", "#5f7d3a", "#3a7c6a", "#4a6d99",
    "#7a5aa0", "#b0503f", "#9a7d2c", "#4c8a5e", "#2e6d86", "#6b5b95", "#a04b6e", "#7d6a3a",
]

def zhen_type(name):
    if "觀察使" in name:
        return "觀察使"
    if "經略使" in name:
        return "經略使"
    if "都護府" in name:
        return "都護府"
    if "防禦使" in name:
        return "防禦使"
    if "京兆府" in name:
        return "京畿"
    if "河南府" in name:
        return "都畿"
    return "節度使"

def zhen_short(name):
    n = name
    for suf in ("節度使", "觀察使", "經略使", "都防禦使", "都護府"):
        if n.endswith(suf):
            n = n[:-len(suf)]
    n = n.replace("河陽三城懷州", "河陽三城").replace("（上都）", "").replace("（東都）", "")
    return n

# ------------------------------------------------------------------ 州府本体の構築
print("building prefectures...")
pref_by_name = {}
pref_records = []
pref_rings_by_name = {}

for s in states:
    name = s["name"]
    zhen_name = "西川節度使" if s["zhen"] == "四川節度使" else s["zhen"]
    dao_id = s["dao_id"]
    song_name = ALIAS.get(name, name)
    song_p = None if name in FORCE_UNMATCHED else song_prefs.get(song_name)
    song_obj = None
    coord = None
    coord_source = None
    rings = []
    if song_p is not None:
        coord = song_p.get("coord")
        coord_source = song_p.get("coord_source") or "太平寰宇記・CHGIS基準点"
        rings = song_p.get("rings") or []
        song_obj = {
            "name": song_p["name"],
            "dao_id": song_p["dao_id"],
            "dao": song_p["dao"],
            "coord": song_p.get("coord"),
            "zhu": song_p.get("song_zhu_households"),
            "ke": song_p.get("song_ke_households"),
            "total": song_p.get("song_total_households"),
            "tang": song_p.get("tang_households"),
            "seat": song_p.get("seat"),
            "jun_name": song_p.get("jun_name"),
            "vol": song_p.get("vol"),
            "county_count": len(song_p.get("county_names") or []),
        }
    if coord is None:
        mc = MANUAL_COORDS.get(name)
        if mc:
            coord = mc
            coord_source = "歴史地理からの推定（宋側データ欠損）"
        else:
            # fallback: 道の中心 + ハッシュ散らし
            d = next(x for x in DAO_DEFS if x[0] == dao_id)
            h = stable_hash(name)
            ang = (h % 360) * math.pi / 180
            rad = 0.6 + (h % 100) / 160.0
            coord = [round(d[6][0] + math.cos(ang) * rad, 3), round(d[6][1] + math.sin(ang) * rad * 0.8, 3)]
            coord_source = "道中心からの概略推定"
    if not rings:
        key = MANUAL_POLY_KEYS.get(name)
        if key and key in ref.get("prefPolys", {}):
            rings = shape_to_rings(ref["prefPolys"][key])
        if not rings and name in MANUAL_COORDS:
            rings = [make_circle_ring(coord[0], coord[1], 0.26, 8)]
        elif not rings:
            # reference prefPolys から簡体字名で探す
            simp = "".join(ref.get("charT2S", {}).get(ch, ch) for ch in name)
            for k in (simp, simp.rstrip("州府軍監"), simp.rstrip("州府軍監") + "州", simp.rstrip("州府軍監") + "府"):
                if k in ref.get("prefPolys", {}):
                    rings = shape_to_rings(ref["prefPolys"][k])
                    if rings:
                        break
        if not rings:
            rings = [make_circle_ring(coord[0], coord[1], 0.28, 8)]

    # 管轄県（県オブジェクトから郭下を抽出して治所を推定）
    cty_objs = [c for c in counties_raw if c["state"] == name]
    guoxia = [c["bare_name"] for c in cty_objs if c.get("direction") == "郭下"]
    if not guoxia and cty_objs:
        guoxia = [cty_objs[0]["bare_name"]]
    pref = {
        "id": s["id"],
        "name": name,
        "short": re.sub(r"(都護府|節度使|觀察使)$", "", name),
        "dao_id": dao_id,
        "dao": DAO_NAME.get(dao_id, s["dao"]),
        "zhen": zhen_name,
        "vol": s["vol"],
        "vol_num": s["vol_num"],
        "seat": "・".join(guoxia[:2]),
        "kaiyuan_hu": s.get("kaiyuan_hu"),
        "yuanhe_hu": s.get("yuanhe_hu"),
        "kaiyuan_xiang": s.get("kaiyuan_xiang"),
        "yuanhe_xiang": s.get("yuanhe_xiang"),
        "east_west_li": s.get("east_west_li"),
        "north_south_li": s.get("north_south_li"),
        "gongfu": s.get("gongfu") or "",
        "intro": (s.get("intro") or "").strip("　 \n，,"),
        "intro_ja": (INTRO_JA["prefectures"].get(name) or "").strip(),
        "badao": s.get("badao") or [],
        "county_names": s.get("county_names") or [],
        "coord": [round(coord[0], 4), round(coord[1], 4)],
        "coord_source": coord_source,
        "coord_estimated": ("推定" in (coord_source or "")),
        "rings": rings,
        "song": song_obj,
    }
    pref_records.append(pref)
    pref_by_name[name] = pref

# 州府名・別名の解決テーブル（自己ループ禁止・自然地物誤マッチ排除）
NATURAL_EXACT = {
    "海", "大海", "黃河", "江", "河", "淮", "漢", "渭", "洛", "汾", "濟",
    "湖", "山", "嶺", "關", "津", "塞", "磧", "沙磧", "青海", "西海", "南海", "東海", "北海",
}

def resolve_pref_name(t: str, source_name: str | None = None):
    if not t:
        return None
    t0 = re.sub(r"[（(].*?[）)]", "", t).strip(" 　，,。")
    # 廢州・旧州（例「廢宥州」）は現行治所への辺とみなさない
    if t0.startswith("廢"):
        return None
    # 末尾の経路修飾語を剥がす
    t1 = re.sub(r"(?:水陸路?相兼|沿溯相兼|水路|陸路|山路|私路|大路|約).*$", "", t0).strip(" 　，,。")
    if not t1:
        t1 = t0
    # 都城・特殊別名
    for k, v in (
        ("上都", "京兆府"), ("京師", "京兆府"), ("西京", "京兆府"), ("長安", "京兆府"),
        ("東都", "河南府"), ("東京", "河南府"), ("洛陽", "河南府"),
        ("北庭都護府", "庭州"), ("單于都護府", "單于大都護府"), ("太原", "太原府"),
    ):
        if k in t1:
            return None if (source_name and v == source_name) else v
    t2 = re.sub(r"(等州|州界|府界|縣界|界|山|路|關|津|城|鎮|軍|監)$", "", t1).strip(" 　，,。")
    if t1 in NATURAL_EXACT or t2 in NATURAL_EXACT:
        return None
    if t2 in pref_by_name:
        return None if (source_name and t2 == source_name) else t2
    # 1文字地名に機械的に「州/府」を付けず誤解決を防ぐ
    for suffix in ("", "州", "府", "都護府"):
        cand = t2 + suffix
        if cand in pref_by_name and (len(t2) >= 2 or suffix == ""):
            return None if (source_name and cand == source_name) else cand
    # 明示的な州府名（X州・X府・X都護府）が t1 内に含まれる場合、最も先頭寄りで最長一致を採用
    found = []
    for name in pref_by_name:
        if len(name) < 2:
            continue
        idx = t1.find(name)
        if idx >= 0:
            if idx > 0 and t1[idx - 1] in "廢故":
                continue
            found.append((idx, -len(name), name))
    if found:
        found.sort()
        cand = found[0][2]
        return None if (source_name and cand == source_name) else cand
    return None


def classify_edge_type(raw: str, target_raw: str) -> str:
    tr = target_raw or ""
    if any(k in tr for k in ("上都", "東都", "京師", "西京", "東京", "長安", "洛陽")):
        return "都城"
    if re.search(r"(界|縣|山|河|江|海|水|川|關|津|渡|鎮|軍|城|口|嶺|溪|澤|湖|原|谷|驛|廢|國|土|夷|蠻|蕃|戎|韶)", tr) or "界" in (raw or ""):
        return "境界・県・地物"
    return "治所間"

# ------------------------------------------------------------------ 県
print("building counties...")
song_counties_by_pref = defaultdict(dict)
song_counties_global = defaultdict(list)
for c in song["counties"]:
    bn = c["name"].replace("縣", "")
    song_counties_by_pref[c["prefecture"]][bn] = c
    song_counties_global[bn].append(c)

county_records = []
for i, c in enumerate(counties_raw):
    pref = pref_by_name.get(c["state"])
    if not pref:
        continue
    song_p = pref["song"]
    coord = None
    coord_source = None
    if song_p:
        sc = song_counties_by_pref.get(song_p["name"], {}).get(c["bare_name"])
        if sc:
            coord = sc["coord"]
            coord_source = "太平寰宇記・県治座標"
        else:
            g = song_counties_global.get(c["bare_name"], [])
            if len(g) == 1 and g[0].get("coord"):
                gc = g[0]["coord"]
                if math.hypot(gc[0] - pref["coord"][0], gc[1] - pref["coord"][1]) < 2.2:
                    coord = gc
                    coord_source = "太平寰宇記・同名県治座標"
    if coord is None:
        h = stable_hash(c["name"] + c["state"])
        ang = (h % 360) * math.pi / 180
        siblings = [x for x in counties_raw if x["state"] == c["state"]]
        j = siblings.index(c)
        n = max(1, len(siblings))
        rad = 0.10 + 0.24 * ((j + 0.5) / n) ** 0.72
        lon = pref["coord"][0] + math.cos(ang) * rad / max(0.45, math.cos(math.radians(pref["coord"][1])))
        lat = pref["coord"][1] + math.sin(ang) * rad
        coord = [round(lon, 4), round(lat, 4)]
        coord_source = "州治周辺への配置（座標推定）"
    county_records.append({
        "id": c["id"],
        "name": c["name"],
        "bare": c["bare_name"],
        "prefecture": c["state"],
        "zhen": pref["zhen"],
        "dao_id": pref["dao_id"],
        "vol": c["vol"],
        "rank": c.get("rank"),
        "direction": c.get("direction") or "",
        "distance_li": c.get("distance_li"),
        "intro": (c.get("intro") or "").strip("　 \n，,"),
        "intro_ja": (INTRO_JA["counties"].get(f"{c['state']}|{c['name']}") or "").strip(),
        "coord": [round(coord[0], 4), round(coord[1], 4)],
        "coord_source": coord_source,
        "coord_estimated": ("推定" in (coord_source or "")),
        "landmark_count": c.get("landmark_count", 0),
    })
county_by_name = defaultdict(list)
for c in county_records:
    county_by_name[(c["prefecture"], c["name"])].append(c)
    county_by_name[(c["prefecture"], c["bare"])].append(c)

# ------------------------------------------------------------------ 古跡の座標付与
print("building landmarks...")
DIR_AZ = {"北": 0, "東北": 45, "東": 90, "東南": 135, "南": 180, "西南": 225, "西": 270, "西北": 315,
          "正北": 0, "正東": 90, "正南": 180, "正西": 270,
          "東北微東": 55, "東北微北": 35, "東南微東": 125, "東南微南": 145,
          "西北微西": 305, "西北微北": 325, "西南微西": 235, "西南微南": 215}

def landmark_offset(desc, key):
    m = re.search(r"(?:在|去|於|即)(?:縣|州|府|郡|郭|城)?[^。，]{0,16}?(東北微東|東北微北|東南微東|東南微南|西北微西|西北微北|西南微西|西南微南|東北|東南|西北|西南|正東|正西|正南|正北|東|西|南|北)(?:方)?[^。，]{0,10}?([0-9零〇一二三四五六七八九十百千萬两兩]+)里", desc)
    if not m:
        return "", None, None
    d = m.group(1)
    li = cn2int(m.group(2))
    if li is None:
        return d, None, None
    li = min(li, 160)
    az = DIR_AZ.get(d)
    if az is None:
        for k, v in DIR_AZ.items():
            if k in d:
                az = v; break
    if az is None:
        return d, li, None
    km = li * TANG_LI_KM
    return d, li, (az, km)

landmark_records = []
for i, lm in enumerate(landmarks_raw):
    cnty = None
    for key in ((lm["state"], lm["county"]), (lm["state"], lm["county"].replace("縣", ""))):
        arr = county_by_name.get(key)
        if arr:
            cnty = arr[0]; break
    if cnty is None:
        # 県が見つからない場合は州治を基準
        pref = pref_by_name.get(lm["state"])
        base = pref["coord"] if pref else [110.0, 30.0]
    else:
        base = cnty["coord"]
    desc = lm.get("desc") or ""
    d, li, info = landmark_offset(desc, lm["name"])
    if info is not None:
        az, km = info
        rad = math.radians(az)
        lat = base[1] + (km * math.cos(rad)) / 111.32
        lon = base[0] + (km * math.sin(rad)) / (111.32 * max(0.35, math.cos(math.radians(base[1]))))
    else:
        h = stable_hash(lm["name"] + lm["county"] + lm["state"])
        ang = ((h % 360) + i * 37) * math.pi / 180
        r = 0.018 + (h % 100) / 1300.0
        lon = base[0] + math.cos(ang) * r / max(0.4, math.cos(math.radians(base[1])))
        lat = base[1] + math.sin(ang) * r
    landmark_records.append([
        lm["name"], lm["category"], lm["county"], lm["state"], lm["dao_id"], lm["vol"],
        d, li, round(lon, 4), round(lat, 4), desc,
        (LANDMARKS_JA.get(landmark_ja_key(lm)) or "").strip(),
    ])

# ------------------------------------------------------------------ 八到エッジ
print("building edges...")
edge_records = []
for pref in pref_records:
    sc = pref["coord"]
    for b in pref["badao"]:
        target_raw = b.get("target") or ""
        raw_text = b.get("raw") or ""
        target_name = resolve_pref_name(target_raw, pref["name"])
        tp = pref_by_name.get(target_name) if target_name else None
        tcoord = tp["coord"] if tp else None
        geo = expected = tort = None
        if tcoord:
            geo = round(haversine(sc[0], sc[1], tcoord[0], tcoord[1]), 1)
            if b.get("distance_li"):
                expected = round(b["distance_li"] * TANG_LI_KM, 1)
                tort = round(expected / geo, 3) if geo > 0 else None
        edge_records.append({
            "source": pref["name"],
            "target": target_name or target_raw,
            "target_raw": target_raw,
            "target_detail": target_raw,
            "direction": b.get("direction") or "",
            "distance_li": b.get("distance_li"),
            "raw": raw_text,
            "dao_id": pref["dao_id"],
            "vol": pref["vol"],
            "edge_type": classify_edge_type(raw_text, target_raw),
            "resolved": bool(tp),
            "source_coord": sc,
            "target_coord": tcoord,
            "geodesic_km": geo,
            "expected_km": expected,
            "tortuosity": tort,
        })

# ------------------------------------------------------------------ 節度使・觀察使（鎮）集約
print("building zhen...")
zhen_groups = defaultdict(list)
for p in pref_records:
    zhen_groups[p["zhen"]].append(p)

zhen_records = []
for zi, (zname, plist) in enumerate(zhen_groups.items()):
    dao_ids = []
    for p in plist:
        if p["dao_id"] not in dao_ids:
            dao_ids.append(p["dao_id"])
    # ハル（凸包）を全州府ポリゴン頂点から計算
    pts = []
    for p in plist:
        for ring in p["rings"]:
            for x, y in ring:
                pts.append((x, y))
        pts.append((p["coord"][0], p["coord"][1]))
    hull = convex_hull(pts) if len(pts) >= 3 else [[p["coord"][0], p["coord"][1]] for p in plist]
    hull = expand_ring(hull, 1.06)
    ax = sum(p["coord"][0] for p in plist) / len(plist)
    ay = sum(p["coord"][1] for p in plist) / len(plist)
    zhen_records.append({
        "id": "zhen_" + hashlib.md5(zname.encode("utf-8")).hexdigest()[:8],
        "name": zname,
        "short": zhen_short(zname),
        "type": zhen_type(zname),
        "dao_ids": dao_ids,
        "states": [p["name"] for p in plist],
        "anchor": [round(ax, 3), round(ay, 3)],
        "hull": hull,
        "geometry_note": GEOMETRY_NOTE,
        "tint": ZHEN_PALETTE[zi % len(ZHEN_PALETTE)],
        "desc": ZHEN_DESC.get(zname, f"{zname}が管轄する州府。"),
        "kaiyuan_hu": sum(p["kaiyuan_hu"] or 0 for p in plist) or None,
        "yuanhe_hu": sum(p["yuanhe_hu"] or 0 for p in plist) or None,
        "song_hu": sum((p["song"] or {}).get("total") or 0 for p in plist) or None,
        "matched_song_count": sum(1 for p in plist if p.get("song")),
    })
for p in pref_records:
    z = next(z for z in zhen_records if z["name"] == p["zhen"])
    p["zhen_id"] = z["id"]

# ------------------------------------------------------------------ 道（唐十道）集約
print("building daos...")
dao_records = []
for idx, d in enumerate(DAO_DEFS):
    (did, name, short, vols, capital, tint, anchor, desc, region_titles, song_ids) = d
    if did == "longyou":
        rings = list(song_dao_by_id.get("longyou", {}).get("rings") or [])
    else:
        rings = region_rings(region_titles)
    plist = [p for p in pref_records if p["dao_id"] == did]
    clist = [c for c in county_records if c["dao_id"] == did]
    vm = DAO_VOL_META[did]
    dao_records.append({
        "id": did,
        "name": name,
        "short": short,
        "vols": vols,
        "extant_vol_count": vm["extant_vol_count"],
        "missing_vols": vm["missing_vols"],
        "missing_note": vm["missing_note"],
        "is_missing_dao": vm["is_missing_dao"],
        "capital": capital,
        "tint": tint,
        "desc": desc,
        "anchor": anchor,
        "rings": rings,
        "geometry_note": GEOMETRY_NOTE,
        "song_dao_ids": song_ids,
        "prefecture_count": len(plist),
        "county_count": len(clist),
        "listed_county_count": sum(len(p["county_names"]) for p in plist),
        "zhen_count": len([z for z in zhen_records if did in z["dao_ids"]]),
        "kaiyuan_hu": sum(p["kaiyuan_hu"] or 0 for p in plist) or None,
        "yuanhe_hu": sum(p["yuanhe_hu"] or 0 for p in plist) or None,
        "song_hu": sum((p["song"] or {}).get("total") or 0 for p in plist) or None,
        "matched_song_count": sum(1 for p in plist if p.get("song")),
    })

# ------------------------------------------------------------------ 宋側データ（比較用）
song_daos_compact = []
for d in song["daos"]:
    if d["id"] == "siyi":
        continue
    song_daos_compact.append({
        "id": d["id"], "name": d["name"], "vols": d.get("vols"), "capital": d.get("capital"),
        "tint": d.get("tint"), "desc": d.get("desc"), "anchor": d.get("anchor"),
        "rings": d.get("rings") or [],
        "prefecture_count": d.get("prefecture_count"),
        "tang_households": d.get("tang_households"),
        "song_total_households": d.get("song_total_households"),
        "song_zhu_households": d.get("song_zhu_households"),
        "song_ke_households": d.get("song_ke_households"),
        "tang_dao_id": (DAO_DEFS_BY_SONG.get(d["id"]) if False else None),
    })

SONG_DAO_TO_TANG = {
    "henan": "henan", "guanxi": "guannei", "hedong": "hedong", "hebei": "hebei",
    "jiannan_w": "jiannan", "jiannan_e": "jiannan", "jiangnan_e": "jiangnan",
    "jiangnan_w": "jiangnan", "huainan": "huainan", "shannan_w": "shannan",
    "shannan_e": "shannan", "longyou": "longyou", "lingnan": "lingnan",
}
for sd in song_daos_compact:
    sd["tang_dao_id"] = SONG_DAO_TO_TANG.get(sd["id"])

song_prefs_compact = []
for p in song_pref_list:
    song_prefs_compact.append({
        "name": p["name"], "dao_id": p["dao_id"], "dao": p["dao"], "coord": p.get("coord"),
        "rings": p.get("rings") or [],
        "zhu": p.get("song_zhu_households"), "ke": p.get("song_ke_households"),
        "total": p.get("song_total_households"), "tang": p.get("tang_households"),
        "seat": p.get("seat"), "jun_name": p.get("jun_name"), "vol": p.get("vol"),
    })

song_edges_compact = []
for e in song["edges"]:
    if not (e.get("source_coord") and e.get("target_coord")):
        continue
    song_edges_compact.append([
        e.get("source"), e.get("target"), e.get("direction") or "", e.get("distance_li"),
        e.get("source_coord"), e.get("target_coord"), e.get("geodesic_km"),
        e.get("tortuosity"), e.get("dao"),
    ])

# ------------------------------------------------------------------ メタ情報
print("computing meta...")
total_kaiyuan = sum(p["kaiyuan_hu"] or 0 for p in pref_records)
total_yuanhe = sum(p["yuanhe_hu"] or 0 for p in pref_records)
kaiyuan_recorded = sum(1 for p in pref_records if p["kaiyuan_hu"] is not None)
yuanhe_recorded = sum(1 for p in pref_records if p["yuanhe_hu"] is not None)
matched = [p for p in pref_records if p.get("song")]
total_song_matched = sum((p["song"].get("total") or 0) for p in matched)
total_song_tang_matched = sum((p["song"].get("tang") or 0) for p in matched)
total_song_zhu = sum((p["song"].get("zhu") or 0) for p in matched)
total_song_ke = sum((p["song"].get("ke") or 0) for p in matched)
total_song_all = sum((p.get("song_total_households") or 0) for p in song_pref_list)

listed_county_count = sum(len(p["county_names"]) for p in pref_records)
county_actual_by_pref = Counter(c["prefecture"] for c in county_records)
unmapped_county_breakdown = {
    p["name"]: len(p["county_names"]) - county_actual_by_pref.get(p["name"], 0)
    for p in pref_records
    if len(p["county_names"]) != county_actual_by_pref.get(p["name"], 0)
}
pref_estimated_count = sum(1 for p in pref_records if p.get("coord_estimated"))
county_estimated_count = sum(1 for c in county_records if c.get("coord_estimated"))
resolved_edges = [e for e in edge_records if e["resolved"]]
self_loop_count = sum(1 for e in resolved_edges if e["source"] == e["target"])
edge_type_counts = dict(Counter(e["edge_type"] for e in edge_records))
tort_lt05 = [e for e in resolved_edges if e.get("tortuosity") is not None and e["tortuosity"] < 0.5]
tort_gt20 = [e for e in resolved_edges if e.get("tortuosity") is not None and e["tortuosity"] > 2.0]
song_calibrated_km_per_li = (song.get("meta") or {}).get("calibrated_km_per_li", 0.3559)

meta = {
    "title": "元和郡県図志 · 唐・元和八年天下輿図",
    "author": "唐・李吉甫 撰（全四十巻・現存三十四巻）",
    "year": "元和八年（813）",
    "total_vol_count": 40,
    "extant_vol_count": 34,
    "missing_vol_count": 6,
    "missing_vols": ["卷19", "卷20", "卷23", "卷24", "卷35", "卷36"],
    "calibrated_km_per_li": TANG_LI_KM,
    "song_calibrated_km_per_li": song_calibrated_km_per_li,
    "song_data_version": f"2026-12-28確定版（{len(song_prefs_compact)}州府軍監・{len(song_edges_compact)}辺・皇朝総戸数{total_song_all:,}）",
    "prefecture_count": len(pref_records),
    "pref_intro_count": sum(1 for p in pref_records if p.get("intro")),
    "pref_intro_ja_count": sum(1 for p in pref_records if p.get("intro_ja")),
    "pref_chgis_count": len(pref_records) - pref_estimated_count,
    "pref_estimated_count": pref_estimated_count,
    "county_count": len(county_records),
    "listed_county_count": listed_county_count,
    "unmapped_county_diff": listed_county_count - len(county_records),
    "unmapped_county_breakdown": unmapped_county_breakdown,
    "county_intro_ja_count": sum(1 for c in county_records if c.get("intro_ja")),
    "county_chgis_count": len(county_records) - county_estimated_count,
    "county_estimated_count": county_estimated_count,
    "landmark_count": len(landmark_records),
    "landmark_ja_count": sum(1 for l in landmark_records if l[11]),
    "edge_count": len(edge_records),
    "resolved_edge_count": len(resolved_edges),
    "unresolved_edge_count": len(edge_records) - len(resolved_edges),
    "self_loop_count": self_loop_count,
    "edge_type_counts": edge_type_counts,
    "tortuosity_lt05_count": len(tort_lt05),
    "tortuosity_gt20_count": len(tort_gt20),
    "zhen_count": len(zhen_records),
    "dao_count": len(dao_records),
    "matched_song_count": len(matched),
    "unmatched_song_count": len(pref_records) - len(matched),
    "kaiyuan_total": total_kaiyuan,
    "kaiyuan_recorded_count": kaiyuan_recorded,
    "kaiyuan_missing_count": len(pref_records) - kaiyuan_recorded,
    "yuanhe_total": total_yuanhe,
    "yuanhe_recorded_count": yuanhe_recorded,
    "yuanhe_missing_count": len(pref_records) - yuanhe_recorded,
    "song_matched_total": total_song_matched,
    "song_matched_zhu": total_song_zhu,
    "song_matched_ke": total_song_ke,
    "song_matched_tang": total_song_tang_matched,
    "song_all_prefecture_households": total_song_all,
    "song_dao_count": len(song_daos_compact),
    "song_prefecture_count": len(song_prefs_compact),
    "song_edge_count": len(song_edges_compact),
    "geometry_note": GEOMETRY_NOTE,
    "source_url": "https://zh.wikisource.org/wiki/元和郡縣圖志",
    "notes": "唐・元和八年（813）李吉甫撰。Wikisource四庫全書本の現存34巻（巻19・20・23・24・35・36全闕、巻18半欠・巻25二頁欠）を底本とし、太平寰宇記（北宋・2026-12-28確定版404州府軍監・2,773辺・皇朝総戸数6,544,528）と突合した。底本の異体字（礠→磁・滬→瀘・鬆→松）と潞州開元戸「六元四千二百七十六」の「元」→「萬」は通行字・文脈により校正した。",
}

# ------------------------------------------------------------------ JSバンドル
bundle = {
    "meta": meta,
    "daos": dao_records,
    "zhen": zhen_records,
    "prefectures": pref_records,
    "edges": edge_records,
    "counties": county_records,
    "landmarks": landmark_records,
    "song_daos": song_daos_compact,
    "song_prefs": song_prefs_compact,
    "song_edges": song_edges_compact,
    "song_to_tang_dao": SONG_DAO_TO_TANG,
}
bundle_path = JS / "yuanhe_atlas_data.js"
bundle_path.write_text("window.YUANHE_ATLAS_DATA = " + json.dumps(bundle, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")
print("JS bundle bytes:", bundle_path.stat().st_size)

# ------------------------------------------------------------------ JSON / CSV
(DATA / "yuanhe_prefectures.json").write_text(json.dumps(pref_records, ensure_ascii=False, indent=1), encoding="utf-8")
(DATA / "yuanhe_counties_enriched.json").write_text(json.dumps(county_records, ensure_ascii=False, indent=1), encoding="utf-8")
(DATA / "yuanhe_daos.json").write_text(json.dumps(dao_records, ensure_ascii=False, indent=1), encoding="utf-8")
(DATA / "yuanhe_zhen.json").write_text(json.dumps(zhen_records, ensure_ascii=False, indent=1), encoding="utf-8")
(DATA / "yuanhe_edges.json").write_text(json.dumps(edge_records, ensure_ascii=False, indent=1), encoding="utf-8")
(DATA / "yuanhe_landmarks_enriched.json").write_text(json.dumps(landmark_records, ensure_ascii=False, indent=1), encoding="utf-8")
(DATA / "yuanhe_song_compare.json").write_text(json.dumps({
    "song_daos": song_daos_compact, "song_prefs": song_prefs_compact, "song_to_tang_dao": SONG_DAO_TO_TANG,
}, ensure_ascii=False, indent=1), encoding="utf-8")

def write_csv(path, rows, fields):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)

write_csv(DATA / "yuanhe_prefectures.csv", [
    {**{k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v) for k, v in p.items()},
     **{("song_" + k): (json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v) for k, v in (p.get("song") or {}).items()}}
    for p in pref_records
], ["id", "name", "dao", "dao_id", "zhen", "vol", "seat", "kaiyuan_hu", "yuanhe_hu", "kaiyuan_xiang", "yuanhe_xiang",
    "east_west_li", "north_south_li", "county_names", "coord", "coord_source", "coord_estimated",
    "song_name", "song_dao", "song_total", "song_zhu", "song_ke", "song_tang"])
write_csv(DATA / "yuanhe_counties.csv", county_records,
          ["id", "name", "bare", "prefecture", "zhen", "dao_id", "vol", "rank", "direction", "distance_li", "intro", "intro_ja", "coord", "coord_source", "coord_estimated", "landmark_count"])
write_csv(DATA / "yuanhe_daos.json.csv", [], []) if False else None
write_csv(DATA / "yuanhe_distance_network.csv", [
    {**{k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v) for k, v in e.items()}}
    for e in edge_records
], ["source", "target", "target_raw", "direction", "distance_li", "raw", "dao_id", "vol", "edge_type", "resolved",
    "source_coord", "target_coord", "geodesic_km", "expected_km", "tortuosity"])
write_csv(DATA / "yuanhe_landmarks.csv", [
    {"name": l[0], "category": l[1], "county": l[2], "prefecture": l[3], "dao_id": l[4], "vol": l[5],
     "direction": l[6], "distance_li": l[7], "lng": l[8], "lat": l[9], "desc": l[10], "desc_ja": l[11]}
    for l in landmark_records
], ["name", "category", "county", "prefecture", "dao_id", "vol", "direction", "distance_li", "lng", "lat", "desc", "desc_ja"])

# ------------------------------------------------------------------ GeoJSON
print("writing geojson...")
def fc(features):
    return {"type": "FeatureCollection", "name": "yuanhe", "features": features}

def feat(geom, props):
    return {"type": "Feature", "properties": props, "geometry": geom}

def poly_geom(rings):
    # 最初のリングを外環、以降を内環とみなす（簡易）
    if not rings:
        return None
    return {"type": "Polygon", "coordinates": rings}

# Tang daos
features = []
for d in dao_records:
    if not d["rings"]:
        continue
    features.append(feat({"type": "MultiPolygon", "coordinates": [[r] for r in d["rings"]]}, {
        "id": d["id"], "name": d["name"], "vols": d["vols"], "capital": d["capital"],
        "extant_vol_count": d["extant_vol_count"], "missing_vols": d["missing_vols"],
        "is_missing_dao": d["is_missing_dao"], "geometry_note": GEOMETRY_NOTE,
        "prefecture_count": d["prefecture_count"], "county_count": d["county_count"],
        "listed_county_count": d["listed_county_count"], "kaiyuan_hu": d["kaiyuan_hu"],
        "yuanhe_hu": d["yuanhe_hu"], "song_hu": d["song_hu"], "tint": d["tint"],
    }))
(GEO / "dao_regions.geojson").write_text(json.dumps(fc(features), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

# Tang prefectures
features = []
for p in pref_records:
    rings = p["rings"]
    if not rings:
        continue
    features.append(feat({"type": "MultiPolygon", "coordinates": [[r] for r in rings]}, {
        "id": p["id"], "name": p["name"], "dao": p["dao"], "dao_id": p["dao_id"], "zhen": p["zhen"],
        "vol": p["vol"], "seat": p["seat"], "kaiyuan_hu": p["kaiyuan_hu"], "yuanhe_hu": p["yuanhe_hu"],
        "east_west_li": p["east_west_li"], "north_south_li": p["north_south_li"],
        "coord_source": p["coord_source"], "coord_estimated": p["coord_estimated"], "geometry_note": GEOMETRY_NOTE,
        "song_name": (p["song"] or {}).get("name"), "song_dao": (p["song"] or {}).get("dao"),
        "song_total": (p["song"] or {}).get("total"), "song_zhu": (p["song"] or {}).get("zhu"),
        "song_ke": (p["song"] or {}).get("ke"), "coord": p["coord"],
    }))
(GEO / "prefectures.geojson").write_text(json.dumps(fc(features), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

# Zhen hulls
features = []
for z in zhen_records:
    if not z["hull"]:
        continue
    ring = z["hull"]
    if ring[0] != ring[-1]:
        ring = ring + [ring[0]]
    features.append(feat({"type": "Polygon", "coordinates": [ring]}, {
        "id": z["id"], "name": z["name"], "short": z["short"], "type": z["type"],
        "dao_ids": z["dao_ids"], "states": z["states"], "states_count": len(z["states"]),
        "kaiyuan_hu": z["kaiyuan_hu"], "yuanhe_hu": z["yuanhe_hu"], "song_hu": z["song_hu"],
        "geometry_note": GEOMETRY_NOTE, "tint": z["tint"],
    }))
(GEO / "zhen_regions.geojson").write_text(json.dumps(fc(features), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

# Counties
features = []
for c in county_records:
    features.append(feat({"type": "Point", "coordinates": c["coord"]}, {
        "id": c["id"], "name": c["name"], "prefecture": c["prefecture"], "dao_id": c["dao_id"],
        "vol": c["vol"], "rank": c["rank"], "direction": c["direction"], "distance_li": c["distance_li"],
        "coord_source": c["coord_source"], "coord_estimated": c["coord_estimated"],
    }))
(GEO / "counties.geojson").write_text(json.dumps(fc(features), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

# Landmarks
features = []
for l in landmark_records:
    features.append(feat({"type": "Point", "coordinates": [l[8], l[9]]}, {
        "name": l[0], "category": l[1], "county": l[2], "prefecture": l[3], "dao_id": l[4],
        "vol": l[5], "direction": l[6], "distance_li": l[7], "desc": l[10], "desc_ja": l[11],
    }))
(GEO / "landmarks.geojson").write_text(json.dumps(fc(features), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

# Distance network
features = []
for e in edge_records:
    if not e["target_coord"]:
        continue
    features.append(feat({"type": "LineString", "coordinates": [e["source_coord"], e["target_coord"]]}, {
        "source": e["source"], "target": e["target"], "direction": e["direction"],
        "distance_li": e["distance_li"], "geodesic_km": e["geodesic_km"],
        "expected_km": e["expected_km"], "tortuosity": e["tortuosity"],
        "edge_type": e["edge_type"], "vol": e["vol"],
    }))
(GEO / "distance_network.geojson").write_text(json.dumps(fc(features), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

# Song daos
features = []
for d in song_daos_compact:
    if not d["rings"]:
        continue
    features.append(feat({"type": "MultiPolygon", "coordinates": [[r] for r in d["rings"]]}, {
        "id": d["id"], "name": d["name"], "vols": d["vols"], "capital": d["capital"],
        "prefecture_count": d["prefecture_count"], "tang_households": d["tang_households"],
        "song_total_households": d["song_total_households"], "tint": d["tint"],
        "tang_dao_id": d["tang_dao_id"],
    }))
(GEO / "song_daos.geojson").write_text(json.dumps(fc(features), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

# Song prefectures
features = []
for p in song_prefs_compact:
    if not p["rings"]:
        continue
    features.append(feat({"type": "MultiPolygon", "coordinates": [[r] for r in p["rings"]]}, {
        "name": p["name"], "dao_id": p["dao_id"], "dao": p["dao"], "coord": p["coord"],
        "seat": p["seat"], "jun_name": p["jun_name"], "vol": p["vol"],
        "song_total": p["total"], "song_zhu": p["zhu"], "song_ke": p["ke"], "tang": p["tang"],
    }))
(GEO / "song_prefectures.geojson").write_text(json.dumps(fc(features), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

# ------------------------------------------------------------------ 監査レポート
audit = []
audit.append(f"states={len(pref_records)} counties={len(county_records)} listed_counties={listed_county_count} diff={listed_county_count-len(county_records)} {unmapped_county_breakdown}")
audit.append(f"landmarks={len(landmark_records)} landmarks_ja={meta['landmark_ja_count']} pref_intro={meta['pref_intro_count']} pref_intro_ja={meta['pref_intro_ja_count']}")
audit.append(f"edges={len(edge_records)} resolved={len(resolved_edges)} unresolved={meta['unresolved_edge_count']} self_loops={self_loop_count} types={edge_type_counts}")
audit.append(f"tortuosity_lt05={len(tort_lt05)} tortuosity_gt20={len(tort_gt20)} total_outliers={len(tort_lt05)+len(tort_gt20)}")
audit.append(f"daos={len(dao_records)} zhen={len(zhen_records)} matched_song={len(matched)} unmatched_song={len(pref_records)-len(matched)}")
audit.append(f"song_data={meta['song_data_version']} song_calibrated_km_per_li={song_calibrated_km_per_li}")
audit.append(f"households kaiyuan={total_kaiyuan} (rec={kaiyuan_recorded}/miss={meta['kaiyuan_missing_count']}) yuanhe={total_yuanhe} (rec={yuanhe_recorded}/miss={meta['yuanhe_missing_count']}) song_matched={total_song_matched} (zhu={total_song_zhu} ke={total_song_ke}) song_matched_tang={total_song_tang_matched}")
audit.append("unmatched_song: " + " ".join(p["name"] for p in pref_records if not p.get("song")))
audit.append("pref_coord_source: " + str(Counter(p["coord_source"] for p in pref_records)))
audit.append("county_match: " + str(Counter(c["coord_source"] for c in county_records)))
audit.append("zhen: " + " | ".join(f"{z['name']}({len(z['states'])})" for z in zhen_records))
audit.append("--- tortuosity < 0.5 (" + str(len(tort_lt05)) + ") ---")
for e in sorted(tort_lt05, key=lambda x: x["tortuosity"]):
    audit.append(f"  {e['vol']} {e['source']}->{e['target']} [{e['edge_type']}] li={e['distance_li']} geo={e['geodesic_km']}km tort={e['tortuosity']} | {e['raw']}")
audit.append("--- tortuosity > 2.0 (" + str(len(tort_gt20)) + ") ---")
for e in sorted(tort_gt20, key=lambda x: -x["tortuosity"]):
    audit.append(f"  {e['vol']} {e['source']}->{e['target']} [{e['edge_type']}] li={e['distance_li']} geo={e['geodesic_km']}km tort={e['tortuosity']} | {e['raw']}")
(DATA / "_build_audit.txt").write_text("\n".join(audit), encoding="utf-8")
print("\n".join(audit[:8]))
print("done")
