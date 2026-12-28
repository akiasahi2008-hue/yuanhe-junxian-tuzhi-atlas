# -*- coding: utf-8 -*-
"""
FTP Upload script for 元和郡県図志 (Tang–Song Comparative Historical Atlas)
Target: ftp://ftp.aki-asahi.com/public_html/hobby/史書/元和郡県図志

ホワイトリスト方式で公開用 Web 資産のみアップロードする（scripts/ および
内部中間 JSON・監査ファイルは公開対象外）。

Usage:
    python -X utf8 scripts/ftp_upload_yuanhe.py --dry-run
    set FTP_HOST / FTP_USER / FTP_PASS (optionally FTP_PORT) as environment variables,
    then run:  python -X utf8 scripts/ftp_upload_yuanhe.py [--cleanup-legacy]

秘密情報はスクリプト・ログに出力しない。
"""
import argparse
import ftplib
import os
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT_DIR = Path(__file__).resolve().parent.parent
REMOTE_BASE = "/public_html/hobby/史書/元和郡県図志"

# アップロード対象のサブディレクトリ（scripts/ は除外）
TARGET_SUBDIRS = ["css", "js", "assets", "geojson", "data"]

# サブディレクトリ別ホワイトリスト
PUBLISH_CSS_FILES = {
    "style.css",
    "guide.css",
}
PUBLISH_JS_FILES = {
    "app.js",
    "china_geo_data.js",
    "search_norm.js",
    "yuanhe_atlas_data.js",
}
PUBLISH_ASSETS_FILES = {
    "favicon.svg",
    "terrain_relief.webp",
}
PUBLISH_GEOJSON_FILES = {
    "dao_regions.geojson",
    "zhen_regions.geojson",
    "prefectures.geojson",
    "counties.geojson",
    "landmarks.geojson",
    "distance_network.geojson",
    "song_daos.geojson",
    "song_prefectures.geojson",
}
# index.html のダウンロードリンクに対応する公開用データのみ
PUBLISH_DATA_FILES = {
    "yuanhe_prefectures.csv",
    "yuanhe_prefectures.json",
    "yuanhe_distance_network.csv",
    "yuanhe_counties.csv",
    "yuanhe_landmarks.csv",
    "yuanhe_song_compare.json",
}

ALLOWLIST_BY_SUBDIR = {
    "css": PUBLISH_CSS_FILES,
    "js": PUBLISH_JS_FILES,
    "assets": PUBLISH_ASSETS_FILES,
    "geojson": PUBLISH_GEOJSON_FILES,
    "data": PUBLISH_DATA_FILES,
}

# 過去に公開されていた内部用・作業用ファイル（--cleanup-legacy 指定時のみリモート削除を試行）
LEGACY_REMOTE_FILES = [
    f"{REMOTE_BASE}/data/yuanhe_states.json",
    f"{REMOTE_BASE}/data/yuanhe_counties.json",
    f"{REMOTE_BASE}/data/yuanhe_counties_enriched.json",
    f"{REMOTE_BASE}/data/yuanhe_landmarks.json",
    f"{REMOTE_BASE}/data/yuanhe_landmarks_enriched.json",
    f"{REMOTE_BASE}/data/yuanhe_daos.json",
    f"{REMOTE_BASE}/data/yuanhe_zhen.json",
    f"{REMOTE_BASE}/data/yuanhe_edges.json",
    f"{REMOTE_BASE}/data/yuanhe_intro_ja.json",
    f"{REMOTE_BASE}/data/yuanhe_landmarks_ja.json",
    f"{REMOTE_BASE}/data/_build_audit.txt",
    f"{REMOTE_BASE}/scripts/01_fetch_texts.py",
    f"{REMOTE_BASE}/scripts/02_parse_and_ner.py",
    f"{REMOTE_BASE}/scripts/03_build_atlas_data.py",
    f"{REMOTE_BASE}/scripts/04_annotate_intro_era.py",
    f"{REMOTE_BASE}/scripts/verify_atlas_integrity.py",
    f"{REMOTE_BASE}/scripts/ftp_upload_yuanhe.py",
]


def collect_upload_items():
    """ホワイトリストに一致するアップロード対象 (local_file, remote_dir) の一覧を返す。"""
    items = []
    skipped = []

    index_path = ROOT_DIR / "index.html"
    if index_path.is_file():
        items.append((index_path, REMOTE_BASE))

    guide_path = ROOT_DIR / "guide.html"
    if guide_path.is_file():
        items.append((guide_path, REMOTE_BASE))

    for subdir in TARGET_SUBDIRS:
        local_sub = ROOT_DIR / subdir
        if not local_sub.exists():
            continue
        allow = ALLOWLIST_BY_SUBDIR[subdir]
        remote_sub = f"{REMOTE_BASE}/{subdir}"
        for entry in sorted(local_sub.iterdir()):
            if not entry.is_file():
                skipped.append(f"{subdir}/{entry.name}/")
                continue
            if entry.name not in allow:
                skipped.append(f"{subdir}/{entry.name}")
                continue
            items.append((entry, remote_sub))
    return items, skipped


