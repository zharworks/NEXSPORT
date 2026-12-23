"""Local development server for NEXSPORT ESPN.

Run: python server.py [PORT] [--no-browser]
The server binds to 127.0.0.1 by default and supports local Pyodide assets,
pre-compressed gzip files, correct WASM MIME types, and browser caching.
"""

from __future__ import annotations

import mimetypes
import os
import sys
import webbrowser
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

ROOT = os.path.dirname(os.path.abspath(__file__))
PORT = 8000
for arg in sys.argv[1:]:
    if arg.isdigit():
        PORT = int(arg)
        break

EXT_MIME_MAP = {
    ".wasm": "application/wasm",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".py": "text/plain; charset=utf-8",
    ".zip": "application/zip",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
}
COMPRESSIBLE_EXTS = {
    ".js", ".mjs", ".json", ".py", ".css", ".html", ".htm", ".svg"
}

for extension, mime_type in EXT_MIME_MAP.items():
    mimetypes.add_type(mime_type, extension, strict=True)


class NexsportHandler(SimpleHTTPRequestHandler):
    """Serve project files with browser-friendly MIME and cache headers."""

    protocol_version = "HTTP/1.1"
    server_version = "NEXSPORT-LocalServer/4.0"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT, **kwargs)

    def guess_type(self, path: str) -> str:
        clean_path = urlsplit(path).path
        extension = os.path.splitext(clean_path)[1].lower()
        return EXT_MIME_MAP.get(extension, super().guess_type(path))

    def _request_path(self) -> str:
        return urlsplit(getattr(self, "path", "") or "").path

    def _is_pyodide_asset(self) -> bool:
        return self._request_path().startswith("/pyodide/")

    def end_headers(self) -> None:
        # Deliberately do not enable COOP/COEP: external club crests and photos
        # may otherwise be blocked by cross-origin isolation requirements.
        if self._is_pyodide_asset():
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
        else:
            self.send_header("Cache-Control", "no-store, must-revalidate")
            self.send_header("Pragma", "no-cache")
            self.send_header("Expires", "0")

        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        super().end_headers()

    def send_head(self):
        """Serve a fresh .gz sibling when supported and safe to do so."""
        clean_path = self._request_path()
        fs_path = self.translate_path(self.path)
        extension = os.path.splitext(clean_path)[1].lower()
        accept_encoding = (self.headers.get("Accept-Encoding") or "").lower()
        gzip_path = fs_path + ".gz"

        can_serve_gzip = (
            extension in COMPRESSIBLE_EXTS
            and "gzip" in accept_encoding
            and "Range" not in self.headers
            and os.path.isfile(fs_path)
            and os.path.isfile(gzip_path)
        )
        if can_serve_gzip:
            try:
                source_mtime = os.path.getmtime(fs_path)
                gzip_mtime = os.path.getmtime(gzip_path)
                if gzip_mtime >= source_mtime:
                    file_obj = open(gzip_path, "rb")
                    stat = os.fstat(file_obj.fileno())
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", self.guess_type(clean_path))
                    self.send_header("Content-Encoding", "gzip")
                    self.send_header("Vary", "Accept-Encoding")
                    self.send_header("Content-Length", str(stat.st_size))
                    self.send_header("Last-Modified", self.date_time_string(stat.st_mtime))
                    self.end_headers()
                    return file_obj
            except OSError:
                # Fall back to the original file if the compressed copy is
                # missing, stale, or cannot be opened.
                pass

        return super().send_head()

    def do_GET(self) -> None:
        if self._request_path() == "/favicon.ico":
            self.send_response(HTTPStatus.NO_CONTENT)
            self.end_headers()
            return
        super().do_GET()

    def log_message(self, format_string: str, *args) -> None:
        if not self._is_pyodide_asset():
            print(f"[HTTP] {self.address_string()} - {format_string % args}")


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def _pyodide_mode() -> str:
    wasm_path = os.path.join(ROOT, "pyodide", "pyodide.asm.wasm")
    gzip_path = wasm_path + ".gz"
    if os.path.isfile(wasm_path) and os.path.isfile(gzip_path):
        return "LOKAL (Pyodide siap, gzip tersedia)"
    if os.path.isfile(wasm_path):
        return "LOKAL (Pyodide siap, gzip belum tersedia)"
    return "CDN / belum diunduh (jalankan download_pyodide.py untuk mode offline)"


def main() -> int:
    if not 1 <= PORT <= 65535:
        print(f"Port tidak valid: {PORT}. Gunakan angka 1–65535.")
        return 2

    try:
        server = ReusableThreadingHTTPServer(("127.0.0.1", PORT), NexsportHandler)
    except OSError as exc:
        print(f"Gagal menjalankan server di port {PORT}: {exc}")
        print(f"Coba gunakan port lain, misalnya: python server.py {PORT + 1}")
        return 1

    url = f"http://127.0.0.1:{PORT}/"
    print("=" * 62)
    print(f"NEXSPORT server berjalan di : {url}")
    print(f"Folder proyek               : {ROOT}")
    print(f"Mode Pyodide                : {_pyodide_mode()}")
    print("Akses hanya dari perangkat ini (127.0.0.1).")
    print("Tekan Ctrl+C untuk menghentikan server.")
    print("=" * 62)

    if "--no-browser" not in sys.argv:
        try:
            webbrowser.open(url)
        except Exception:
            pass

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer dihentikan.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
