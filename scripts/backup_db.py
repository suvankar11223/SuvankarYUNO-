"""Online SQLite WAL backup and integrity-verified restore for YUNO."""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path


def backup(source: Path, destination: Path) -> None:
    if not source.exists():
        raise FileNotFoundError(f"source database not found: {source}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    dst = sqlite3.connect(destination)
    try:
        src.backup(dst)
        check = dst.execute("PRAGMA integrity_check").fetchone()
        if check[0] != "ok":
            raise RuntimeError(f"backup integrity_check failed: {check[0]}")
    finally:
        dst.close()
        src.close()


def restore(backup_file: Path, target: Path) -> None:
    if not backup_file.exists():
        raise FileNotFoundError(f"backup file not found: {backup_file}")
    src = sqlite3.connect(f"file:{backup_file}?mode=ro", uri=True)
    try:
        check = src.execute("PRAGMA integrity_check").fetchone()
        if check[0] != "ok":
            raise RuntimeError(f"refusing corrupt backup: {check[0]}")
        target.parent.mkdir(parents=True, exist_ok=True)
        dst = sqlite3.connect(target)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="YUNO SQLite backup and restore")
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backup")
    b.add_argument("source", type=Path)
    b.add_argument("destination", type=Path)
    r = sub.add_parser("restore")
    r.add_argument("backup_file", type=Path)
    r.add_argument("target", type=Path)
    args = parser.parse_args()
    if args.cmd == "backup":
        backup(args.source, args.destination)
    else:
        restore(args.backup_file, args.target)


if __name__ == "__main__":
    main()