def get_ftp_credentials():
    host = os.environ.get("FTP_HOST")
    user = os.environ.get("FTP_USER")
    passwd = os.environ.get("FTP_PASS")
    port = int(os.environ.get("FTP_PORT", "21"))
    if not all([host, user, passwd]):
        print("Error: FTP_HOST, FTP_USER, or FTP_PASS is missing from environment variables.")
        sys.exit(1)
    return host, port, user, passwd


def connect_ftp(host: str, port: int, user: str, passwd: str) -> ftplib.FTP:
    ftp = ftplib.FTP()
    ftp.encoding = "utf-8"
    ftp.connect(host, port, timeout=90)
    ftp.login(user, passwd)
    ftp.set_pasv(True)
    return ftp


def ensure_remote_dir(ftp: ftplib.FTP, remote_path: str):
    parts = [p for p in remote_path.strip("/").split("/") if p]
    curr = ""
    for p in parts:
        curr += "/" + p
        try:
            ftp.cwd(curr)
        except ftplib.error_perm:
            try:
                ftp.mkd(curr)
            except Exception as e:  # noqa: BLE001
                print(f"  [WARN] mkd {curr}: {e}")
            ftp.cwd(curr)


def upload_file(ftp: ftplib.FTP, local_file: Path, remote_dir: str):
    ensure_remote_dir(ftp, remote_dir)
    ftp.cwd(remote_dir)
    size_kb = local_file.stat().st_size / 1024.0
    print(f"  Uploading {local_file.name} ({size_kb:.1f} KB) -> {remote_dir}/{local_file.name}")
    with open(local_file, "rb") as f:
        ftp.storbinary(f"STOR {local_file.name}", f, blocksize=8192)


def verify_remote_sizes(ftp: ftplib.FTP, items) -> bool:
    print("\nVerifying remote file sizes...")
    try:
        ftp.voidcmd("TYPE I")
    except Exception:
        pass
    all_ok = True
    for local_file, remote_dir in items:
        remote_path = f"{remote_dir}/{local_file.name}"
        local_size = local_file.stat().st_size
        try:
            remote_size = ftp.size(remote_path)
        except Exception as e:  # noqa: BLE001
            print(f"  [NG] {remote_path}: size check failed ({e})")
            all_ok = False
            continue
        if remote_size == local_size:
            print(f"  [OK] {remote_path} ({local_size} bytes)")
        else:
            print(f"  [NG] {remote_path}: local={local_size} vs remote={remote_size}")
            all_ok = False
    return all_ok


def main():
    parser = argparse.ArgumentParser(description="Upload 『元和郡県図志』 WebGIS to FTP server (whitelist mode).")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show upload allowlist and skipped files without connecting to FTP.",
    )
    parser.add_argument(
        "--cleanup-legacy",
        action="store_true",
        help="Attempt to delete legacy non-public remote files after upload.",
    )
    args = parser.parse_args()

    items, skipped = collect_upload_items()
    total_bytes = sum(p.stat().st_size for p, _ in items)

    if args.dry_run:
        print(f"[DRY RUN] Target: {REMOTE_BASE}")
        print(f"[DRY RUN] TARGET_SUBDIRS: {TARGET_SUBDIRS}")
        print(f"[DRY RUN] Files to upload ({len(items)}, {total_bytes / (1024 * 1024):.2f} MB):")
        for local_file, remote_dir in items:
            print(f"  + {remote_dir}/{local_file.name} ({local_file.stat().st_size / 1024.0:.1f} KB)")
        if skipped:
            print(f"[DRY RUN] Skipped entries ({len(skipped)}):")
            for s in skipped:
                print(f"  - {s}")
        print("[DRY RUN] Legacy remote cleanup candidates (--cleanup-legacy):")
        for lp in LEGACY_REMOTE_FILES:
            print(f"  ! {lp}")
        return

    host, port, user, passwd = get_ftp_credentials()
    print(f"Connecting to {host}:{port}...")
    ftp = connect_ftp(host, port, user, passwd)
    print(f"Logged in. Server welcome: {ftp.getwelcome()}")

    try:
        ensure_remote_dir(ftp, REMOTE_BASE)
        for s in skipped:
            print(f"  [SKIP] {s} (not in publish allowlist)")
        for local_file, remote_dir in items:
            upload_file(ftp, local_file, remote_dir)

        if args.cleanup_legacy:
            for legacy_path in LEGACY_REMOTE_FILES:
                try:
                    ftp.delete(legacy_path)
                    print(f"  [DEL] Removed legacy remote file: {legacy_path}")
                except Exception:
                    pass

        ok = verify_remote_sizes(ftp, items)
        print(
            f"\nFTP Upload Complete! Uploaded {len(items)} files ({total_bytes / (1024 * 1024):.2f} MB) to {REMOTE_BASE}"
        )
        if not ok:
            print("ERROR: One or more remote size checks failed.")
            sys.exit(1)
        print("All remote size checks passed!")
    finally:
        try:
            ftp.quit()
        except Exception:
            try:
                ftp.close()
            except Exception:
                pass


if __name__ == "__main__":
    main()
