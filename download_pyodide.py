import gzip
import json
import os
import shutil
import sys
import urllib.request
import zipfile

VERSION = "0.26.4"
MIRRORS = [
    f"https://cdn.jsdelivr.net/pyodide/v{VERSION}/full/",
    f"https://fastly.jsdelivr.net/pyodide/v{VERSION}/full/",
    f"https://gcore.jsdelivr.net/pyodide/v{VERSION}/full/",
]

ROOT = os.path.dirname(os.path.abspath(__file__))
TARGET_DIR = os.path.join(ROOT, "pyodide")

FILES = [
    "pyodide.js",
    "pyodide.asm.js",
    "pyodide.asm.wasm",
    "python_stdlib.zip",
    "pyodide-lock.json",
]

GZIP_EXTS = (".wasm", ".js", ".json")
FORCE = "--force" in sys.argv


def validate_file(path, name):
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        return False, "file kosong atau tidak ada"
    try:
        if name == "pyodide.asm.wasm":
            with open(path, "rb") as f:
                magic = f.read(4)
            if magic != b"\x00asm":
                return False, f"header WASM tidak valid: {magic!r}"
        elif name == "pyodide-lock.json":
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict) or "info" not in data:
                return False, "struktur pyodide-lock.json tidak valid"
        elif name == "python_stdlib.zip":
            with zipfile.ZipFile(path, "r") as zf:
                if len(zf.namelist()) < 10:
                    return False, "isi python_stdlib.zip tidak lengkap"
                bad_member = zf.testzip()
                if bad_member:
                    return False, f"CRC ZIP rusak pada: {bad_member}"
        elif name == "pyodide.js":
            with open(path, "rb") as f:
                head = f.read(512).lstrip().lower()
            if head.startswith((b"<!doctype html", b"<html")):
                return False, "server mengembalikan halaman HTML, bukan JS"
            if b"pyodide" not in head:
                return False, "signature Pyodide tidak ditemukan di awal file"
        elif name.endswith(".js"):
            with open(path, "rb") as f:
                head = f.read(200).lstrip().lower()
            if head.startswith((b"<!doctype html", b"<html")):
                return False, "server mengembalikan halaman HTML, bukan JS"
    except Exception as exc:
        return False, str(exc)
    return True, "OK"


def ensure_gzip(path, name):
    if not name.endswith(GZIP_EXTS):
        return
    gz_path = path + ".gz"
    if (
        not FORCE
        and os.path.isfile(gz_path)
        and os.path.getmtime(gz_path) >= os.path.getmtime(path)
    ):
        return
    gz_part = gz_path + ".part"
    try:
        with open(path, "rb") as src, gzip.open(gz_part, "wb", compresslevel=6) as dst:
            shutil.copyfileobj(src, dst)
        os.replace(gz_part, gz_path)
        orig_mb = os.path.getsize(path) / 1048576.0
        gz_mb = os.path.getsize(gz_path) / 1048576.0
        print(f"[GZIP]  {name}.gz ({orig_mb:.2f} MB -> {gz_mb:.2f} MB)")
    except Exception as exc:
        if os.path.exists(gz_part):
            os.remove(gz_part)
        print(f"[PERINGATAN] Gagal membuat {name}.gz: {exc}")


def download_one(name):
    dest = os.path.join(TARGET_DIR, name)
    part = dest + ".part"

    if not FORCE and os.path.isfile(dest):
        ok, reason = validate_file(dest, name)
        if ok:
            size_kb = os.path.getsize(dest) / 1024.0
            print(f"[SKIP]  {name} sudah lengkap & valid ({size_kb:.1f} KB)")
            ensure_gzip(dest, name)
            return True
        print(f"[ULANG] {name} tidak valid ({reason}), mengunduh ulang...")

    last_err = None
    for base in MIRRORS:
        url = base + name
        print(f"[UNDUH] {name} <- {url}")
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(req, timeout=90) as resp, open(part, "wb") as out:
                total_hdr = resp.headers.get("Content-Length")
                total_expected = int(total_hdr) if total_hdr and total_hdr.isdigit() else 0
                downloaded = 0
                last_pct = -1
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    out.write(chunk)
                    downloaded += len(chunk)
                    if total_expected > 0:
                        pct = int(downloaded * 100 / total_expected)
                        if pct >= last_pct + 10 or pct == 100:
                            last_pct = pct
                            print(f"   ... {pct:3d}% ({downloaded / 1048576:.2f} / {total_expected / 1048576:.2f} MB)")
                    elif downloaded % (512 * 1024) < 65536:
                        print(f"   ... {downloaded / 1048576:.2f} MB")

            if total_expected and downloaded != total_expected:
                raise IOError(
                    f"Unduhan terpotong: {downloaded} dari {total_expected} byte"
                )

            ok, reason = validate_file(part, name)
            if not ok:
                raise ValueError(f"Validasi gagal: {reason}")

            os.replace(part, dest)
            print(f"[OK]    {name} ({os.path.getsize(dest) / 1024:.1f} KB)")
            ensure_gzip(dest, name)
            return True
        except Exception as exc:
            last_err = exc
            if os.path.exists(part):
                os.remove(part)
            print(f"[GAGAL] {url} -> {exc}")

    print(f"[ERROR] Tidak dapat mengunduh {name}: {last_err}")
    return False


def main():
    os.makedirs(TARGET_DIR, exist_ok=True)
    print(f"Menyiapkan Pyodide v{VERSION} lokal di: {TARGET_DIR}")
    if FORCE:
        print("Mode --force aktif: mengunduh ulang semua file.")

    for name in FILES:
        if not download_one(name):
            print("\nUnduhan belum lengkap. Periksa koneksi internet lalu jalankan ulang skrip ini.")
            sys.exit(1)

    total_raw = sum(os.path.getsize(os.path.join(TARGET_DIR, f)) for f in FILES) / 1048576.0
    total_gz = sum(
        os.path.getsize(os.path.join(TARGET_DIR, f + ".gz"))
        if os.path.isfile(os.path.join(TARGET_DIR, f + ".gz"))
        else os.path.getsize(os.path.join(TARGET_DIR, f))
        for f in FILES
    ) / 1048576.0
    print(f"\nSELESAI! {len(FILES)} file inti Pyodide v{VERSION} ({total_raw:.2f} MB mentah / {total_gz:.2f} MB untuk file terkompresi) siap digunakan.")
    print("Sekarang jalankan: python server.py")


if __name__ == "__main__":
    main()
