#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Download and verify the NHANES 2021-2023 (cycle L) files named in PASSPORT.md.

Usage:
    python data/fetch_nhanes_l.py            # download missing files, verify hashes
    python data/fetch_nhanes_l.py --check    # only verify files already on disk

NHANES is a U.S. Government work in the public domain.  Files are stored in
``data/raw/`` (not committed).  The expected sha256 values are the same as in
the root ``PASSPORT.md``; a mismatch is a hard error.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
BASE = "https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public/2021/DataFiles/{name}.XPT"

FILES = {
    "DEMO_L": {
        "bytes": 2_582_160,
        "sha256": "ca4374a158b493b8b0163e1388da21d57a18d1b9cecff2aa4e2fa2bec494fe23",
    },
    "BMX_L": {
        "bytes": 1_563_200,
        "sha256": "44440c416d9ad709e8b1708a5975378ab4d5b18edc39eb5015c2ae7186500170",
    },
    "BPXO_L": {
        "bytes": 696_720,
        "sha256": "189aa9bed689d2c69cf8d780b01de85073276fea5694dd52cdf696229f9054a6",
    },
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(name: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
        ),
        "Referer": (
            "https://wwwn.cdc.gov/nchs/nhanes/continuousnhanes/"
            "default.aspx?BeginYear=2021"
        ),
        "Accept": "*/*",
    }
    print(f"download {BASE.format(name=name)}")
    with requests.get(BASE.format(name=name), headers=headers, stream=True, timeout=300) as r:
        r.raise_for_status()
        with dest.open("wb") as f:
            for chunk in r.iter_content(1 << 20):
                if chunk:
                    f.write(chunk)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="verify only, do not download")
    args = parser.parse_args()

    failures = 0
    for name, expected in FILES.items():
        dest = RAW / f"{name}.xpt"
        if not dest.exists():
            if args.check:
                print(f"MISSING {dest}")
                failures += 1
                continue
            download(name, dest)
        actual_size = dest.stat().st_size
        actual_hash = sha256(dest)
        ok = actual_size == expected["bytes"] and actual_hash == expected["sha256"]
        status = "OK" if ok else "MISMATCH"
        print(f"{status:9} {name}.xpt  {actual_size:,} bytes  {actual_hash}")
        if not ok:
            print(
                f"  expected {expected['bytes']:,} bytes  {expected['sha256']}",
                file=sys.stderr,
            )
            failures += 1
    if failures:
        print(f"{failures} file(s) failed verification", file=sys.stderr)
        return 1
    print("all NHANES 2021-2023 files verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
