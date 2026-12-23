# -*- coding: utf-8 -*-
"""
FTP Upload script for 元和郡県図志 (Tang–Song Comparative Historical Atlas)
Target: ftp://ftp.aki-asahi.com/public_html/hobby/史書/元和郡県図志

Usage:
    set FTP_HOST / FTP_USER / FTP_PASS (optionally FTP_PORT) as environment variables,
    then run:  python -X utf8 scripts/ftp_upload_yuanhe.py
"""

import os
import sys
import ftplib
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT_DIR = Path(__file__).resolve().parent.parent
REMOTE_BASE = "/public_html/hobby/史書/元和郡県図志"

# アップロード対象ディレクトリ（index.html から参照されるもの）
TARGET_SUBDIRS = ["css", "js", "assets", "geojson", "data", "scripts"]

# 内部用・中間ファイルの除外パターン
SKIP_NAMES = {"__pycache__", "_build_audit.txt", "source.txt"}
SKIP_SUFFIXES = {".pyc", ".pyo", ".tmp", ".bak"}


def should_skip(item: Path) -> bool:
    if item.is_dir():
        return item.name in {"__pycache__", ".ipynb_checkpoints"}
    if item.name in SKIP_NAMES:
        return True
    if item.suffix.lower() in SKIP_SUFFIXES:
        return True
    # 先頭がアンダースコアの監査・デバッグ用ファイルは除外
    if item.name.startswith("_") and item.suffix.lower() in {".txt", ".py", ".json"}:
        return True
    return False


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
            except Exception as e:
                print(f"  [WARN] mkd {curr}: {e}")
            ftp.cwd(curr)


def upload_file(ftp: ftplib.FTP, local_file: Path, remote_dir: str):
    ftp.cwd(remote_dir)
    size_kb = local_file.stat().st_size / 1024.0
    print(f"  Uploading {local_file.name} ({size_kb:.1f} KB) -> {remote_dir}/{local_file.name}")
    with open(local_file, "rb") as f:
        ftp.storbinary(f"STOR {local_file.name}", f)


def main():
    host = os.environ.get("FTP_HOST")
    user = os.environ.get("FTP_USER")
    passwd = os.environ.get("FTP_PASS")
    port = int(os.environ.get("FTP_PORT", "21"))

    if not all([host, user, passwd]):
        print("Error: FTP_HOST, FTP_USER, or FTP_PASS is missing from environment variables.")
        sys.exit(1)

    print(f"Connecting to {host}:{port}...")
    ftp = ftplib.FTP()
    ftp.encoding = "utf-8"
    ftp.connect(host, port, timeout=60)
    ftp.login(user, passwd)
    print(f"Logged in. Server welcome: {ftp.getwelcome()}")

    ensure_remote_dir(ftp, REMOTE_BASE)

    uploaded = []
    skipped = []

    index = ROOT_DIR / "index.html"
    upload_file(ftp, index, REMOTE_BASE)
    uploaded.append(index)

    for subdir in TARGET_SUBDIRS:
        local_sub = ROOT_DIR / subdir
        if not local_sub.exists():
            continue
        remote_sub = f"{REMOTE_BASE}/{subdir}"
        ensure_remote_dir(ftp, remote_sub)
        for item in sorted(local_sub.iterdir()):
            if should_skip(item):
                skipped.append(item)
                print(f"  [SKIP] {subdir}/{item.name}")
                continue
            if item.is_file():
                upload_file(ftp, item, remote_sub)
                uploaded.append(item)
            elif item.is_dir():
                # 1 階層のみ再帰（将来のサブディレクトリ用）
                remote_sub2 = f"{remote_sub}/{item.name}"
                ensure_remote_dir(ftp, remote_sub2)
                for sub in sorted(item.iterdir()):
                    if sub.is_file() and not should_skip(sub):
                        upload_file(ftp, sub, remote_sub2)
                        uploaded.append(sub)

    try:
        ftp.quit()
    except Exception:
        ftp.close()

    total_bytes = sum(p.stat().st_size for p in uploaded)
    print(f"\nFTP Upload Complete! Uploaded {len(uploaded)} files ({total_bytes / (1024*1024):.2f} MB) to {REMOTE_BASE}")
    if skipped:
        print(f"Skipped {len(skipped)} files/dirs.")


if __name__ == "__main__":
    main()
