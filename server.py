import mimetypes
import json
import threading
from datetime import datetime, timezone
import os
import sys
import webbrowser
import socket
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
HOST = os.environ.get("NEXSPORT_HOST", "0.0.0.0")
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


CHAT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "community_messages.json")
CHAT_LOCK = threading.Lock()
CHAT_LIMIT = 5000


# Hak siar Indonesia: hanya pemetaan yang memiliki rujukan publik;
# API ini mengarahkan pengguna ke platform resmi, bukan mengambil/menyediakan stream.
BROADCAST_GUIDE_ID = {
    "EPL": {
        "competition": "Premier League", "season": "2025/26–2027/28",
        "providers": [{"name": "Vidio", "url": "https://www.vidio.com/categories/football", "type": "streaming", "availability": "platform-rights", "note": "EMTEK memegang hak siar Indonesia; ketersediaan laga dan paket mengikuti jadwal Vidio."},
                      {"name": "NEX Parabola", "url": "https://www.nexparabola.com/", "type": "tv", "availability": "platform-rights", "note": "Alternatif TV berbayar dalam jaringan EMTEK."}],
        "source": "Premier League broadcasters / EMTEK"
    },
    "LAL": {
        "competition": "LaLiga", "season": "2024/25–2026/27 (beIN APAC rights window)",
        "providers": [{"name": "beIN SPORTS CONNECT Indonesia", "url": "https://connect-id.beinsports.com/", "type": "streaming", "availability": "platform-rights", "note": "Periksa jadwal dan ketersediaan pertandingan untuk wilayah Indonesia."},
                      {"name": "Vidio", "url": "https://www.vidio.com/categories/football", "type": "streaming", "availability": "check-schedule", "note": "Periksa katalog/jadwal kompetisi sebelum menonton."}],
        "source": "beIN SPORTS / LaLiga rights announcement"
    },
    "UCL": {
        "competition": "UEFA Champions League", "season": "2025/26–2026/27",
        "providers": [{"name": "beIN SPORTS CONNECT Indonesia", "url": "https://connect-id.beinsports.com/", "type": "streaming", "availability": "platform-rights", "note": "Cek jadwal siaran untuk pertandingan yang dipilih."},
                      {"name": "Vidio", "url": "https://www.vidio.com/categories/football", "type": "streaming", "availability": "platform-rights", "note": "Paket/kanal tertentu mungkin memerlukan langganan."},
                      {"name": "SCTV", "url": "https://www.sctv.co.id/", "type": "free-tv", "availability": "selected-matches", "note": "Hanya pertandingan pilihan; bukan seluruh laga."}],
        "source": "UEFA / beIN SPORTS / EMTEK"
    },
    "UEL": {
        "competition": "UEFA Europa League", "season": "2024/25–2026/27",
        "providers": [{"name": "Vidio", "url": "https://www.vidio.com/categories/football", "type": "streaming", "availability": "selected-matches", "note": "Periksa pertandingan dan jadwal yang tersedia di katalog resmi."},
                      {"name": "SCTV", "url": "https://www.sctv.co.id/", "type": "free-tv", "availability": "selected-matches", "note": "Siaran pilihan jika dijadwalkan."}],
        "source": "EMTEK / UEFA sublicensing information"
    }
}

def broadcast_guide_payload(league, country="ID", event_id=None, home=None, away=None, kickoff=None):
    code = str(league or "").upper().strip()
    country = str(country or "ID").upper().strip()
    if country != "ID":
        return {"ok": True, "country": country, "league": code, "providers": [], "message": "Panduan penyiar untuk wilayah ini belum diverifikasi."}
    guide = BROADCAST_GUIDE_ID.get(code)
    match = {"home": str(home or ""), "away": str(away or ""), "kickoff": str(kickoff or "")}
    if not guide:
        return {"ok": True, "country": country, "league": code, "eventId": str(event_id or ""),
                "match": match, "providers": [], "matchAvailability": "unverified",
                "detection": {"status": "unverified", "label": "Belum terverifikasi", "confidence": "none",
                              "detail": "Kompetisi atau pemegang hak siar wilayah Indonesia belum ada dalam basis data."},
                "message": "Belum ada pemegang hak siar Indonesia yang terverifikasi di database NEXSPORT untuk kompetisi ini."}
    # Automatic detection is deliberately conservative: rights-holder mapping is not
    # proof that an individual fixture is actually scheduled on that service.
    detection = {"status": "schedule_unverified", "label": "Jadwal siaran belum ditemukan",
                 "confidence": "competition-level", "detail": "Hak/katalog kompetisi teridentifikasi. Jadwal untuk pertandingan ini belum dapat diverifikasi otomatis."}
    return {"ok": True, "country": country, "league": code, "competition": guide["competition"],
            "season": guide["season"], "eventId": str(event_id or ""), "match": match,
            "providers": guide["providers"], "source": guide["source"],
            "matchAvailability": "schedule_unverified", "detection": detection,
            "message": "Hak siar/katalog kompetisi teridentifikasi, tetapi jadwal pertandingan spesifik belum terverifikasi dari penyedia resmi."}

