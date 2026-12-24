import mimetypes
import os
import sys
import webbrowser
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
ROOT = os.path.dirname(os.path.abspath(__file__))

EXT_MIME_MAP = {
    ".wasm": "application/wasm",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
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
}

COMPRESSIBLE_EXTS = {".wasm", ".js", ".mjs", ".json", ".py", ".css", ".html", ".svg"}

for ext, mime in EXT_MIME_MAP.items():
    mimetypes.add_type(mime, ext)


class NexsportHandler(SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT, **kwargs)

    def guess_type(self, path):
        clean_path = urlsplit(path).path
        _, ext = os.path.splitext(clean_path)
        ext_lower = ext.lower()
        if ext_lower in EXT_MIME_MAP:
            return EXT_MIME_MAP[ext_lower]
        return super().guess_type(path)

    def _is_pyodide_asset(self):
        return urlsplit(getattr(self, "path", "") or "").path.startswith("/pyodide/")

    def end_headers(self):
        # File Pyodide lokal di-cache permanen agar reload berikutnya instan.
        # Sengaja TANPA header COOP/COEP require-corp agar logo/foto ESPN tetap tampil.
        if self._is_pyodide_asset():
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
        else:
            self.send_header("Cache-Control", "no-store, must-revalidate")
            self.send_header("Pragma", "no-cache")
            self.send_header("Expires", "0")
        super().end_headers()

    def send_head(self):
        clean_path = urlsplit(self.path).path
        fs_path = self.translate_path(self.path)
        _, ext = os.path.splitext(clean_path)
        accept_enc = (self.headers.get("Accept-Encoding") or "").lower()
        gz_path = fs_path + ".gz"

        if (
            ext.lower() in COMPRESSIBLE_EXTS
            and "gzip" in accept_enc
            and not self.headers.get("Range")
            and os.path.isfile(fs_path)
            and os.path.isfile(gz_path)
            and os.path.getmtime(gz_path) >= os.path.getmtime(fs_path)
        ):
            f = None
            try:
                f = open(gz_path, "rb")
                fs = os.fstat(f.fileno())
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", self.guess_type(clean_path))
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Vary", "Accept-Encoding")
                self.send_header("Content-Length", str(fs.st_size))
                self.send_header("Last-Modified", self.date_time_string(fs.st_mtime))
                self.end_headers()
                return f
            except OSError:
                if f:
                    f.close()
        return super().send_head()

    def do_GET(self):
        clean_path = urlsplit(self.path).path
        if clean_path == "/favicon.ico":
            self.send_response(HTTPStatus.NO_CONTENT)
            self.end_headers()
            return
        super().do_GET()

    def log_message(self, format, *args):
        if not self._is_pyodide_asset():
            print(f"[HTTP] {self.address_string()} - {format % args}")


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    try:
        server = ReusableThreadingHTTPServer(("127.0.0.1", PORT), NexsportHandler)
    except OSError as exc:
        print(f"Gagal menjalankan server di port {PORT}: {exc}")
        print(f"Coba gunakan port lain, misalnya: python server.py {PORT + 1}")
        sys.exit(1)

    local_wasm = os.path.join(ROOT, "pyodide", "pyodide.asm.wasm")
    local_gz = local_wasm + ".gz"
    if os.path.isfile(local_wasm) and os.path.isfile(local_gz):
        mode_label = "LOKAL (./pyodide/ siap, gzip aktif)"
    elif os.path.isfile(local_wasm):
        mode_label = "LOKAL (./pyodide/ siap, jalankan download_pyodide.py untuk membuat .gz)"
    else:
        mode_label = "CDN (jalankan download_pyodide.py untuk mode offline)"

    url = f"http://127.0.0.1:{PORT}/"
    print("=" * 60)
    print(f"NEXSPORT server berjalan di {url}")
    print(f"Folder aktif : {ROOT}")
    print(f"Mode Pyodide : {mode_label}")
    print("Tekan Ctrl+C untuk menghentikan server.")
    print("=" * 60)

    if "--no-browser" not in sys.argv:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer dihentikan.")
        server.server_close()
