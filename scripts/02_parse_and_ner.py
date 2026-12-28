#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
『元和郡縣圖志』全現存34巻 wikitext の構文解析・固有表現抽出（NER）スクリプト。
- 十道・節度使/觀察使（47鎮）・府州・縣・開元戶/元和戶・州境・八到・貢賦・山川古跡 を抽出
- 原文/卷XX.wikitext を入力、 data/yuanhe_*.json を出力
"""
from __future__ import annotations
import io, json, re, sys, glob, os, hashlib
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
RAW = BASE / "原文"
DATA = BASE / "data"
DATA.mkdir(exist_ok=True)
sys.stdout.reconfigure(encoding="utf-8")

# ---------------------------------------------------------------- 基本メタ
DAO_ORDER = ["關內道", "河南道", "河東道", "河北道", "山南道", "淮南道", "江南道", "劍南道", "嶺南道", "隴右道"]
DAO_ID = {
    "關內道": "guannei", "河南道": "henan", "河東道": "hedong", "河北道": "hebei",
    "山南道": "shannan", "淮南道": "huainan", "江南道": "jiangnan",
    "劍南道": "jiannan", "嶺南道": "lingnan", "隴右道": "longyou",
}
DAO_TINT = {
    "關內道": "#b5452f", "河南道": "#b06a2c", "河東道": "#7c5a38", "河北道": "#5c6b45",
    "山南道": "#87486d", "淮南道": "#684c7d", "江南道": "#2e5f85", "劍南道": "#3b7366",
    "嶺南道": "#4d784e", "隴右道": "#a86832",
}
DAO_DESC = {
    "關內道": "唐の首都・長安（京兆府）を擁する王畿。京兆府・鳳翔・涇原・邠寧・鄜坊・靈武・夏綏銀・振武・天德軍の各鎮を管轄。",
    "河南道": "東都・河南府（洛陽）を中心に、汴宋・鄭滑・陳許・徐泗・蔡州・淄青・陝虢の各鎮を擁する中原。",
    "河東道": "河中・河東（太原）・澤潞の各節度使を置く。太行山脈と黄河に挟まれた要衝。",
    "河北道": "河陽三城・魏博・恒冀・易定・滄景の各鎮。河北三鎮は唐代中葉以降の藩鎮体制の中核。",
    "山南道": "襄陽節度使・山南西道節度使。漢水流域から秦嶺南麓・四川盆地北縁に及ぶ。",
    "淮南道": "闕巻（卷第24）のため淮河・長江間の揚州・楚州等は本図に収録されない。",
    "江南道": "浙西・浙東・鄂岳・江西・宣歙・湖南・福建・黔州の各觀察使。長江デルタから華南・西南に至る。",
    "劍南道": "西川・東川の両節度使。成都平原を中心とする四川盆地と西南夷の境界地域。",
    "嶺南道": "嶺南（広州）・桂管・邕管・安南都護府。南嶺以南の沿海部とベトナム北部を含む。",
    "隴右道": "秦州以下の隴右諸州と河西回廊（涼州・甘州・肅州・沙州・瓜州・伊州・西州・庭州）。",
}
DAO_CENTER = {
    "關內道": (108.6, 35.2), "河南道": (115.0, 34.3), "河東道": (112.4, 37.4),
    "河北道": (115.6, 37.6), "山南道": (109.8, 32.0), "淮南道": (117.5, 32.0),
    "江南道": (116.5, 28.2), "劍南道": (104.2, 30.2), "嶺南道": (111.0, 23.2),
    "隴右道": (101.2, 37.2),
}

# 巻ごとの道・既定鎮
VOL_DAO = {
    1: "關內道", 2: "關內道", 3: "關內道", 4: "關內道",
    5: "河南道", 6: "河南道", 7: "河南道", 8: "河南道", 9: "河南道", 10: "河南道", 11: "河南道",
    12: "河東道", 13: "河東道", 14: "河東道", 15: "河東道",
    16: "河北道", 17: "河北道", 18: "河北道",
    21: "山南道", 22: "山南道",
    25: "江南道", 26: "江南道", 27: "江南道", 28: "江南道", 29: "江南道", 30: "江南道",
    31: "劍南道", 32: "劍南道", 33: "劍南道",
    34: "嶺南道", 37: "嶺南道", 38: "嶺南道",
    39: "隴右道", 40: "隴右道",
}
VOL_DEFAULT_ZHEN = {
    1: "京兆府（上都）", 2: "鳳翔節度使", 3: "涇原節度使", 4: "靈武節度使",
    5: "河南府（東都）", 6: "陝虢觀察使", 7: "汴宋節度使", 8: "鄭滑節度使", 9: "徐泗節度使",
    10: "淄青節度使", 11: "淄青節度使", 12: "河中節度使", 13: "河東節度使", 14: "河東節度使",
    15: "澤潞節度使", 16: "河陽三城懷州節度使", 17: "恒冀節度使", 18: "易定節度使",
    21: "襄陽節度使", 22: "山南西道節度使", 25: "浙西觀察使", 26: "浙東觀察使",
    27: "鄂岳觀察使", 28: "江南西道觀察使", 29: "湖南觀察使", 30: "黔州觀察使",
    31: "西川節度使", 32: "西川節度使", 33: "東川節度使", 34: "嶺南節度使",
    37: "桂管經略使", 38: "邕管經略使", 39: "隴右節度使", 40: "河西節度使",
}
# 既定の巻内鎮境界（理所以外の例外補正）
VOL_STATE_ZHEN_OVERRIDE = {
    ("卷04", "豐州"): "天德軍都防禦使",
    ("卷04", "天德軍"): "天德軍都防禦使",
    ("卷04", "受降城"): "天德軍都防禦使",
    ("卷04", "靈州"): "靈武節度使", ("卷04", "會州"): "靈武節度使", ("卷04", "鹽州"): "靈武節度使",
    ("卷04", "夏州"): "夏綏銀節度使", ("卷04", "綏州"): "夏綏銀節度使",
    ("卷04", "銀州"): "夏綏銀節度使", ("卷04", "宥州"): "夏綏銀節度使",
    ("卷04", "單于大都護府"): "振武節度使", ("卷04", "麟州"): "振武節度使", ("卷04", "勝州"): "振武節度使",
    ("卷02", "京兆下"): "京兆府（上都）", ("卷02", "京兆府"): "京兆府（上都）",
    ("卷02", "華州"): "京兆府（上都）", ("卷02", "同州"): "京兆府（上都）",
    ("卷02", "鳳翔府"): "鳳翔節度使", ("卷02", "隴州"): "鳳翔節度使",
    ("卷38", "安南"): "安南都護府", ("卷38", "愛州"): "安南都護府", ("卷38", "驩州"): "安南都護府",
    ("卷38", "峰州"): "安南都護府", ("卷38", "陸州"): "安南都護府", ("卷38", "演州"): "安南都護府",
    ("卷38", "附貢七州"): "安南都護府",
    ("卷28", "洪州"): "江南西道觀察使", ("卷28", "饒州"): "江南西道觀察使", ("卷28", "虔州"): "江南西道觀察使",
    ("卷28", "吉州"): "江南西道觀察使", ("卷28", "江州"): "江南西道觀察使", ("卷28", "袁州"): "江南西道觀察使",
    ("卷28", "信州"): "江南西道觀察使", ("卷28", "撫州"): "江南西道觀察使",
    ("卷28", "宣州"): "宣歙觀察使", ("卷28", "歙州"): "宣歙觀察使", ("卷28", "池州"): "宣歙觀察使",
    ("卷29", "潭州"): "湖南觀察使", ("卷29", "衡州"): "湖南觀察使", ("卷29", "郴州"): "湖南觀察使",
    ("卷29", "永州"): "湖南觀察使", ("卷29", "連州"): "湖南觀察使", ("卷29", "道州"): "湖南觀察使", ("卷29", "邵州"): "湖南觀察使",
    ("卷29", "福州"): "福建觀察使", ("卷29", "建州"): "福建觀察使", ("卷29", "泉州"): "福建觀察使",
    ("卷29", "漳州"): "福建觀察使", ("卷29", "汀州"): "福建觀察使",
}

ZHEN_DESC = {
    "京兆府（上都）": "唐の上都・長安を中心とする京畿。京兆府・華州・同州を管轄。",
    "鳳翔節度使": "隴右の要衝・鳳翔府を理所とし、隴州を管轄。",
    "涇原節度使": "涇州・原州を管轄し、吐蕃に対する西北辺防の要。",
    "邠寧節度使": "邠州・寧州・慶州を管轄する関中北部の防衛線。",
    "鄜坊觀察使": "鄜州・坊州・丹州・延州を管轄する陕北の観察使。",
    "靈武節度使": "靈州を理所とし、會州・鹽州を管轄する朔方の要鎮。",
    "夏綏銀節度使": "夏州を理所とし、綏州・銀州・宥州を管轄。",
    "夏州節度使": "夏州を理所とし、綏州・銀州・宥州を管轄。",
    "振武節度使": "單于大都護府・東受降城・麟州・勝州を管轄する北辺の節度使。",
    "天德軍都防禦使": "豐州・天德軍・西受降城・中受降城を管轄する河套北縁の防禦使。",
    "河南府（東都）": "唐の東都・洛陽（河南府）を中心とする都畿。",
    "陝虢觀察使": "陝州・虢州・汝州を管轄し、両京間の水陸要路を扼する。",
    "汴宋節度使": "汴州を理所とし、宋州・亳州・潁州を管轄する河南東部の要鎮。",
    "鄭滑節度使": "滑州を理所とし、鄭州を管轄する黄河渡河点の要鎮。",
    "陳許節度使": "許州を理所とし、陳州を管轄する河南中部の節度使。",
    "徐泗節度使": "徐州を理所とし、宿州・泗州・濠州を管轄する淮北の要鎮。",
    "蔡州節度使": "蔡州を理所とし、申州・光州を管轄する淮西の節度使。",
    "淄青節度使": "鄆州を理所とし、河南道東部12州を管轄する平盧・淄青の大鎮。",
    "河中節度使": "河中府を理所とし、絳州・晉州・慈州・隰州を管轄する黄河中流の要鎮。",
    "河東節度使": "太原府を理所とし、汾州以下11州を管轄する北都の節度使。",
    "澤潞節度使": "潞州を理所とし、澤州・邢州・洺州・磁州を管轄する太行山脈の要鎮。",
    "河陽三城懷州節度使": "懷州を理所とする河陽三城の節度使。",
    "魏博節度使": "魏州を理所とし、相州・博州・衛州・貝州・澶州を管轄する河北三鎮の雄。",
    "恒冀節度使": "恒州を理所とし、冀州・深州・趙州・德州・棣州を管轄する成徳軍の地。",
    "易定節度使": "定州・易州を管轄する義武軍の地。",
    "滄景節度使": "滄州・景州を管轄する横海軍の地。",
    "襄陽節度使": "襄州を理所とし、鄧州・復州・郢州・唐州・隨州・均州・房州を管轄する漢水流域の重鎮。",
    "山南西道節度使": "興元府（梁州）を理所とし、洋州・利州・鳳州・興州・成州・文州・扶州を管轄。",
    "浙西觀察使": "潤州を理所とし、常州・蘇州・杭州・湖州・睦州を管轄する浙西の観察使。",
    "浙東觀察使": "越州を理所とし、婺州・衢州・處州・溫州・台州・明州を管轄する浙東の観察使。",
    "鄂岳觀察使": "鄂州を理所とし、沔州・安州・黃州・蘄州・岳州を管轄する長江中流の観察使。",
    "江南西道觀察使": "洪州を理所とし、饒州・虔州・吉州・江州・袁州・信州・撫州を管轄する江西の観察使。",
    "宣歙觀察使": "宣州を理所とし、歙州・池州を管轄する宣歙の観察使。",
    "湖南觀察使": "潭州を理所とし、衡州・郴州・永州・連州・道州・邵州を管轄する湖南の観察使。",
    "福建觀察使": "福州を理所とし、建州・泉州・漳州・汀州を管轄する福建の観察使。",
    "黔州觀察使": "黔州を理所とし、涪州以下15州を管轄する黔中の経略使。",
    "西川節度使": "成都府を理所とし、四川盆地西部26州を管轄する剣南の重鎮。",
    "東川節度使": "梓州を理所とし、四川盆地東部12州を管轄する東川の節度使。",
    "嶺南節度使": "廣州を理所とし、嶺南沿海7州を管轄する嶺南五府の首鎮。",
    "桂管經略使": "桂州を理所とし、桂北・桂中の12州を管轄する桂管経略使。",
    "邕管經略使": "邕州を理所とし、桂南・広西沿海の8州を管轄する邕管経略使。",
    "安南都護府": "交州（安南）を中心に、愛州・驩州・峰州・陸州・演州を管轄する安南都護府。",
    "隴右節度使": "秦州・渭州・蘭州・河州・鄯州など隴右13州を管轄する隴右節度使。",
    "河西節度使": "涼州・甘州・肅州・沙州・瓜州・伊州・西州・庭州の河西回廊8州を管轄する河西節度使。",
}

CN_DIGIT = {"零": 0, "〇": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
CN_UNIT = {"十": 10, "百": 100, "千": 1000}


def cn2int(s: str):
    """漢数字（萬・千・百・十混在）を整数化。失敗時 None。"""
    if not s:
        return None
    s = s.strip().replace("，", "").replace(",", "").replace(" ", "")
    if not s:
        return None
    if s.isdigit():
        return int(s)
    total = 0
    section = 0
    num = 0
    seen = False
    for ch in s:
        if ch in CN_DIGIT:
            num = CN_DIGIT[ch]
            seen = True
        elif ch in CN_UNIT:
            if num == 0:
                num = 1  # 「百一十」「千二百」のような先頭単位の省略
            section += num * CN_UNIT[ch]
            num = 0
            seen = True
        elif ch == "萬":
            section += num
            total += (section or 1) * 10000
            section = 0
            num = 0
            seen = False
        elif ch == "兩" or ch == "二":
            num = 2
            seen = True
        elif ch == "一":
            num = 1
            seen = True
        else:
            return None
    return total + section + num if seen else (total if total else None)


def clean_wiki(w: str) -> str:
    w = re.sub(r"<!--.*?-->", "", w, flags=re.S)
    w = re.sub(r"[1１]{5,}", "。", w)  # 卷32の「11111111111昭德縣」等の欠損区切りを補完
    w = re.sub(r"\{\{YL\|([^}]*)\}\}", r"\1", w)
    w = re.sub(r"\{\{\*\|([^}]*)\}\}", r"（\1）", w)
    w = re.sub(r"\{\{PUA\|([^}]*)\}\}", r"?", w)
    w = re.sub(r"\{\{[^{}]*\}\}", "", w)
    w = w.replace("<onlyinclude>", "").replace("</onlyinclude>", "")
    w = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", w)
    w = re.sub(r"\[https?://\S+\s+([^\]]*)\]", r"\1", w)
    w = re.sub(r"'{2,}", "", w)
    w = re.sub(r"<[^>]+>", "", w)
    return w


def normalize_source_text(w: str) -> str:
    """底本（Wikisource四庫全書本）の異体字・伝写崩れを通行字に正規化する。
    原文/*.wikitext 自体は不改変。UIの注記（meta.notes）にも明記。"""
    # 潞州巻15「開元戶六元四千二百七十六」→「六萬四千二百七十六」（元は萬のOCR崩れ）
    # 年号「上元二年」等を誤変換しないよう、後続が位取り＋単位の数値に限定
    w = re.sub(r"([一二三四五六七八九十百千萬])元(?=[一二三四五六七八九]?[百千十])", r"\1萬", w)
    # 異体字・字形崩れ：礠→磁（磁州）、滬→瀘（瀘州・瀘川・西瀘）、鬆→松（松州・長松・昌松等）
    for src, dst in (("礠", "磁"), ("滬", "瀘"), ("鬆", "松")):
        w = w.replace(src, dst)
    return w


def parse_intro_meta(text: str) -> dict:
    """冒頭行から 開元戶 / 元和戶 / 鄉 / 今為...理所 を抽出"""
    info = {"kaiyuan_hu": None, "yuanhe_hu": None, "kaiyuan_xiang": None, "yuanhe_xiang": None,
            "rank": None, "zhen_lisu": None, "capital_note": None}
    t = text
    m = re.search(r"開元戶([^。，,；;]*?)(?:戶)?。?.*?鄉([^。，,；;]*?)。", t)
    if m:
        info["kaiyuan_hu"] = cn2int(re.sub(r"[^\u4e00-\u9fff0-9]", "", m.group(1)))
        info["kaiyuan_xiang"] = cn2int(re.sub(r"[^\u4e00-\u9fff0-9]", "", m.group(2)))
    if info["kaiyuan_hu"] is None:
        m = re.search(r"開元戶([0-9零〇一二三四五六七八九十百千萬两兩]+)", t)
        if m:
            info["kaiyuan_hu"] = cn2int(m.group(1))
    m = re.search(r"元和戶([0-9零〇一二三四五六七八九十百千萬两兩]*)", t)
    if m and m.group(1):
        info["yuanhe_hu"] = cn2int(m.group(1))
    # 元和戶...鄉
    m = re.search(r"元和戶[^。]*?鄉([0-9零〇一二三四五六七八九十百千萬两兩]+)", t)
    if m:
        info["yuanhe_xiang"] = cn2int(m.group(1))
    m = re.search(r"今為([^。，,；;]{2,20}?(?:節度使|觀察使|經略使|都護府|防禦使|大都護府|招討使|團練使))理所", t)
    if m:
        info["zhen_lisu"] = m.group(1)
    for rk in ["上都", "東都", "西都", "北都", "大都督府", "中都督府", "下都督府", "赤", "畿", "望", "緊", "上", "中", "下", "雄"]:
        pass
    m = re.search(r"（([^（）]{1,30})）", t)
    if m:
        info["capital_note"] = m.group(1).strip("　 ")
    return info


def parse_jing(text: str):
    ew = ns = None
    m = re.search(r"(?:州|府)境[：:]([^\n]*)", text)
    if m:
        seg = m.group(1)[:160]
        m2 = re.search(r"東西([0-9零〇一二三四五六七八九十百千萬两兩]+)里", seg)
        if m2:
            ew = cn2int(m2.group(1))
        m2 = re.search(r"南北([0-9零〇一二三四五六七八九十百千萬两兩]+)里", seg)
        if m2:
            ns = cn2int(m2.group(1))
    return ew, ns


def parse_badao(text: str):
    """八到：... から (direction, target, li, raw) を抽出。
    「八到；」の全角セミコロン表記（疊州）、および八到見出しがなく
    州境・府境の行に四至里程が書かれるもの（宣州・眉州）にも対応。"""
    m = re.search(r"八到[：:；;]\s*([^\n]*)", text)
    if not m:
        # 宣州（卷28）・眉州（卷32）は「州境：西北至上都…」の下に八到内容を記載
        m = re.search(r"(?:州境|府境)[：:；;]\s*([^\n]*)", text)
        if not m or "至" not in m.group(1) or "里" not in m.group(1):
            return []
    seg = m.group(1).strip()
    # {{*|...}} 由来の外側カッコを剥がす
    if seg.startswith("（") and seg.endswith("）"):
        seg = seg[1:-1]
    elif seg.startswith("（"):
        seg = seg[1:]
    if seg.endswith("）"):
        seg = seg[:-1]
    seg = re.sub(r"（[^）]*）", "", seg)
    seg = re.sub(r"〔[^〕]*〕", "", seg)
    items = []
    for part in re.split(r"[。；;]", seg):
        part = part.strip(" 　，,、")
        if "里" not in part or "至" not in part:
            continue
        li = None
        ml = re.search(r"([0-9零〇一二三四五六七八九十百千萬两兩]+)\s*里", part)
        if ml:
            li = cn2int(ml.group(1))
        if li is None:
            ml2 = re.findall(r"([0-9零〇一二三四五六七八九十百千萬两兩]+)\s*里", part)
            if ml2:
                li = cn2int(ml2[-1])
        # 方向
        mdir = re.match(r"^([^至]{0,14}?)至", part)
        direction = mdir.group(1).strip() if mdir else ""
        # 目的地
        mt = re.search(r"至([^，,。]*?)(?:[取經由]|$)", part)
        target = ""
        if mt:
            target = re.sub(r"[0-9零〇一二三四五六七八九十百千萬两兩]+里.*$", "", mt.group(1)).strip()
            target = re.sub(r"(?:路|界|縣界|州界|府界|軍|鎮|關)$", "", target)
            target = target.strip(" 　，,")
        if not target:
            # 「西南至上都三百二十里」等
            mt2 = re.search(r"至([^0-9零〇一二三四五六七八九十百千萬两兩]+)", part)
            if mt2:
                target = mt2.group(1).strip(" ，,。")
        if not target:
            continue
        items.append({"direction": direction, "target": target, "distance_li": li, "raw": part})
    return items


def parse_guangxian(text: str):
    """管州 / 管縣 の一覧抽出"""
    zhous, xians = [], []
    m = re.search(r"管州[^：:]*[：:]\s*([^\n。]*)(?:。|$)", text)
    if m:
        seg = re.sub(r"（[^）]*）", "", m.group(1))
        for x in re.split(r"[，,、]", seg):
            x = re.sub(r"(?:新置|闕|以下|等)$", "", x.strip())
            x = re.sub(r"^.*?[：:]", "", x)
            if 1 < len(x) <= 6 and not re.search(r"[0-9縣]", x):
                zhous.append(x)
    # 管縣は貢賦行内などに現れることがあるため全候補を走査
    candidates = []
    for m in re.finditer(r"管縣[^：:\n]{0,8}[：:]\s*([^\n]*)", text):
        seg = m.group(1)
        # 「都管戶」「墾田」以降、および管縣一覧の後の注記文（例「河陽等五縣，今權隸…」）を切る
        seg = re.split(r"都管戶|墾田|賦[：:]|貢[：:]", seg)[0]
        seg = seg.split("。")[0]
        parts = re.split(r"[，,、。；;]", seg)
        names = []
        for x in parts:
            x = re.sub(r"（[^）]*）", "", x)
            x = re.sub(r"^.*?[：:]", "", x.strip())
            x = x.replace(" ", "").replace("　", "")
            x = re.sub(r"(?:闕|缺)$", "", x)
            if not x or x in ("闕", "缺"):
                continue
            if re.fullmatch(r"[0-9零〇一二三四五六七八九十百千萬万两兩]+", x):
                continue
            if re.search(r"[戶里頃墾]", x):
                continue
            if x.startswith(("縣", "州", "府", "管")):
                continue
            if re.search(r"(省|置|廢|屬|改|析|分|今|故|舊|並|入|隸|等)", x) and len(x) > 2:
                continue
            if 1 <= len(x) <= 5:
                names.append(x)
        if names:
            candidates.append(names)
    # 最も県数が多い候補を採用
    xians = max(candidates, key=len) if candidates else []
    return zhous, xians


def classify_landmark(name: str, desc: str) -> str:
    for kw in ["墓", "陵", "塚", "冢"]:
        if kw in name:
            return "陵墓"
    for kw in ["祠", "廟", "寺", "觀", "宮", "殿"]:
        if kw in name:
            return "祠廟"
    for kw in ["關", "津", "渡", "口", "橋"]:
        if kw in name and not re.search(r"[山水江河湖澤陂渠池塘泉溪]", name):
            return "関津"
    for kw in ["山", "嶺", "峰", "巖", "岩", "谷", "峽", "原", "阪", "坂", "坡", "岡", "崗", "崖", "臺", "台", "塠", "堆"]:
        if kw in name:
            return "山岳"
    for kw in ["水", "河", "江", "湖", "澤", "陂", "渠", "池", "泉", "溝", "瀆", "浦", "堰", "澗", "溪", "川", "源", "沼", "淀", "海"]:
        if kw in name:
            return "水系"
    for kw in ["故城", "城", "壘", "堡", "寨", "鎮", "戍", "壁", "亭", "臺", "台", "樓", "閣", "園", "苑", "宮"]:
        if kw in name:
            return "故城"
    return "古跡"


NUM_CHARS = "0-9零〇一二三四五六七八九十百千萬万两兩"
COUNTY_RANK_RE = re.compile(r"^(次赤|次畿|中下|中上|上下|中|下|上|緊|望|畿|赤)")
COUNTY_DIR_TOKEN = r"(?:正|微)?[東西南北](?:微?[東南西北])?"
COUNTY_DIR_RE = re.compile(r"(" + COUNTY_DIR_TOKEN + r")[^" + NUM_CHARS + r"。]{0,10}?(?:至|去|到)[^" + NUM_CHARS + r"。]{0,8}([" + NUM_CHARS + r"]+)[里裏]")
COUNTY_META_SEG_RE = re.compile(
    r"^(?:。|，|,|\u3000|\s)*"
    r"(?P<seg>郭下|（[^（）]{1,12}）|" + COUNTY_DIR_TOKEN + r"[^" + NUM_CHARS + r"。]{0,10}?(?:至|去|到)[^" + NUM_CHARS + r"。]{0,8}[" + NUM_CHARS + r"]+[里裏]|[" + NUM_CHARS + r"]{1,6})"
    r"(?:。|，|,|$)?"
)


def split_county_meta(body: str):
    """県本文冒頭の等級・里程メタ（{{*|...}}由来の括弧を含む）を切り出す -> (meta, rest)"""
    s = body.lstrip("，, \u3000\n")
    if s.startswith("（"):
        k = s.find("）")
        if k < 0:
            k = len(s) - 1
        meta = s[1:k].strip(" \u3000")
        rest = s[k + 1:].lstrip("，,。 \u3000")
        return meta, rest
    m = COUNTY_RANK_RE.match(s)
    if not m:
        # 等級なしで「郭下。」「西南至州…里。」のみ冒頭に置かれる例
        md = re.match(
            r"^(郭下|" + COUNTY_DIR_TOKEN + r"[^" + NUM_CHARS + r"。]{0,10}?(?:至|去|到)[^" + NUM_CHARS + r"。]{0,8}[" + NUM_CHARS + r"]+[里裏])(?:。|，|,)",
            s,
        )
        if md:
            return md.group(1), s[md.end():].lstrip("，,。 \u3000")
        return "", s
    meta = m.group(1)
    rest = s[m.end():]
    # 等級の重複表記（例「上中。郭下。」）を吸収
    while True:
        mdup = re.match(r"^(?:上|中|下)。", rest)
        if not mdup:
            break
        rest = rest[mdup.end():]
    for _ in range(3):
        md = COUNTY_META_SEG_RE.match(rest)
        if not md:
            break
        seg = md.group("seg")
        rest = rest[md.end():]
        # 数字のみの文（例「十二。」）は郷数等の付帯メタとして読み飛ばす
        if re.fullmatch(r"[0-9零〇一二三四五六七八九十百千萬万两兩]{1,6}", seg):
            continue
        meta += "。" + seg
    return meta, rest.lstrip("，,。 \u3000")


def parse_county_meta(meta: str):
    rank = None
    direction = ""
    dist = None
    m = COUNTY_RANK_RE.match(meta.strip())
    if m:
        rank = m.group(1)
    md = COUNTY_DIR_RE.search(meta)
    if md:
        direction = md.group(1)
        dist = cn2int(md.group(2))
    elif "郭下" in meta:
        direction = "郭下"
    return rank, direction, dist


def parse_county_rank_direction(first_line: str):
    """互換用: 「県名，...」形式の1行から等級・方位・距離を抽出"""
    m = re.match(r"^[^，,]*?[縣]?[，,](.*)$", first_line)
    body = "，" + (m.group(1) if m else first_line)
    meta, _ = split_county_meta(body)
    return parse_county_meta(meta)


def iter_state_sections(raw_body: str):
    """H2 sections と single-= zhen markers を順序付きで返す"""
    # 行分割して見出しを検出
    lines = raw_body.split("\n")
    sections = []
    cur = None
    cur_zhen = None
    for line in lines:
        m2 = re.match(r"^==\s*([^=\n]+?)\s*==\s*$", line)
        m1 = re.match(r"^=\s*([^=\n]+?)\s*=\s*$", line)
        if m2:
            cur = {"title": m2.group(1).strip(), "zhen_marker": cur_zhen, "lines": []}
            sections.append(cur)
        elif m1:
            cur_zhen = m1.group(1).strip()
        elif cur is not None:
            cur["lines"].append(line)
    return sections


def is_state_heading(title: str) -> bool:
    if title in ("縣", "京兆下"):
        return False
    return True


def extract_line0_intro(line0: str) -> str:
    """lines[1:] に沿革がなく lines[0] に郡名・等級・戸口メタと同居している州府の沿革を抽出する。"""
    s = re.split(r"(?:府境|州境|八到|貢[、，]?賦|貢賦|管縣|管州)[：:；;]?", line0)[0].strip()
    # 1. 先頭の郡名・治所（例「，苻離。」「，蓬山，」）を剥がす
    s = re.sub(r"^[，,、\s　]*[^。，,]{1,12}[。，,]\s*", "", s)
    # 2. 等級・理所・開元戶/元和戶/鄉/墾田などの先頭メタを繰り返し剥がす
    NUM = r"0-9零〇一二三四五六七八九十百千萬万两兩"
    while True:
        prev = s
        s = re.sub(r"^（[^（）]{0,20}）[。，,\s　]*", "", s)
        # 郡名の後に誤って切れた1文字＋句点（例「直。」）や「邊下。」
        s = re.sub(
            r"^(?:大都督府|中都督府|下都督府|上都督府|都督府|上府|中府|下府|邊下|緊|望|雄|輔|上|中下|中上|中|下|赤|畿|直)(?:[。，,、\s　]+|$)",
            "",
            s,
        )
        s = re.sub(
            r"^今為[^。，,；;]{2,24}?(?:節度使|觀察使|經略使|都護府|防禦使|大都護府|招討使|團練使)理所[。，,\s　]*",
            "",
            s,
        )
        # 「開元二十四年」等の年号を誤って剥がさないよう、戶/戸/户/刻/無/缺/闕 のみ対象
        s = re.sub(
            rf"^(?:開元[戶戸户刻]|元和[戶戸户]|開[戶戸户]|刻)(?:無|缺|闕|[{NUM}]+)?[。，,\s　]*",
            "",
            s,
        )
        s = re.sub(rf"^[戶戸户](?:無|缺|闕|[{NUM}]+)[。，,\s　]*", "", s)
        s = re.sub(r"^(?:開元|元和)(?:無|缺|闕)[。，,\s　]*", "", s)
        s = re.sub(rf"^鄉(?:無|缺|闕|[{NUM}]+)?[。，,\s　]*", "", s)
        s = re.sub(r"^(?:無鄉|墾田)[：:。，,\s　]*", "", s)
        s = re.sub(r"^管州[^。]*[。，,\s　]*", "", s)
        s = s.lstrip(" ，,、。；;：:　")
        if s == prev:
            break
    return s.strip(" ，,。　")


def parse():
    states, counties, landmarks = [], [], []
    state_id = 0
    county_id = 0
    last_state = None  # 巻をまたぐ継続節（例: 卷02 ==京兆下==）のため巻外で保持
    for vol in sorted(VOL_DAO.keys()):
        fn = RAW / f"卷{vol:02d}.wikitext"
        if not fn.exists():
            continue
        raw = fn.read_text(encoding="utf-8")
        raw = clean_wiki(raw)
        raw = normalize_source_text(raw)
        body = raw.split("\n", 1)[1] if "\n" in raw else ""
        volname = f"卷{vol:02d}"
        dao = VOL_DAO[vol]
        sections = iter_state_sections(body)

        current_zhen = VOL_DEFAULT_ZHEN.get(vol, "")
        pending_counties = []  # state dicts waiting for counties (京兆府)
        for sec in sections:
            title = sec["title"]
            orig_title = title
            # 卷38「附貢州」は安南都護府管内の朝貢七小州（長州ほか）の集合見出し
            if volname == "卷38" and title == "附貢州":
                title = "附貢七州"
            text_raw = "\n".join(sec["lines"])
            text_clean = re.sub(r"\n{2,}", "\n", text_raw).strip()
            if sec["zhen_marker"]:
                current_zhen = sec["zhen_marker"]
            if not is_state_heading(title):
                # 縣 / 京兆下 : 前の州の継続
                target_state = last_state
                if target_state is None:
                    continue
                county_lines = [l.strip() for l in text_raw.split("\n") if l.strip()]
                _parse_counties("\n".join(county_lines), target_state, volname, dao, counties, landmarks)
                continue

            # 州・府セクション
            lines = [l.strip() for l in text_raw.split("\n") if l.strip()]
            if not lines:
                continue
            head = lines[0]
            rest_text = "\n".join(lines)
            # 見出し名が intro 冒頭にない場合（例: 汴州 -> 「，陳留。」）補完
            meta = parse_intro_meta(head + "\n" + rest_text[:400])
            if meta["zhen_lisu"] and not sec["zhen_marker"]:
                current_zhen = meta["zhen_lisu"]
            zhen = VOL_STATE_ZHEN_OVERRIDE.get((volname, title), current_zhen)
            # 卷04 etc override
            ew, ns = parse_jing(rest_text)
            badao = parse_badao(rest_text)
            guanzhou, guanxian = parse_guangxian(rest_text)
            # 管県行だけの抽出（2つ目の管縣: 貢賦内の管縣）
            state_id += 1
            st = {
                "id": f"yh_{volname}_{title}",
                "name": title,
                "vol": volname,
                "vol_num": vol,
                "dao_id": DAO_ID[dao],
                "dao": dao,
                "zhen": zhen,
                "zhen_id": "zhen_" + hashlib.md5(zhen.encode("utf-8")).hexdigest()[:8],
                "kaiyuan_hu": meta["kaiyuan_hu"],
                "yuanhe_hu": meta["yuanhe_hu"],
                "kaiyuan_xiang": meta["kaiyuan_xiang"],
                "yuanhe_xiang": meta["yuanhe_xiang"],
                "note": meta["capital_note"] or "",
                "east_west_li": ew,
                "north_south_li": ns,
                "badao": badao,
                "guanzhou": guanzhou,
                "county_names": guanxian,
                "landmark_count": 0,
                "intro": "",
                "gongfu": "",
            }
            # intro: head line + 管州 line を除く歴史叙述
            # 附貢州節は1行目（長州）も小州の記事なので本文に含める
            hist_parts = []
            for l in (lines if orig_title == "附貢州" else lines[1:]):
                if re.match(r"^管州", l) or re.match(r"^管縣", l):
                    continue
                if re.match(r"^(府境|州境|八到|貢[、，]?賦|貢賦)", l):
                    break
                hist_parts.append(l)
            st["intro"] = "\n".join(hist_parts).strip()
            if not st["intro"] and orig_title != "附貢州":
                st["intro"] = extract_line0_intro(head)
            # 貢賦
            mgf = re.search(r"(貢[、，]?賦?[：:][^\n]*?)(?:\n(?:管縣|$)|$)", rest_text)
            if mgf:
                st["gongfu"] = mgf.group(1).strip()
            states.append(st)
            last_state = st

            # 県・古跡が同一H2セクション内に続く場合（卷18等）
            _parse_counties("\n".join(lines), st, volname, dao, counties, landmarks)
            if orig_title == "附貢州":
                # 七小州（長州・郡州・諒州・武安州・唐林州・武定州・貢州）の管県16県を保持
                st["county_names"] = [
                    "文陽", "銅蔡", "長山", "其常", "郡口", "安樂", "文諒", "長上",
                    "武安", "臨江", "唐林", "安遠", "扶耶", "潭洏", "武興", "古都",
                ]

    # 保存
    ids = {s["name"]: s["id"] for s in states}
    for c in counties:
        c["state_id"] = ids.get(c["state"], "")
    (DATA / "yuanhe_states.json").write_text(json.dumps(states, ensure_ascii=False, indent=1), encoding="utf-8")
    (DATA / "yuanhe_counties.json").write_text(json.dumps(counties, ensure_ascii=False, indent=1), encoding="utf-8")
    (DATA / "yuanhe_landmarks.json").write_text(json.dumps(landmarks, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"states={len(states)} counties={len(counties)} landmarks={len(landmarks)}")


COUNTY_HEAD_RE = re.compile(
    r"(?:(?<=^)|(?<=[\n。]))[ \t　]*([\u3400-\u9fff\U00020000-\U0002FFFF]{1,4}縣)"
    r"(?:[，。]|(?=次赤|次畿|中下|中上|上下|中|下|上|緊|望|畿|赤|郭下|（))"
)
RANK_HEAD_RE = re.compile(r"^(?:次赤|次畿|赤|畿|望|緊|上|中|下|郭下|東|西|南|北|東北|東南|西北|西南|正|本|漢|晉|隋|周|魏|宋|齊|梁|陳|唐|開元|武德|貞觀)")
BAD_BARE_RE = re.compile(r"[故今舊省置廢屬等無為立其右本漢晉隋魏周齊梁陳唐宋]")


def _split_county_segments(text, known_set):
    matches = []
    for m in COUNTY_HEAD_RE.finditer(text):
        cname = m.group(1)
        bare = cname[:-1]
        if re.search(r"(故城|縣城|舊城)$", cname):
            continue
        if re.search(r"[故今舊省置廢屬]", bare) or len(bare) < 1:
            continue
        at_line_start = m.start() == 0 or text[m.start() - 1] == "\n"
        tail = text[m.end(): m.end() + 30]
        tail_norm = tail.lstrip("（( \u3000")
        if bare in known_set:
            valid = True
        elif at_line_start and RANK_HEAD_RE.match(tail_norm) and not BAD_BARE_RE.search(bare):
            # 管縣一覧にない表記揺れ等（行頭の「XX縣，＋等級」のみ許可）
            valid = True
        else:
            valid = False
        if not valid:
            continue
        if matches and m.start() <= matches[-1][1]:
            continue
        matches.append((m.start(), m.end(), cname, bare))
    segs = []
    for i, (s, e, cname, bare) in enumerate(matches):
        seg_end = matches[i + 1][0] if i + 1 < len(matches) else len(text)
        segs.append((cname, bare, "，" + text[e:seg_end]))
    return segs


def _parse_counties(text, st, volname, dao, counties, landmarks):
    """州セクション本文 text から県・古跡を抽出して counties/landmarks に追記"""
    text = re.sub(r"\n{2,}", "\n", text)
    known = [re.sub(r"縣$", "", x) for x in st.get("county_names", [])]
    known_set = set(known)
    segs = _split_county_segments(text, known_set)
    for cname, bare, body in segs:
        # 既に同じ県を登録済みならスキップ（同一セクションの二重呼び出し対策）
        if any(c["id"] == f"{volname}_{st['name']}_{bare}" for c in counties[-30:]):
            continue
        body = body.lstrip("，,\n")
        meta_text, body_rest = split_county_meta(body)
        rank, direction, dist_li = parse_county_meta(meta_text)
        body = body_rest if body_rest else ""
        # 冒頭文に「郭下」「舊郭下」が含まれる場合は州治併置県として扱う
        if not direction and re.match(r"^[^。]{0,8}郭下", body):
            direction = "郭下"
        body_lines = [l.strip() for l in body.split("\n") if l.strip()]
        county = {
            "id": f"{volname}_{st['name']}_{bare}",
            "name": cname,
            "bare_name": bare,
            "state": st["name"],
            "state_id": st["id"],
            "dao_id": dao_id(dao),
            "dao": dao,
            "vol": volname,
            "rank": rank,
            "direction": direction,
            "distance_li": dist_li,
            "intro": "",
            "landmark_count": 0,
            "coord": None,
        }
        counties.append(county)
        if bare not in known_set:
            known_set.add(bare)

        if body_lines and body_lines[0].startswith((":", "：")):
            # 沿革文なしで古跡行のみ（例: 昭應縣「缺」）
            county["intro"] = ""
            for l in body_lines:
                _emit_lm_line(l, county, st, volname, dao, landmarks)
        elif len(body_lines) >= 2:
            # 通常形式: 1行目が県の沿革、以降の行が古跡
            county["intro"] = body_lines[0].lstrip("，, ").strip()
            for l in body_lines[1:]:
                _emit_lm_line(l, county, st, volname, dao, landmarks)
        else:
            # インライン形式: 文単位で県沿革と古跡を分離
            flat = body.lstrip("，, ").strip()
            sents = [s for s in re.split(r"(?<=。)", flat) if s.strip()]
            intro_parts, lm_sents = [], []
            started_lm = False
            for s in sents:
                s = s.strip()
                if not started_lm and _looks_like_landmark(s):
                    started_lm = True
                if started_lm:
                    lm_sents.append(s)
                else:
                    intro_parts.append(s)
            county["intro"] = "".join(intro_parts).strip()
            if lm_sents:
                # 古跡文を適当な長さでまとめる
                buf = ""
                for s in lm_sents:
                    if len(buf) + len(s) <= 140:
                        buf += s
                    else:
                        _add_landmark(buf, county, st, volname, dao, landmarks)
                        buf = s
                if buf.strip():
                    _add_landmark(buf, county, st, volname, dao, landmarks)

    # 解析済み県名で st["county_names"] を更新
    parsed = [c["bare_name"] for c in counties if c["state_id"] == st["id"]]
    if parsed:
        st["county_names"] = parsed
    else:
        # 県本文が欠ける場合は管縣一覧からノイズを除外して保持
        st["county_names"] = [x for x in st.get("county_names", [])
                              if not re.search(r"[戶里頃縣）]", x) and x not in ("傳寫闕佚",)]


def _looks_like_landmark(s: str) -> bool:
    if len(s) < 5:
        return False
    head = s[:36]
    if re.search(r"(在[縣州府郡郭]|去[縣州府郡]|一名|即古|故城，|古蹟)", head):
        return True
    m = re.match(r"^([^，。]{2,10})，", s)
    if m and re.search(r"(山|水|河|江|湖|澤|陂|渠|池|泉|關|津|陵|墓|祠|廟|寺|觀|宮|殿|城|臺|台|亭|樓|閣|園|苑|嶺|谷|峽|原|阪|坡|岡|堆|洞|石|橋|塘|堰|井)$", m.group(1)):
        return True
    return False


def _emit_lm_line(line, county, st, volname, dao, landmarks):
    line = line.strip()
    if not line:
        return
    # 1行に「A...。B...。」と複数古跡が並ぶ場合は文単位で分割（説明文の続きは次文へ結合）
    sents = [s for s in re.split(r"(?<=。)", line) if s.strip()]
    if len(sents) <= 1:
        _add_landmark(line, county, st, volname, dao, landmarks)
        return
    buf = ""
    for s in sents:
        if not buf:
            buf = s
        elif _looks_like_landmark(s) and len(buf) > 14:
            _add_landmark(buf, county, st, volname, dao, landmarks)
            buf = s
        elif len(buf) + len(s) <= 150:
            buf += s
        else:
            _add_landmark(buf, county, st, volname, dao, landmarks)
            buf = s
    if buf.strip():
        _add_landmark(buf, county, st, volname, dao, landmarks)


def dao_id(dao):
    return DAO_ID.get(dao, dao)


def _add_landmark(text, county, st, volname, dao, landmarks):
    text = text.strip()
    if not text:
        return
    text = re.sub(r"^[：:]\s*", "", text)
    # 名称 = 最初の「，」まで（無ければ先頭12字）
    m = re.match(r"^([^，,。：:]{1,16})[，,](.*)$", text)
    if m:
        name = m.group(1).strip()
        desc = text
    else:
        name = text[:12]
        desc = text
    if len(name) < 2:
        return
    cat = classify_landmark(name, desc)
    lm = {
        "name": name,
        "category": cat,
        "county": county["name"],
        "state": st["name"],
        "state_id": st["id"],
        "dao_id": dao_id(dao),
        "dao": dao,
        "vol": volname,
        "desc": desc,
        "coord": None,
    }
    landmarks.append(lm)
    county["landmark_count"] = county.get("landmark_count", 0) + 1
    st["landmark_count"] = st.get("landmark_count", 0) + 1


if __name__ == "__main__":
    parse()