def _read_chat_messages():
    try:
        with open(CHAT_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []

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

    def _send_json(self, payload, status=HTTPStatus.OK):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        parsed = urlsplit(self.path)
        clean_path = parsed.path
        if clean_path == "/api/broadcast":
            q = parse_qs(parsed.query)
            payload = broadcast_guide_payload(
                q.get("league", [""])[0], q.get("country", ["ID"])[0],
                q.get("event", [""])[0], q.get("home", [""])[0],
                q.get("away", [""])[0], q.get("kickoff", [""])[0])
            self._send_json(payload)
            return
        if clean_path == "/api/chat":
            q = parse_qs(parsed.query)
            room = (q.get("room", ["live-general"])[0] or "live-general")[:100]
            msg_type = q.get("type", ["chat"])[0]
            if msg_type not in ("chat", "comment"):
                msg_type = "chat"
            with CHAT_LOCK:
                messages = [m for m in _read_chat_messages() if m.get("room") == room and m.get("type") == msg_type][-100:]
            self._send_json({"ok": True, "messages": messages})
            return
        if clean_path == "/favicon.ico":
            self.send_response(HTTPStatus.NO_CONTENT)
            self.end_headers()
            return
        super().do_GET()

    def do_POST(self):
        if urlsplit(self.path).path != "/api/chat":
            self._send_json({"ok": False, "error": "Endpoint tidak ditemukan."}, HTTPStatus.NOT_FOUND)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length < 2 or length > 4096:
                raise ValueError("Ukuran pesan tidak valid.")
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            room = str(payload.get("room", "live-general"))[:100].strip()
            msg_type = str(payload.get("type", "chat"))
            author = " ".join(str(payload.get("author", "")).split())[:28]
            message = str(payload.get("message", "")).strip()[:600]
            if not room or msg_type not in ("chat", "comment") or not author or not message:
                raise ValueError("Nama, pesan, ruang, dan tipe diskusi wajib diisi.")
            item = {"id": str(int(datetime.now(timezone.utc).timestamp() * 1000)), "room": room,
                    "type": msg_type, "author": author, "message": message,
                    "createdAt": datetime.now(timezone.utc).isoformat()}
            with CHAT_LOCK:
                messages = _read_chat_messages()
                messages.append(item)
                messages = messages[-CHAT_LIMIT:]
                temp = CHAT_FILE + ".tmp"
                with open(temp, "w", encoding="utf-8") as f:
                    json.dump(messages, f, ensure_ascii=False)
                os.replace(temp, CHAT_FILE)
            self._send_json({"ok": True, "message": item}, HTTPStatus.CREATED)
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            self._send_json({"ok": False, "error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except OSError:
            self._send_json({"ok": False, "error": "Gagal menyimpan pesan di server."}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def log_message(self, format, *args):
        if not self._is_pyodide_asset():
            print(f"[HTTP] {self.address_string()} - {format % args}")


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    try:
        server = ReusableThreadingHTTPServer((HOST, PORT), NexsportHandler)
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
    lan_ip = ""
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect(("8.8.8.8", 80))
        lan_ip = probe.getsockname()[0]
        probe.close()
    except OSError:
        pass
    print("=" * 60)
    print(f"NEXSPORT server berjalan di {url}")
    if lan_ip:
        print(f"Akses dari HP/perangkat lain di Wi-Fi yang sama: http://{lan_ip}:{PORT}/")
    print("Server listen pada semua interface jaringan (0.0.0.0).")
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
