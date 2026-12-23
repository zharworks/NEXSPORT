#!/usr/bin/env python3
"""Compatibility checker for NEXSPORT ESPN engine v4.

The historical patch script modified engine v3.x by replacing source spans.
Those anchors are intentionally no longer applied to engine v4 because the
v4 data model already contains the corresponding functionality. This script
now validates the installed engine and safely reports whether migration is
needed, without overwriting or partially modifying a working engine.
"""
from __future__ import annotations

import ast
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent
ENGINE_CANDIDATES = (ROOT / "engine.py", ROOT / "engine.py.txt")
SUPPORTED_VERSION = "4.0.0-pyodide"


def main() -> int:
    engine_path = next((p for p in ENGINE_CANDIDATES if p.is_file()), None)
    if engine_path is None:
        print("[ERROR] engine.py tidak ditemukan di:", ROOT)
        return 1

    try:
        source = engine_path.read_text(encoding="utf-8")
        ast.parse(source, filename=str(engine_path))
    except (OSError, UnicodeError, SyntaxError) as exc:
        print(f"[ERROR] Engine tidak dapat dibaca atau sintaks tidak valid: {exc}")
        return 1

    match = re.search(r'^ENGINE_VERSION\s*=\s*[\"\']([^\"\']+)[\"\']', source, re.M)
    version = match.group(1) if match else "unknown"

    if version == SUPPORTED_VERSION:
        required_markers = (
            "POSITION_LABELS",
            "assistant_coach",
            "kit_manufacturer",
            "secondaryPositions",
            "currentClubId",
        )
        missing = [marker for marker in required_markers if marker not in source]
        if missing:
            print("[ERROR] Engine mengaku v4 tetapi fitur inti tidak ditemukan:", ", ".join(missing))
            return 1
        print(f"[OK] {engine_path.name} versi {version} valid.")
        print("[OK] Fitur metadata klub, pemain, dan label posisi v4 tersedia.")
        print("[INFO] Tidak ada patch yang perlu diterapkan; file engine tidak diubah.")
        return 0

    if version.startswith("3."):
        print(f"[ERROR] Engine versi {version} terdeteksi.")
        print("[INFO] Patch v3.x lama tidak kompatibel dengan skema v4.0.0.")
        print("[INFO] Ganti engine.py dengan paket NEXSPORT ESPN v4 sebelum menjalankan pemeriksaan ini.")
        return 2

    print(f"[ERROR] Versi engine tidak didukung: {version}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
