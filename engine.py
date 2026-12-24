import json
import math
import re
import unicodedata
from bisect import bisect_left
from datetime import datetime, timezone, timedelta

ENGINE_VERSION = "3.5.0-pyodide"

# Kompetisi klub dunia (kompetisi wanita tidak disertakan).
ACTIVE_LEAGUES = [
    {"code": "EPL", "name": "Premier League", "slug": "eng.1", "color": "#a855f7"},
    {"code": "LAL", "name": "La Liga", "slug": "esp.1", "color": "#f97316"},
    {"code": "SA",  "name": "Serie A", "slug": "ita.1", "color": "#3b82f6"},
    {"code": "BUN", "name": "Bundesliga", "slug": "ger.1", "color": "#ef4444"},
    {"code": "L1",  "name": "Ligue 1", "slug": "fra.1", "color": "#06b6d4"},
    {"code": "UCL", "name": "UEFA Champions League", "slug": "uefa.champions", "color": "#60a5fa"},
    {"code": "UEL", "name": "UEFA Europa League", "slug": "uefa.europa", "color": "#fb923c"},
    {"code": "MLS", "name": "Major League Soccer", "slug": "usa.1", "color": "#0ea5e9"},
    {"code": "SPL", "name": "Saudi Pro League", "slug": "ksa.1", "color": "#22c55e"},
    {"code": "POR", "name": "Liga Portugal", "slug": "por.1", "color": "#16a34a"},
    {"code": "ERE", "name": "Eredivisie", "slug": "ned.1", "color": "#f97316"},
    {"code": "BRA", "name": "Brasileirão Série A", "slug": "bra.1", "color": "#eab308"},
    {"code": "ARG", "name": "Liga Profesional Argentina", "slug": "arg.1", "color": "#38bdf8"},
    {"code": "JPN", "name": "J1 League", "slug": "jpn.1", "color": "#ef4444"},
]

DOMESTIC_LEAGUE_CODES = ("EPL", "LAL", "SA", "BUN", "L1", "MLS", "SPL", "POR", "ERE", "BRA", "ARG", "JPN")
LEAGUE_MAP = {item["code"]: item for item in ACTIVE_LEAGUES}
WIB = timezone(timedelta(hours=7))

ALL_POSITIONS = [
    "GK", "LB", "RB", "CB",
    "DMF", "LMF", "RMF", "CMF", "AMF",
    "LWF", "RWF", "CF", "SS", "ST",
]

EDITABLE_CLUB_FIELDS = {
    "president", "owner", "coach", "manager",
    "sponsor", "shirt_supplier", "stadium", "capacity",
    "city", "country", "founded", "nickname", "assistant_coach", "kit_manufacturer",
}

# Override lokal (dari overrides.json & edit langsung di aplikasi)
CLUB_OVERRIDES = {}
CLUB_OVERRIDE_ALIASES = {}
CLUB_OVERRIDE_AMBIGUOUS = set()
PLAYER_POS_OVERRIDES = {}

STATE = {
    "teams": {},             # team_id -> dict profil klub
    "logos": {},             # team_id -> url logo klub
    "league_logos": {},      # league_code -> url logo liga
    "rosters_by_team": {},   # team_id -> list pemain ternormalisasi
    "learned_positions": {}, # normalized player id/name -> pos_code (dari lineup summary ESPN)
    "matches": {},           # event_id -> dict laga
    "standings": {},         # league_code -> list group klasemen
    "summaries": {},         # event_id -> dict analisis summary
    "last_sync": None,
}


def _norm_key(s):
    """Normalisasi lowercase tanpa aksen/diakritik agar pencocokan nama akurat."""
    if s is None:
        return ""
    txt = unicodedata.normalize("NFKD", str(s))
    txt = "".join(ch for ch in txt if not unicodedata.combining(ch))
    txt = txt.lower().strip()
    txt = re.sub(r"['’`]", "", txt)
    txt = re.sub(r"[-_./]+", " ", txt)
    txt = re.sub(r"\s+", " ", txt)
    return txt


# Database posisi taktis bawaan untuk mengatasi keterbatasan API roster ESPN gratis
# yang sering hanya mengembalikan kategori umum ("Defender", "Midfielder", "Forward").
# Semua key dinormalisasi otomatis tanpa aksen.
_RAW_KNOWN_PLAYER_POSITIONS = {
    # --- REAL MADRID & LA LIGA ---
    "Thibaut Courtois": "GK", "Andriy Lunin": "GK", "Sergio Mestre": "GK",
    "Javier Navarro": "GK", "Illia Voloshyn": "GK",
    "Raul Asencio": "CB", "Eder Militao": "CB", "Dean Huijsen": "CB",
    "Trent Alexander-Arnold": "RB", "Ibrahima Konate": "CB", "Marc Cucurella": "LB",
    "Alvaro Carreras": "LB", "Antonio Rudiger": "CB", "Ferland Mendy": "LB",
    "Denzel Dumfries": "RB", "Jesus Fortea": "RB", "Joan Martinez": "CB",
    "Dani Carvajal": "RB", "David Alaba": "CB", "Fran Garcia": "LB",
    "Lucas Vazquez": "RB", "Jesus Vallejo": "CB",
    "Jude Bellingham": "AMF", "Eduardo Camavinga": "CMF", "Federico Valverde": "CMF",
    "Aurelien Tchouameni": "DMF", "Arda Guler": "AMF", "Bernardo Silva": "AMF",
    "Brahim Diaz": "AMF", "Luka Modric": "CMF", "Dani Ceballos": "CMF",
    "Franco Mastantuono": "RWF", "Kylian Mbappe": "ST", "Vinicius Junior": "LWF",
    "Vinicius Jr": "LWF", "Rodrygo": "RWF", "Rodrygo Goes": "RWF",
    "Endrick": "CF", "Gonzalo Garcia": "CF", "Joselu": "ST",

    # Barcelona
    "Marc-Andre ter Stegen": "GK", "Wojciech Szczesny": "GK", "Inaki Pena": "GK", "Joan Garcia": "GK",
    "Jules Kounde": "RB", "Pau Cubarsi": "CB", "Ronald Araujo": "CB", "Inigo Martinez": "CB",
    "Alejandro Balde": "LB", "Andreas Christensen": "CB", "Eric Garcia": "CB",
    "Gerard Martin": "LB", "Hector Fort": "RB",
    "Frenkie de Jong": "CMF", "Pedri": "CMF", "Gavi": "CMF", "Dani Olmo": "AMF",
    "Fermin Lopez": "AMF", "Marc Casado": "DMF", "Marc Bernal": "DMF",
    "Lamine Yamal": "RWF", "Raphinha": "LWF", "Robert Lewandowski": "ST",
    "Ferran Torres": "LWF", "Ansu Fati": "LWF", "Pau Victor": "CF", "Marcus Rashford": "LWF",

    # Atletico Madrid & La Liga lainnya
    "Jan Oblak": "GK", "Juan Musso": "GK", "Unai Simon": "GK", "Giorgi Mamardashvili": "GK",
    "Nahuel Molina": "RB", "Jose Maria Gimenez": "CB", "Robin Le Normand": "CB",
    "Clement Lenglet": "CB", "Javi Galan": "LB", "Reinildo Mandava": "LB",
    "Marcos Llorente": "RMF", "Rodrigo De Paul": "CMF", "Koke": "DMF", "Pablo Barrios": "CMF",
    "Conor Gallagher": "CMF", "Samuel Lino": "LMF", "Alex Baena": "AMF",
    "Antoine Griezmann": "SS", "Julian Alvarez": "CF", "Alexander Sorloth": "ST",
    "Giuliano Simeone": "RMF", "Angel Correa": "SS",
    "Nico Williams": "LWF", "Inaki Williams": "RWF", "Oihan Sancet": "AMF",
    "Martin Zubimendi": "DMF", "Takefusa Kubo": "RWF", "Mikel Oyarzabal": "CF",
    "Isco": "AMF", "Antony": "RWF", "Ayoze Perez": "CF", "Gerard Moreno": "CF",

    # --- PREMIER LEAGUE ---
    # Arsenal
    "David Raya": "GK", "Neto": "GK", "Kepa Arrizabalaga": "GK",
    "Ben White": "RB", "Jurrien Timber": "RB", "William Saliba": "CB",
    "Gabriel Magalhaes": "CB", "Riccardo Calafiori": "LB", "Myles Lewis-Skelly": "LB",
    "Jakub Kiwior": "CB", "Oleksandr Zinchenko": "LB", "Takehiro Tomiyasu": "RB",
    "Declan Rice": "DMF", "Thomas Partey": "DMF", "Martin Odegaard": "AMF",
    "Mikel Merino": "CMF", "Jorginho": "DMF", "Ethan Nwaneri": "AMF",
    "Bukayo Saka": "RWF", "Gabriel Martinelli": "LWF", "Leandro Trossard": "LWF",
    "Kai Havertz": "CF", "Gabriel Jesus": "CF", "Viktor Gyokeres": "ST",
    "Noni Madueke": "RWF", "Eberechi Eze": "AMF",

    # Manchester City
    "Ederson": "GK", "Stefan Ortega": "GK", "Gianluigi Donnarumma": "GK", "James Trafford": "GK",

    # OPSIONAL: Tempelkan sisa isi _RAW_KNOWN_PLAYER_POSITIONS (baris 116-249
    # dari engine.py.txt lama) tepat di bawah komentar ini.
}

KNOWN_PLAYER_POSITIONS = {
    _norm_key(k): v for k, v in _RAW_KNOWN_PLAYER_POSITIONS.items()
    if v in ALL_POSITIONS
}


# ---------- LINEAR SVM ----------
class LinearSVM:
    def __init__(self, n_features):
        self.w = [0.0] * n_features
        self.b = 0.0
        self.means = [0.0] * n_features
        self.stds = [1.0] * n_features

    def fit(self, X, y, lr=0.04, reg=0.015, epochs=120):
        n = len(X)
        if n == 0:
            return
        d = len(X[0])
        self.means = [sum(row[j] for row in X) / n for j in range(d)]
        self.stds = []
        for j in range(d):
            var = sum((row[j] - self.means[j]) ** 2 for row in X) / n
            self.stds.append(math.sqrt(var) if var > 1e-8 else 1.0)
        Xn = [[(row[j] - self.means[j]) / self.stds[j] for j in range(d)] for row in X]
        self.w = [0.0] * d
        self.b = 0.0
        for _ in range(epochs):
            for i in range(n):
                xi = Xn[i]
                yi = y[i]
                margin = yi * (sum(self.w[j] * xi[j] for j in range(d)) + self.b)
                if margin < 1.0:
                    for j in range(d):
                        self.w[j] += lr * (yi * xi[j] - reg * self.w[j])
                    self.b += lr * yi * 0.4
                else:
                    for j in range(d):
                        self.w[j] -= lr * reg * self.w[j]

    def decision(self, x):
        d = len(self.w)
        xn = [(x[j] - self.means[j]) / self.stds[j] for j in range(d)]
        score = sum(self.w[j] * xn[j] for j in range(d)) + self.b
        contribs = [self.w[j] * xn[j] for j in range(d)]
        return score, contribs


_SVM_TRAIN_X = [
    [14, 8, 5, 4, 2, 2, 8], [10, 6, 4, 3, 1, 1, 6], [6, 5, 3, 2, 0, 1, 4],
    [18, 10, 6, 6, 3, 3, 11], [-2, 4, 3, 2, 1, 1, 1], [8, 7, 2, 4, -1, 1, 5],
    [12, 9, 5, 5, 2, 2, 7], [4, 2, 2, 1, 1, 1, 3], [2, 3, 2, 1, 0, 0.5, 2],
    [9, 4, 3, 3, 2, 0, 6], [15, 7, 4, 5, 2, 1, 9], [-4, 5, 3, 1, 2, 2, -1],
    [-14, -8, -5, -4, -2, -2, -8], [-10, -6, -4, -3, -1, -1, -6], [-6, -5, -3, -2, 0, -1, -4],
    [-18, -10, -6, -6, -3, -3, -11], [2, -4, -3, -2, -1, -1, -1], [-8, -7, -2, -4, 1, -1, -5],
    [-12, -9, -5, -5, -2, -2, -7], [-4, -2, -2, -1, -1, -1, -3], [-2, -3, -2, -1, 0, -0.5, -2],
    [-9, -4, -3, -3, -2, 0, -6], [-15, -7, -4, -5, -2, -1, -9], [4, -5, -3, -1, -2, -2, 1],
]
_SVM_TRAIN_Y = [1] * 12 + [-1] * 12
_SVM_LABELS = [
    "Penguasaan Bola", "Total Tembakan", "Shot On Target",
    "Sepak Pojok", "Disiplin / Pelanggaran", "Margin Skor", "Akurasi Operan",
]

SVM_MODEL = LinearSVM(7)
SVM_MODEL.fit(_SVM_TRAIN_X, _SVM_TRAIN_Y)


# ---------- HELPERS ----------
def _safe_load(raw):
    if raw is None or raw == "":
        return {}
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(raw)
    except Exception:
        return {}


def _safe_load_dict(raw):
    data = _safe_load(raw)
    return data if isinstance(data, dict) else {}


def _to_num(val, default=0.0):
    if val is None or isinstance(val, bool):
        return default
    if isinstance(val, (int, float)):
        f = float(val)
        return default if (math.isnan(f) or math.isinf(f)) else f
    s = str(val).strip().replace("%", "").replace(",", "")
    if not s or s == "-":
        return default
    try:
        f = float(s)
        return default if (math.isnan(f) or math.isinf(f)) else f
    except Exception:
        if "/" in s:
            try:
                f = float(s.split("/")[0].strip())
                return default if (math.isnan(f) or math.isinf(f)) else f
            except Exception:
                return default
        return default


def _to_int(val, default=0):
    try:
        return int(round(_to_num(val, float(default))))
    except Exception:
        return default


def _extract_logo(obj):
    if not isinstance(obj, dict):
        return ""
    if obj.get("logo"):
        return str(obj["logo"])
    logos = obj.get("logos") or []
    if isinstance(logos, list):
        for lg in logos:
            if isinstance(lg, dict) and lg.get("href"):
                rels = lg.get("rel") or []
                if "default" in rels and "dark" not in rels:
                    return str(lg["href"])
        for lg in logos:
            if isinstance(lg, dict) and lg.get("href"):
                return str(lg["href"])
    return ""


def _norm_color(c, fallback="#dd0000"):
    if not c:
        return fallback
    s = str(c).strip().lstrip("#")
    if len(s) in (3, 6):
        try:
            int(s, 16)
            return "#" + s
        except Exception:
            return fallback
    return fallback


def _parse_minute(val):
    if val is None:
        return 0
    s = str(val).replace("'", "").replace("’", "").strip()
    if not s:
        return 0
    if "+" in s:
        parts = s.split("+")
        try:
            base = int(float(parts[0]))
            extra = max(0, min(15, int(float(parts[1]))))
            return max(0, min(150, base + extra))
        except Exception:
            return 0
    try:
        return max(0, min(150, int(float(s.split(":")[0]))))
    except Exception:
        return 0


def _iso_ts(iso_str):
    if not iso_str:
        return 0.0
    try:
        return datetime.fromisoformat(str(iso_str).replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0


def _format_wib(iso_str):
    if not iso_str:
        return "-"
    try:
        dt = datetime.fromisoformat(str(iso_str).replace("Z", "+00:00")).astimezone(WIB)
        return dt.strftime("%d/%m %H:%M WIB")
    except Exception:
        return str(iso_str)


def _match_sort_key(m):
    st = m.get("state")
    rank = {"in": 0, "post": 1, "pre": 2}.get(st, 9)
    ts = _iso_ts(m.get("date"))
    return (rank, -ts if st == "post" else ts)


def _det_seed(s):
    h = 17
    for ch in str(s):
        h = (h * 31 + ord(ch)) % 1000003
    return h


def _pseudo_rand(seed, idx):
    x = math.sin(seed * 0.001 + idx * 12.9898) * 43758.5453
    return x - math.floor(x)


# Pemetaan 14 posisi taktis
_EXACT_POS_MAP = {
    "GK": "GK", "G": "GK", "GOALKEEPER": "GK", "KEEPER": "GK", "GOALIE": "GK",
    "LB": "LB", "LEFT BACK": "LB", "LEFT-BACK": "LB", "LWB": "LB", "LEFT WING-BACK": "LB",
    "LEFT WINGBACK": "LB", "LEFT DEFENDER": "LB", "LEFT FULL-BACK": "LB", "LEFT FULLBACK": "LB",
    "RB": "RB", "RIGHT BACK": "RB", "RIGHT-BACK": "RB", "RWB": "RB", "RIGHT WING-BACK": "RB",
    "RIGHT WINGBACK": "RB", "RIGHT DEFENDER": "RB", "RIGHT FULL-BACK": "RB", "RIGHT FULLBACK": "RB",
    "CB": "CB", "CD": "CB", "SW": "CB", "CENTER BACK": "CB", "CENTRE-BACK": "CB",
    "CENTRE BACK": "CB", "CENTER-BACK": "CB", "CENTRAL DEFENDER": "CB", "SWEEPER": "CB",
    "CDL": "CB", "CDR": "CB", "LCB": "CB", "RCB": "CB",
    "DMF": "DMF", "DM": "DMF", "CDM": "DMF", "DEFENSIVE MIDFIELDER": "DMF",
    "DEFENSIVE MIDFIELD": "DMF", "HOLDING MIDFIELDER": "DMF", "ANCHOR": "DMF",
    "CMF": "CMF", "CM": "CMF", "CENTRAL MIDFIELDER": "CMF", "CENTRAL MIDFIELD": "CMF",
    "CENTER MIDFIELDER": "CMF", "LCM": "CMF", "RCM": "CMF",
    "LMF": "LMF", "LM": "LMF", "LEFT MIDFIELDER": "LMF", "LEFT MIDFIELD": "LMF",
    "RMF": "RMF", "RM": "RMF", "RIGHT MIDFIELDER": "RMF", "RIGHT MIDFIELD": "RMF",
    "AMF": "AMF", "AM": "AMF", "CAM": "AMF", "ATTACKING MIDFIELDER": "AMF",
    "ATTACKING MIDFIELD": "AMF", "PLAYMAKER": "AMF", "LAM": "AMF", "RAM": "AMF",
    "LWF": "LWF", "LW": "LWF", "LF": "LWF", "LEFT WINGER": "LWF", "LEFT WING": "LWF",
    "LEFT FORWARD": "LWF",
    "RWF": "RWF", "RW": "RWF", "RF": "RWF", "RIGHT WINGER": "RWF", "RIGHT WING": "RWF",
    "RIGHT FORWARD": "RWF",
    "CF": "CF", "CENTRE-FORWARD": "CF", "CENTRE FORWARD": "CF", "CENTER FORWARD": "CF",
    "CENTER-FORWARD": "CF",
    "SS": "SS", "SECOND STRIKER": "SS", "SHADOW STRIKER": "SS", "SUPPORT STRIKER": "SS",
    "ST": "ST", "STRIKER": "ST", "LCF": "ST", "RCF": "ST",
}

# Kategori luas ESPN bukan posisi taktis. Jangan mengubah Defender menjadi CB,
# Midfielder menjadi CMF, atau Forward menjadi ST tanpa bukti posisi spesifik.
_GENERIC_POS_MAP = {
    "D": "UNK", "DF": "UNK", "DEF": "UNK", "DEFENDER": "UNK", "DEFENSE": "UNK",
    "M": "UNK", "MF": "UNK", "MID": "UNK", "MIDFIELDER": "UNK", "MIDFIELD": "UNK",
    "F": "UNK", "FW": "UNK", "FWD": "UNK", "A": "UNK", "ATT": "UNK", "FORWARD": "UNK",
    "ATTACKER": "UNK", "ATTACK": "UNK",
}

_POS_GROUP = {
    "GK": "G",
    "LB": "D", "RB": "D", "CB": "D",
    "DMF": "M", "CMF": "M", "LMF": "M", "RMF": "M", "AMF": "M",
    "LWF": "F", "RWF": "F", "CF": "F", "SS": "F", "ST": "F",
}


def _collect_raw_pos_candidates(obj, grp_pos=""):
    cands = []
    if not isinstance(obj, dict):
        return cands
    pos_obj = obj.get("position")
    if isinstance(pos_obj, str):
        cands.append(pos_obj)
    elif isinstance(pos_obj, dict):
        for k in ("displayName", "name", "slug", "abbreviation", "shortName"):
            v = str(pos_obj.get(k) or "").strip()
            if v:
                cands.append(v)
    for field in ("defaultPosition", "subPosition", "role"):
        val = obj.get(field)
        if isinstance(val, str) and val.strip():
            cands.append(val.strip())
        elif isinstance(val, dict):
            for k in ("displayName", "name", "abbreviation", "slug"):
                v = str(val.get(k) or "").strip()
                if v:
                    cands.append(v)
    positions_arr = obj.get("positions")
    if isinstance(positions_arr, list):
        for po in positions_arr:
            if isinstance(po, str) and po.strip():
                cands.append(po.strip())
            elif isinstance(po, dict):
                for k in ("displayName", "name", "abbreviation", "slug"):
                    v = str(po.get(k) or "").strip()
                    if v:
                        cands.append(v)
    if grp_pos:
        cands.append(str(grp_pos).strip())
    return cands


def _extract_exact_pos_from_cands(cands):
    for c in cands:
        key = str(c or "").strip().upper().replace("_", " ")
        if key in _EXACT_POS_MAP:
            return _EXACT_POS_MAP[key]
        slug_key = key.replace("-", " ")
        if slug_key in _EXACT_POS_MAP:
            return _EXACT_POS_MAP[slug_key]
    return ""


def _extract_generic_pos_from_cands(cands):
    for c in cands:
        key = str(c or "").strip().upper().replace("-", " ")
        if key in _GENERIC_POS_MAP:
            return _GENERIC_POS_MAP[key]
    return ""


def _normalize_position(raw_abbr="", raw_name="", athlete_id="", full_name="", extra_cands=None):
    id_key = str(athlete_id or "").strip().lower()
    name_key = _norm_key(full_name)

    # 1. User overrides (overrides.json / edit manual)
    for k in (id_key, name_key):
        if k and k in PLAYER_POS_OVERRIDES:
            ov = str(PLAYER_POS_OVERRIDES[k]).upper().strip()
            if ov in ALL_POSITIONS:
                return ov, True, "override"

    cands = [raw_name, raw_abbr] + (list(extra_cands) if extra_cands else [])

    # 2. Posisi taktis spesifik langsung dari ESPN
    espn_exact = _extract_exact_pos_from_cands(cands)
    if espn_exact:
        return espn_exact, True, "espn"

    gen_pos = _extract_generic_pos_from_cands(cands)
    gen_group = _POS_GROUP.get(gen_pos, "") if gen_pos else ""

    # 3. Posisi yang dipelajari dari lineup summary ESPN
    for k in (id_key, name_key):
        if k and k in STATE["learned_positions"]:
            lp = STATE["learned_positions"][k]
            if lp in ALL_POSITIONS:
                if gen_group == "G" and lp != "GK":
                    continue
                if gen_group in ("D", "M", "F") and lp == "GK":
                    continue
                return lp, True, "espn-match"

    # 4. Database posisi taktis bawaan
    if name_key and name_key in KNOWN_PLAYER_POSITIONS:
        kp = KNOWN_PLAYER_POSITIONS[name_key]
        if kp in ALL_POSITIONS:
            if not (gen_group == "G" and kp != "GK") and not (gen_group in ("D", "M", "F") and kp == "GK"):
                return kp, True, "database"

    # 5. Fallback umum dari ESPN
    if gen_pos:
        return gen_pos, False, "generic"
    return "UNK", False, "unverified"


# ---------- OVERRIDE MATCHING (AMAN & ISOLASI WCL) ----------
def _rebuild_override_aliases():
    CLUB_OVERRIDE_ALIASES.clear()
    CLUB_OVERRIDE_AMBIGUOUS.clear()
    alias_owner = {}
    for main_key, ov in CLUB_OVERRIDES.items():
        if not isinstance(ov, dict):
            continue
        raw_names = []
        if ov.get("name"):
            raw_names.append(ov.get("name"))
        aliases_val = ov.get("aliases")
        if isinstance(aliases_val, (list, tuple)):
            raw_names.extend(a for a in aliases_val if a)
        elif isinstance(aliases_val, str) and aliases_val.strip():
            raw_names.append(aliases_val.strip())

        seen_local = set()
        for rn in raw_names:
            ak = _norm_key(rn)
            if not ak or ak in seen_local:
                continue
            seen_local.add(ak)
            if ak in CLUB_OVERRIDE_AMBIGUOUS:
                continue
            if ak in alias_owner and alias_owner[ak] != main_key:
                CLUB_OVERRIDE_AMBIGUOUS.add(ak)
                CLUB_OVERRIDE_ALIASES.pop(ak, None)
            else:
                alias_owner[ak] = main_key
                CLUB_OVERRIDE_ALIASES[ak] = ov


def _apply_club_override(rec):
    tid = _norm_key(rec.get("id"))
    name_key = _norm_key(rec.get("name"))
    short_key = _norm_key(rec.get("shortName"))
    abbr_key = _norm_key(rec.get("abbr"))
    league_code = str(rec.get("league") or "").strip()
    league_slug = LEAGUE_MAP.get(league_code, {}).get("slug", "").lower()

    # Urutan prioritas: umum -> spesifik agar override ID / slug:ID selalu menang
    matched = []
    seen_ids = set()

    def _push(ov):
        if isinstance(ov, dict) and id(ov) not in seen_ids:
            seen_ids.add(id(ov))
            matched.append(ov)

    # 1. Singkatan klub (hindari kode pendek ambigu)
    if abbr_key and len(abbr_key) >= 2:
        if abbr_key in CLUB_OVERRIDES:
            _push(CLUB_OVERRIDES[abbr_key])
        elif abbr_key in CLUB_OVERRIDE_ALIASES:
            _push(CLUB_OVERRIDE_ALIASES[abbr_key])

    # 2. Alias unik dari ov["name"] / ov["aliases"]
    for k in (short_key, name_key):
        if k and k in CLUB_OVERRIDE_ALIASES:
            _push(CLUB_OVERRIDE_ALIASES[k])

    # 3. Kunci utama di CLUB_OVERRIDES
    for k in (short_key, name_key):
        if k and k in CLUB_OVERRIDES:
            _push(CLUB_OVERRIDES[k])

    # 4. Kunci ID / slug:ID (paling spesifik)
    if tid:
        for k, ov in CLUB_OVERRIDES.items():
            if k.endswith(f":{tid}"):
                _push(ov)
        if tid in CLUB_OVERRIDES:
            _push(CLUB_OVERRIDES[tid])
        if league_slug and f"{league_slug}:{tid}" in CLUB_OVERRIDES:
            _push(CLUB_OVERRIDES[f"{league_slug}:{tid}"])

    if not matched:
        return rec

    field_aliases = {
        "sponsor": ("sponsor", "kit_sponsor"),
        "assistant_coach": ("assistant_coach", "assistantCoach"),
        "kit_manufacturer": ("kit_manufacturer", "kitManufacturer", "shirt_supplier", "apparel_manufacturer"),
        "stadium": ("stadium", "venue"),
        "capacity": ("capacity",),
        "city": ("city",),
        "country": ("country",),
        "founded": ("founded",),
        "nickname": ("nickname",),
        "shirt_supplier": ("shirt_supplier",),
        "president": ("president", "chairman"),
        "owner": ("owner",),
    }

    team_lgs = {str(x).upper() for x in (rec.get("leagues") or []) if x}
    if not team_lgs and league_code:
        team_lgs.add(league_code.upper())
    is_wcl_only = (team_lgs == {"WCL"})

    rec.setdefault("fieldSources", {})
    for ov in matched:
        ov_lgs_raw = ov.get("leagues") or []
        ov_lgs_upper = {str(x).upper() for x in ov_lgs_raw if x} if isinstance(ov_lgs_raw, (list, tuple, set)) else set()

        # Tim khusus WCL tidak boleh tertimpa pelatih tim putra atau field yang sudah terisi
        if is_wcl_only and ov_lgs_upper and "WCL" not in ov_lgs_upper:
            for field in (
                "president", "owner", "stadium", "capacity", "city",
                "country", "founded", "nickname", "sponsor", "shirt_supplier",
            ):
                val = next((str(ov.get(fk) or "").strip() for fk in field_aliases[field] if str(ov.get(fk) or "").strip()), "")
                if val and not rec.get(field):
                    rec[field] = val
                    rec["fieldSources"][field] = "Referensi lokal; perlu verifikasi musim berjalan"
                    if field == "stadium":
                        rec["venue"] = val
            continue

        for field, fk_tuple in field_aliases.items():
            # Data detail/venue dari ESPN yang baru disinkronkan mengalahkan snapshot lokal.
            current_source = str((rec.get("fieldSources") or {}).get(field) or "")
            if current_source.startswith("ESPN"):
                continue
            val = next((str(ov.get(fk) or "").strip() for fk in fk_tuple if str(ov.get(fk) or "").strip()), "")
            if val:
                rec[field] = val
                rec["fieldSources"][field] = "Referensi lokal; perlu verifikasi musim berjalan"
                if field == "stadium":
                    rec["venue"] = val
                if field == "kit_manufacturer":
                    rec["shirt_supplier"] = val

        # Coach/manager tidak diambil dari overrides statis: daftar tersebut dapat
        # tertinggal antar musim. Gunakan data ESPN terbaru; jika kosong, tampilkan
        # belum tersedia daripada mengarang/mengulang nama pelatih lama.
    return rec


def _extract_assistant_coach(data):
    """Ambil asisten hanya jika role/title secara eksplisit menyebut assistant."""
    if not isinstance(data, dict):
        return ""
    nodes = [data]
    if isinstance(data.get("team"), dict):
        nodes.insert(0, data["team"])
    for node in nodes:
        for key in ("coaches", "coach", "staff"):
            items = node.get(key)
            if isinstance(items, dict):
                items = [items]
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                role = " ".join(str(item.get(k) or "") for k in ("type", "role", "position", "title", "displayName")).lower()
                if "assistant" not in role:
                    continue
                name = item.get("displayName") or item.get("fullName") or item.get("name")
                if isinstance(name, str) and name.strip():
                    return name.strip()
    return ""


def _extract_venue_info(obj):
    if not isinstance(obj, dict):
        return "", "", "", ""
    venue_candidates = [obj.get("venue"), obj.get("defaultVenue")]
    if isinstance(obj.get("franchise"), dict):
        venue_candidates.append(obj["franchise"].get("venue"))
    next_ev = obj.get("nextEvent") or []
    if isinstance(next_ev, list) and next_ev and isinstance(next_ev[0], dict):
        comps = next_ev[0].get("competitions") or []
        if comps and isinstance(comps[0], dict):
            venue_candidates.append(comps[0].get("venue"))
    for v in venue_candidates:
        if not isinstance(v, dict):
            continue
        name = str(v.get("fullName") or v.get("shortName") or v.get("name") or "").strip()
        addr = v.get("address") or {}
        city = str(addr.get("city") or "").strip() if isinstance(addr, dict) else ""
        state_part = str(addr.get("state") or "").strip() if isinstance(addr, dict) else ""
        country = str(addr.get("country") or "").strip() if isinstance(addr, dict) else ""
        city_full = f"{city}, {state_part}" if (city and state_part and state_part.lower() != city.lower()) else city
        cap_raw = v.get("capacity")
        cap_str = ""
        if cap_raw not in (None, "", 0, "0"):
            cap_int = _to_int(cap_raw, 0)
            cap_str = f"{cap_int:,}" if cap_int > 0 else str(cap_raw).strip()
        if name or city_full or country or cap_str:
            return name, city_full, country, cap_str
    return "", "", "", ""


def _register_team(team_obj, league_code):
    if not isinstance(team_obj, dict):
        return None
    tid = str(team_obj.get("id") or "")
    if not tid:
        return None
    existing = STATE["teams"].get(tid) or {}
    logo = _extract_logo(team_obj)
    if logo:
        STATE["logos"][tid] = logo
    name = (
        team_obj.get("displayName")
        or team_obj.get("name")
        or team_obj.get("shortDisplayName")
        or existing.get("name")
        or "Klub"
    )
    raw_abbr = str(team_obj.get("abbreviation") or "").strip()
    abbr = (raw_abbr or existing.get("abbr") or name[:3].upper())[:5]
    raw_color = str(team_obj.get("color") or "").strip()
    color = _norm_color(raw_color, existing.get("color") or "#dd0000") if raw_color else (existing.get("color") or "#dd0000")
    alt_color = _norm_color(team_obj.get("alternateColor"), existing.get("altColor") or "#1f2937")
    v_name, v_city, v_country, v_cap = _extract_venue_info(team_obj)

    leagues = list(existing.get("leagues") or [])
    valid_lg = league_code if (league_code and league_code in LEAGUE_MAP) else ""
    if valid_lg and valid_lg not in leagues:
        leagues.append(valid_lg)

    rec = {
        "id": tid,
        "name": name,
        "shortName": team_obj.get("shortDisplayName") or existing.get("shortName") or name,
        "abbr": abbr,
        "color": color,
        "altColor": alt_color,
        "logo": logo or existing.get("logo") or "",
        "venue": v_name or existing.get("venue") or "",
        "stadium": v_name or existing.get("stadium") or "",
        "capacity": v_cap or existing.get("capacity") or "",
        "city": v_city or existing.get("city") or "",
        "country": v_country or existing.get("country") or "",
        "coach": existing.get("coach") or existing.get("manager") or "",
        "manager": existing.get("manager") or existing.get("coach") or "",
        "president": existing.get("president") or "",
        "owner": existing.get("owner") or "",
        "sponsor": existing.get("sponsor") or "",
        "shirt_supplier": existing.get("shirt_supplier") or "",
        "kit_manufacturer": existing.get("kit_manufacturer") or existing.get("shirt_supplier") or "",
        "assistant_coach": existing.get("assistant_coach") or existing.get("assistantCoach") or "",
        "founded": existing.get("founded") or "",
        "nickname": existing.get("nickname") or "",
        "league": valid_lg or existing.get("league") or (leagues[0] if leagues else ""),
        "leagues": leagues,
        "squadSize": len(STATE["rosters_by_team"].get(tid) or []) or int(existing.get("squadSize") or 0),
        "rosterLoaded": bool(existing.get("rosterLoaded") or (tid in STATE["rosters_by_team"])),
        "detailLoaded": bool(existing.get("detailLoaded")),
        "fieldSources": dict(existing.get("fieldSources") or {}),
        "season": existing.get("season") or "",
        "detailUpdatedAt": existing.get("detailUpdatedAt") or "",
        "rosterUpdatedAt": existing.get("rosterUpdatedAt") or "",
    }
    _apply_club_override(rec)
    STATE["teams"][tid] = rec
    return rec


def _extract_nationality(ath):
    if not isinstance(ath, dict):
        return "", ""
    flag_obj = ath.get("flag") or {}
    flag_url = str(flag_obj.get("href") or "") if isinstance(flag_obj, dict) else ""
    flag_alt = str(flag_obj.get("alt") or "") if isinstance(flag_obj, dict) else ""
    cit = str(ath.get("citizenship") or "").strip()
    bp = ath.get("birthPlace") or {}
    bp_country = str(bp.get("country") or "").strip() if isinstance(bp, dict) else ""
    return cit or flag_alt or bp_country or "", flag_url


def _extract_coach_name(data):
    """Ambil satu nama pelatih yang valid; jangan menggabungkan beberapa objek coach."""
    if not isinstance(data, dict):
        return ""
    team_node = data.get("team") if isinstance(data.get("team"), dict) else {}
    franchise_node = team_node.get("franchise") if isinstance(team_node.get("franchise"), dict) else {}

    def name_of(value):
        if isinstance(value, str):
            value = value.strip()
            return value if value and len(value) < 90 else ""
        if isinstance(value, dict):
            # Prioritaskan displayName resmi; hindari representasi object/dict.
            for key in ("displayName", "fullName", "name"):
                candidate = value.get(key)
                if isinstance(candidate, str) and candidate.strip():
                    return candidate.strip()
            first = str(value.get("firstName") or "").strip()
            last = str(value.get("lastName") or "").strip()
            candidate = " ".join(x for x in (first, last) if x)
            return candidate if candidate and len(candidate) < 90 else ""
        if isinstance(value, list):
            # Jangan menganggap entri pertama sebagai pelatih kepala: bisa jadi asisten.
            for item in value:
                if not isinstance(item, dict):
                    continue
                role = " ".join(str(item.get(k) or "") for k in ("type", "role", "position", "title")).lower()
                if any(tag in role for tag in ("head coach", "headcoach", "manager", "first team coach")):
                    candidate = name_of(item)
                    if candidate:
                        return candidate
            return ""
        return ""

    # Sumber dengan konteks tim didahulukan agar tidak mengambil nama staff liga.
    for src in (team_node, franchise_node, data):
        if not isinstance(src, dict):
            continue
        for key in ("headCoach", "manager", "coach", "coaches", "managers"):
            candidate = name_of(src.get(key))
            if candidate:
                return candidate
    return ""


def _prob_from_score(score):
    s = max(-4.0, min(4.0, float(score)))
    p_draw = 0.28 * math.exp(-0.55 * (s ** 2))
    rem = 1.0 - p_draw
    sig = 1.0 / (1.0 + math.exp(-1.55 * s))
    return round(rem * sig * 100, 1), round(p_draw * 100, 1), round(rem * (1.0 - sig) * 100, 1)


def _sort_roster(players):
    pos_rank = {p: i for i, p in enumerate(ALL_POSITIONS)}
    players.sort(key=lambda x: (pos_rank.get(x["position"], 99), _to_int(x["jersey"], 999), x["name"]))


def _refresh_all_roster_positions():
    for roster in STATE["rosters_by_team"].values():
        for p in roster:
            pos_code, pos_exact, pos_src = _normalize_position(
                p.get("rawAbbr", ""), p.get("rawPosition", ""),
                p.get("id", ""), p.get("name", ""),
                p.get("extraPosCands") or []
            )
            p["position"] = pos_code
            p["posExact"] = pos_exact
            p["posSource"] = pos_src
        _sort_roster(roster)


# ---------- OVERRIDES, EDIT LANGSUNG & SNAPSHOT CACHE ----------
def py_ingest_overrides(raw_json_str, reset=False):
    data = _safe_load(raw_json_str)
    if not isinstance(data, dict):
        return json.dumps({"ok": False, "error": "Format overrides JSON tidak valid."})
    if reset:
        CLUB_OVERRIDES.clear()
        PLAYER_POS_OVERRIDES.clear()

    clubs = data.get("clubs") or {}
    players = data.get("players") or {}
    c_count = 0
    if isinstance(clubs, dict):
        for k, v in clubs.items():
            if isinstance(v, dict):
                nk = _norm_key(k) if ":" not in str(k) else str(k).strip().lower()
                CLUB_OVERRIDES[nk] = v
                c_count += 1

    _rebuild_override_aliases()

    p_count = 0
    if isinstance(players, dict):
        for k, v in players.items():
            pos = str(v).strip().upper()
            if pos in ALL_POSITIONS:
                raw_k = str(k).strip()
                PLAYER_POS_OVERRIDES[raw_k.lower()] = pos
                PLAYER_POS_OVERRIDES[_norm_key(raw_k)] = pos
                p_count += 1

    for rec in STATE["teams"].values():
        _apply_club_override(rec)
    _refresh_all_roster_positions()
    return json.dumps({
        "ok": True,
        "clubs": c_count,
        "aliases": len(CLUB_OVERRIDE_ALIASES),
        "ambiguousAliasesSkipped": len(CLUB_OVERRIDE_AMBIGUOUS),
        "players": p_count,
    })


def py_update_club_override(team_id, field, value):
    """Ubah satu field profil klub (mis. president, owner, sponsor, coach) secara langsung."""
    tid = str(team_id or "").strip()
    fld = str(field or "").strip().lower()
    val = str(value or "").strip()
    if fld not in EDITABLE_CLUB_FIELDS:
        return json.dumps({"ok": False, "error": f"Field tidak didukung: {fld}"})
    rec = STATE["teams"].get(tid)
    if not rec:
        return json.dumps({"ok": False, "error": "Klub tidak ditemukan."})

    rec[fld] = val
    if fld == "stadium":
        rec["venue"] = val
    elif fld in ("coach", "manager"):
        rec["coach"] = val
        rec["manager"] = val

    ov_entry = CLUB_OVERRIDES.setdefault(tid, {"name": rec.get("name", "")})
    ov_entry[fld] = val
    if fld in ("coach", "manager") and val:
        ov_entry["forceCoach"] = True
    _rebuild_override_aliases()
    return json.dumps({"ok": True, "teamId": tid, "field": fld, "value": val, "team": rec}, ensure_ascii=False)


def py_set_player_position(team_id, player_id, player_name, pos_code):
    pos = str(pos_code or "").strip().upper()
    if pos not in ALL_POSITIONS:
        return json.dumps({"ok": False, "error": f"Posisi tidak valid: {pos}"})
    pid = str(player_id or "").strip().lower()
    pname = _norm_key(player_name)
    if pid:
        PLAYER_POS_OVERRIDES[pid] = pos
    if pname:
        PLAYER_POS_OVERRIDES[pname] = pos

    roster = STATE["rosters_by_team"].get(str(team_id or ""))
    if roster:
        for p in roster:
            if (pid and str(p.get("id") or "").lower() == pid) or (pname and _norm_key(p.get("name")) == pname):
                p["position"] = pos
                p["posExact"] = True
                p["posSource"] = "override"
        _sort_roster(roster)

    # Sinkronkan juga lineup summary bila pemain sedang terbuka di analisis laga
    for summary in STATE["summaries"].values():
        rosters = summary.get("rosters") or {}
        for side in ("home", "away"):
            for grp in ("starters", "bench"):
                for p in (rosters.get(side) or {}).get(grp) or []:
                    if (pid and str(p.get("id") or "").lower() == pid) or (pname and _norm_key(p.get("name")) == pname):
                        p["position"] = pos
                        p["posExact"] = True
                        p["posSource"] = "override"

    return json.dumps({"ok": True, "position": pos, "playerId": pid, "playerName": player_name})


def py_get_snapshot():
    """Ekspor ringkas agar browser melakukan hidrasi instan dari localStorage."""
    slim_teams = []
    for t in STATE["teams"].values():
        slim_teams.append({
            "id": t["id"], "name": t["name"], "shortName": t["shortName"], "abbr": t["abbr"],
            "color": t["color"], "altColor": t.get("altColor", "#1f2937"), "logo": t["logo"],
            "stadium": t.get("stadium", ""), "venue": t.get("venue", ""),
            "capacity": t.get("capacity", ""), "founded": t.get("founded", ""),
            "nickname": t.get("nickname", ""), "city": t.get("city", ""), "country": t.get("country", ""),
            "coach": t.get("coach", ""), "manager": t.get("manager", ""),
            "president": t.get("president", ""), "owner": t.get("owner", ""),
            "sponsor": t.get("sponsor", ""), "shirt_supplier": t.get("shirt_supplier", ""),
            "league": t.get("league", ""), "leagues": t.get("leagues", []),
        })
    sorted_matches = sorted(STATE["matches"].values(), key=_match_sort_key)[:160]
    learned_items = list(STATE["learned_positions"].items())[:600]
    return json.dumps({
        "v": ENGINE_VERSION,
        "savedAt": STATE["last_sync"],
        "leagueLogos": STATE["league_logos"],
        "matches": sorted_matches,
        "standings": STATE["standings"],
        "teams": slim_teams,
        "learnedPositions": dict(learned_items),
    }, ensure_ascii=False)


def py_load_snapshot(raw_json_str):
    data = _safe_load_dict(raw_json_str)
    if not data:
        return json.dumps({"ok": False})

    for k, v in (data.get("leagueLogos") or {}).items():
        if k in LEAGUE_MAP and v:
            STATE["league_logos"][k] = v

    learned_loaded = 0
    for k, v in (data.get("learnedPositions") or {}).items():
        pos = str(v or "").strip().upper()
        if k and pos in ALL_POSITIONS and k not in STATE["learned_positions"]:
            STATE["learned_positions"][k] = pos
            learned_loaded += 1

    for t in (data.get("teams") or []):
        if isinstance(t, dict) and t.get("id"):
            tid = str(t["id"])
            if tid not in STATE["teams"]:
                for fld in (
                    "capacity", "founded", "nickname", "president",
                    "owner", "sponsor", "shirt_supplier", "kit_manufacturer", "assistant_coach", "coach", "manager",
                ):
                    t.setdefault(fld, "")
                t.setdefault("venue", t.get("stadium", ""))
                t.setdefault("altColor", "#1f2937")
                t.setdefault("squadSize", len(STATE["rosters_by_team"].get(tid) or []))
                t.setdefault("rosterLoaded", tid in STATE["rosters_by_team"])
                t.setdefault("detailLoaded", False)
                _apply_club_override(t)
                STATE["teams"][tid] = t
                if t.get("logo"):
                    STATE["logos"][tid] = t["logo"]

    for m in (data.get("matches") or []):
        if isinstance(m, dict) and m.get("id"):
            STATE["matches"].setdefault(str(m["id"]), m)

    for lc, grp in (data.get("standings") or {}).items():
        if lc in LEAGUE_MAP and grp and not STATE["standings"].get(lc):
            STATE["standings"][lc] = grp

    if data.get("savedAt") and not STATE["last_sync"]:
        STATE["last_sync"] = data["savedAt"]
    if learned_loaded:
        _refresh_all_roster_positions()

    return json.dumps({
        "ok": True,
        "matches": len(STATE["matches"]),
        "standings": len(STATE["standings"]),
        "teams": len(STATE["teams"]),
        "learnedPositions": learned_loaded,
    })


def py_get_club_completeness(league_code="ALL"):
    lc = str(league_code or "ALL")
    teams = [
        t for t in STATE["teams"].values()
        if lc == "ALL" or lc in (t.get("leagues") or []) or t.get("league") == lc
    ]
    teams.sort(key=lambda x: x.get("name", ""))
    total = len(teams)
    missing_president = []
    missing_coach = []
    missing_sponsor = []
    fields = ("president", "owner", "coach", "assistant_coach", "sponsor", "stadium", "capacity", "city", "country", "founded", "nickname", "kit_manufacturer")
    field_counts = {field: sum(1 for t in teams if t.get(field) or (field == "president" and t.get("chairman")) or (field == "coach" and t.get("manager")) or (field == "stadium" and t.get("venue")) or (field == "kit_manufacturer" and t.get("shirt_supplier"))) for field in fields}
    missing_fields = {field: [] for field in fields}
    for t in teams:
        entry = {"id": t["id"], "name": t["name"], "abbr": t.get("abbr", ""), "leagues": t.get("leagues", [])}
        if not (t.get("president") or t.get("owner")):
            missing_president.append(entry)
        if not (t.get("coach") or t.get("manager")):
            missing_coach.append(entry)
        if not t.get("sponsor"):
            missing_sponsor.append(entry)
        for field in fields:
            if not (t.get(field) or (field == "president" and (t.get("chairman") or t.get("owner"))) or (field == "coach" and t.get("manager")) or (field == "stadium" and t.get("venue")) or (field == "kit_manufacturer" and t.get("shirt_supplier"))):
                missing_fields[field].append(entry)
    return json.dumps({
        "ok": True,
        "league": lc,
        "totalClubs": total,
        "withPresident": total - len(missing_president),
        "withCoach": total - len(missing_coach),
        "withSponsor": total - len(missing_sponsor),
        "withStadium": sum(1 for t in teams if (t.get("stadium") or t.get("venue"))),
        "withRoster": sum(1 for t in teams if t["id"] in STATE["rosters_by_team"]),
        "fieldCounts": field_counts,
        "missingFields": missing_fields,
        "missingPresident": missing_president,
        "missingCoach": missing_coach,
        "missingSponsor": missing_sponsor,
    }, ensure_ascii=False)


def py_export_overrides_template(only_missing=True):
    clubs_out = {}
    for t in sorted(STATE["teams"].values(), key=lambda x: x.get("name", "")):
        has_pres = bool(t.get("president") or t.get("owner"))
        has_coach = bool(t.get("coach") or t.get("manager"))
        has_sponsor = bool(t.get("sponsor"))
        if only_missing and has_pres and has_coach and has_sponsor:
            continue
        clubs_out[t["id"]] = {
            "name": t["name"],
            "leagues": t.get("leagues", []),
            "coach": t.get("coach") or "",
            "president": t.get("president") or "",
            "owner": t.get("owner") or "",
            "sponsor": t.get("sponsor") or "",
            "shirt_supplier": t.get("shirt_supplier") or "",
            "kit_manufacturer": t.get("kit_manufacturer") or t.get("shirt_supplier") or "",
            "assistant_coach": t.get("assistant_coach") or "",
            "stadium": t.get("stadium") or "",
            "capacity": t.get("capacity") or "",
            "city": t.get("city") or "",
            "country": t.get("country") or "",
            "founded": t.get("founded") or "",
        }
    return json.dumps({"clubs": clubs_out, "players": {}}, ensure_ascii=False, indent=2)


def py_get_meta():
    standings_loaded = {
        lc: sum(len(g.get("rows") or []) for g in (grps or []))
        for lc, grps in STATE["standings"].items()
    }
    teams = list(STATE["teams"].values())
    return json.dumps({
        "engineVersion": ENGINE_VERSION,
        "leagueCount": len(ACTIVE_LEAGUES),
        "leagues": [{**lg, "logo": STATE["league_logos"].get(lg["code"], "")} for lg in ACTIVE_LEAGUES],
        "positions": ALL_POSITIONS,
        "liveCount": sum(1 for m in STATE["matches"].values() if m.get("state") == "in"),
        "postCount": sum(1 for m in STATE["matches"].values() if m.get("state") == "post"),
        "preCount": sum(1 for m in STATE["matches"].values() if m.get("state") == "pre"),
        "matchCount": len(STATE["matches"]),
        "clubCount": len(teams),
        "coachCount": sum(1 for t in teams if (t.get("coach") or t.get("manager"))),
        "presidentCount": sum(1 for t in teams if (t.get("president") or t.get("owner"))),
        "sponsorCount": sum(1 for t in teams if t.get("sponsor")),
        "overrideClubsCount": len(CLUB_OVERRIDES),
        "ambiguousAliasesCount": len(CLUB_OVERRIDE_AMBIGUOUS),
        "logoCount": len(STATE["logos"]),
        "leagueLogoCount": len(STATE["league_logos"]),
        "rostersLoaded": sum(1 for t in teams if t["id"] in STATE["rosters_by_team"]),
        "standingsCount": sum(1 for v in standings_loaded.values() if v > 0),
        "standingsRowsByLeague": standings_loaded,
        "summaryCount": len(STATE["summaries"]),
        "knownPositionsCount": len(KNOWN_PLAYER_POSITIONS),
        "learnedPositionsCount": len(STATE["learned_positions"]),
        "lastSync": STATE["last_sync"],
    }, ensure_ascii=False)


def py_export_state():
    return json.dumps({
        "app": "NEXSPORT",
        "version": ENGINE_VERSION,
        "exportedAtWIB": datetime.now(WIB).strftime("%Y-%m-%d %H:%M:%S WIB"),
        "leagues": [{**lg, "logo": STATE["league_logos"].get(lg["code"], "")} for lg in ACTIVE_LEAGUES],
        "clubs": list(STATE["teams"].values()),
        "clubOverridesCount": len(CLUB_OVERRIDES),
        "learnedPositionsCount": len(STATE["learned_positions"]),
        "rostersLoaded": len(STATE["rosters_by_team"]),
        "matches": list(STATE["matches"].values()),
        "standings": STATE["standings"],
        "summariesCount": len(STATE["summaries"]),
    }, ensure_ascii=False)


# ---------- INGEST TEAMS / DETAIL / ROSTER ----------
def py_ingest_espn_teams(raw_json_str, league_code):
    if league_code not in LEAGUE_MAP:
        return json.dumps({"ok": False, "error": "Liga tidak aktif"})
    data = _safe_load_dict(raw_json_str)
    count = 0
    team_entries = []
    sports = data.get("sports") or []
    if sports and isinstance(sports, list) and isinstance(sports[0], dict):
        leagues = sports[0].get("leagues") or []
        if leagues and isinstance(leagues, list) and isinstance(leagues[0], dict):
            lg0 = leagues[0]
            lg_logo = _extract_logo(lg0)
            if lg_logo:
                STATE["league_logos"][league_code] = lg_logo
            team_entries = lg0.get("teams") or []
    if not team_entries:
        team_entries = data.get("teams") or []
    for item in team_entries:
        t = (item.get("team") or item) if isinstance(item, dict) else {}
        if _register_team(t, league_code):
            count += 1
    return json.dumps({"ok": True, "league": league_code, "count": count})


def py_ingest_espn_team_detail(raw_json_str, team_id, league_code=""):
    data = _safe_load_dict(raw_json_str)
    team_obj = data.get("team") if isinstance(data.get("team"), dict) else data
    if not isinstance(team_obj, dict):
        return json.dumps({"ok": False, "error": "Payload detail klub kosong."})
    if team_id and not team_obj.get("id"):
        team_obj["id"] = str(team_id)
    rec = _register_team(team_obj, league_code or "")
    if not rec:
        return json.dumps({"ok": False, "error": "ID klub tidak ditemukan."})
    coach = _extract_coach_name(data)
    rec.setdefault("fieldSources", {})
    if coach:
        rec["coach"] = coach
        rec["manager"] = coach
        rec["fieldSources"]["coach"] = "ESPN team detail/roster"
    assistant = _extract_assistant_coach(data)
    if assistant:
        rec["assistant_coach"] = assistant
        rec["fieldSources"]["assistant_coach"] = "ESPN team staff"
    season_obj = data.get("season") or team_obj.get("season") or {}
    if isinstance(season_obj, dict):
        season_label = str(season_obj.get("displayName") or season_obj.get("name") or season_obj.get("year") or "").strip()
        if season_label:
            rec["season"] = season_label
    rec["detailUpdatedAt"] = datetime.now(timezone.utc).isoformat()
    v_name, v_city, v_country, v_cap = _extract_venue_info(team_obj)
    if not v_name and not v_city and not v_cap:
        v_name, v_city, v_country, v_cap = _extract_venue_info(data)
    if v_name:
        rec["stadium"] = v_name
        rec["venue"] = v_name
        rec["fieldSources"]["stadium"] = "ESPN venue"
    if v_city:
        rec["city"] = v_city
        rec["fieldSources"]["city"] = "ESPN venue"
    if v_country:
        rec["country"] = v_country
        rec["fieldSources"]["country"] = "ESPN venue"
    if v_cap:
        rec["capacity"] = v_cap
        rec["fieldSources"]["capacity"] = "ESPN venue"
    rec["detailLoaded"] = True
    _apply_club_override(rec)
    return json.dumps({"ok": True, "team": rec}, ensure_ascii=False)


def py_ingest_espn_team_roster(raw_json_str, team_id, league_code=""):
    tid = str(team_id or "")
    data = _safe_load(raw_json_str)
    if not isinstance(data, dict):
        return json.dumps({"ok": False, "error": "Payload roster kosong."})
    team_obj = data.get("team") or {}
    if isinstance(team_obj, dict) and (team_obj.get("id") or tid):
        if not team_obj.get("id"):
            team_obj["id"] = tid
        rec = _register_team(team_obj, league_code or "")
        tid = rec["id"]
    else:
        rec = STATE["teams"].get(tid) or {
            "id": tid, "name": "Klub", "shortName": "Klub", "abbr": "CLB",
            "color": "#dd0000", "altColor": "#1f2937", "logo": "",
            "stadium": "", "venue": "", "capacity": "", "city": "", "country": "",
            "coach": "", "manager": "", "president": "", "owner": "",
            "sponsor": "", "shirt_supplier": "", "founded": "", "nickname": "",
            "league": league_code if league_code in LEAGUE_MAP else "",
            "leagues": [league_code] if league_code in LEAGUE_MAP else [],
        }
        STATE["teams"][tid] = rec

    coach_name = _extract_coach_name(data)
    rec.setdefault("fieldSources", {})
    if coach_name:
        rec["coach"] = coach_name
        rec["manager"] = coach_name
        rec["fieldSources"]["coach"] = "ESPN roster staff"
    assistant_name = _extract_assistant_coach(data)
    if assistant_name:
        rec["assistant_coach"] = assistant_name
        rec["fieldSources"]["assistant_coach"] = "ESPN roster staff"
    season_obj = data.get("season") or {}
    if isinstance(season_obj, dict):
        season_label = str(season_obj.get("displayName") or season_obj.get("name") or season_obj.get("year") or "").strip()
        if season_label:
            rec["season"] = season_label
    rec["rosterUpdatedAt"] = datetime.now(timezone.utc).isoformat()

    flat = []
    for entry in (data.get("athletes") or []):
        if not isinstance(entry, dict):
            continue
        if isinstance(entry.get("items"), list):
            grp_pos = str(entry.get("position") or "")
            for it in entry["items"]:
                if isinstance(it, dict):
                    flat.append((it, grp_pos))
        else:
            flat.append((entry, ""))

    players = []
    seen = set()
    for ath, grp_pos in flat:
        full_name = str(ath.get("fullName") or ath.get("displayName") or ath.get("shortName") or "Pemain").strip()
        pid = str(ath.get("id") or f"{tid}-{_norm_key(full_name).replace(' ', '-')}")
        if pid in seen:
            continue
        seen.add(pid)
        pos_obj = ath.get("position") or {}
        if isinstance(pos_obj, str):
            raw_abbr, raw_name = pos_obj, grp_pos or pos_obj
        elif isinstance(pos_obj, dict):
            raw_abbr = str(pos_obj.get("abbreviation") or grp_pos or "").strip()
            raw_name = str(pos_obj.get("displayName") or pos_obj.get("name") or grp_pos or "").strip()
        else:
            raw_abbr, raw_name = grp_pos, grp_pos
        extra_cands = _collect_raw_pos_candidates(ath, grp_pos)
        pos_code, pos_exact, pos_src = _normalize_position(raw_abbr, raw_name, pid, full_name, extra_cands)
        country, flag_url = _extract_nationality(ath)
        headshot_obj = ath.get("headshot")
        headshot_url = str(headshot_obj.get("href") or "") if isinstance(headshot_obj, dict) else ""
        # URL CDN resmi ESPN sebagai percobaan foto; UI tetap menyediakan avatar fallback
        # bila ID pemain tidak memiliki berkas headshot.
        if not headshot_url and str(ath.get("id") or "").isdigit():
            headshot_url = f"https://a.espncdn.com/i/headshots/soccer/players/full/{ath.get('id')}.png"
        dob = ath.get("dateOfBirth") or ath.get("birthDate") or ""
        if isinstance(dob, dict):
            dob = dob.get("date") or dob.get("value") or ""
        foot = ath.get("preferredFoot") or ath.get("foot") or ""
        if isinstance(foot, dict):
            foot = foot.get("displayName") or foot.get("name") or ""
        secondary = []
        for candidate in extra_cands:
            mapped = _extract_exact_pos_from_cands([candidate])
            if mapped and mapped != pos_code and mapped not in secondary:
                secondary.append(mapped)
        players.append({
            "id": pid,
            "name": full_name,
            "shortName": str(ath.get("shortName") or full_name),
            "jersey": str(ath.get("jersey") or "-").strip() or "-",
            "position": pos_code,
            "rawAbbr": raw_abbr,
            "rawPosition": raw_name or raw_abbr or "-",
            "extraPosCands": extra_cands[:8],
            "posExact": pos_exact,
            "posSource": pos_src,
            "country": country or "-",
            "flagUrl": flag_url,
            "age": ath.get("age"),
            "height": ath.get("displayHeight") or "",
            "weight": ath.get("displayWeight") or "",
            "birthDate": str(dob or ""),
            "preferredFoot": str(foot or ""),
            "secondaryPositions": secondary,
            "headshot": headshot_url,
        })

    _sort_roster(players)
    STATE["rosters_by_team"][tid] = players
    rec["rosterLoaded"] = True
    rec["squadSize"] = len(players)
    _apply_club_override(rec)
    return json.dumps({"ok": True, "teamId": tid, "coach": rec.get("coach") or "", "count": len(players)}, ensure_ascii=False)


# ---------- INGEST SCOREBOARD & STANDINGS ----------
def py_ingest_espn_scoreboard(raw_json_str, league_code):
    if league_code not in LEAGUE_MAP:
        return json.dumps({"ok": False, "error": "Liga tidak aktif"})
    data = _safe_load_dict(raw_json_str)

    leagues_arr = data.get("leagues") or []
    if leagues_arr and isinstance(leagues_arr, list) and isinstance(leagues_arr[0], dict):
        lg_logo = _extract_logo(leagues_arr[0])
        if lg_logo:
            STATE["league_logos"][league_code] = lg_logo

    ingested = 0
    for ev in (data.get("events") or []):
        if not isinstance(ev, dict):
            continue
        eid = str(ev.get("id") or "")
        if not eid:
            continue
        comps = ev.get("competitions") or []
        comp = comps[0] if (comps and isinstance(comps[0], dict)) else {}
        competitors = comp.get("competitors") or []
        if len(competitors) < 2:
            continue
        home_c = next((c for c in competitors if isinstance(c, dict) and c.get("homeAway") == "home"), competitors[0]) or {}
        away_c = next((c for c in competitors if isinstance(c, dict) and c.get("homeAway") == "away"), competitors[1]) or {}
        ht = _register_team(home_c.get("team") or {}, league_code) or {}
        at = _register_team(away_c.get("team") or {}, league_code) or {}
        v_name, v_city, v_country, v_cap = _extract_venue_info(comp)
        if ht.get("id") and (v_name or v_cap):
            hrec = STATE["teams"].get(ht["id"])
            if hrec:
                if v_name and not hrec.get("stadium"):
                    hrec["stadium"] = v_name
                    hrec["venue"] = v_name
                if v_city and not hrec.get("city"):
                    hrec["city"] = v_city
                if v_country and not hrec.get("country"):
                    hrec["country"] = v_country
                if v_cap and not hrec.get("capacity"):
                    hrec["capacity"] = v_cap
                _apply_club_override(hrec)

        status_obj = ev.get("status") or comp.get("status") or {}
        st_type = status_obj.get("type") or {}
        state = str(st_type.get("state") or "pre")
        detail = str(st_type.get("shortDetail") or st_type.get("description") or status_obj.get("displayClock") or "")
        notes = comp.get("notes") or []
        note_text = str(notes[0].get("headline") or "") if (notes and isinstance(notes[0], dict)) else ""
        STATE["matches"][eid] = {
            "id": eid,
            "league": league_code,
            "leagueName": LEAGUE_MAP[league_code]["name"],
            "leagueSlug": LEAGUE_MAP[league_code]["slug"],
            "leagueLogo": STATE["league_logos"].get(league_code, ""),
            "date": ev.get("date") or "",
            "dateWib": _format_wib(ev.get("date") or ""),
            "state": state,
            "statusText": detail or ("LIVE" if state == "in" else ("FT" if state == "post" else "SCH")),
            "clock": str(status_obj.get("displayClock") or ""),
            "venue": v_name or ht.get("stadium") or "-",
            "city": v_city,
            "note": note_text,
            "home": {
                "id": ht.get("id") or "",
                "name": ht.get("shortName") or ht.get("name") or "Home",
                "fullName": ht.get("name") or "Home",
                "abbr": ht.get("abbr") or "HOM",
                "logo": ht.get("logo") or "",
                "color": ht.get("color") or "#dd0000",
                "score": str(home_c.get("score") if home_c.get("score") not in (None, "") else "-"),
            },
            "away": {
                "id": at.get("id") or "",
                "name": at.get("shortName") or at.get("name") or "Away",
                "fullName": at.get("name") or "Away",
                "abbr": at.get("abbr") or "AWY",
                "logo": at.get("logo") or "",
                "color": at.get("color") or "#38bdf8",
                "score": str(away_c.get("score") if away_c.get("score") not in (None, "") else "-"),
            },
        }
        ingested += 1
    STATE["last_sync"] = datetime.now(WIB).strftime("%H:%M:%S WIB")
    return json.dumps({"ok": True, "league": league_code, "count": ingested, "leagueLogo": STATE["league_logos"].get(league_code, "")})


def _stat_pick(sm, keys, default=None):
    for k in keys:
        if k in sm and sm[k] not in (None, ""):
            return sm[k]
        lk = k.lower()
        if lk in sm and sm[lk] not in (None, ""):
            return sm[lk]
    return default


def _parse_standing_entries(entries, league_code):
    rows = []
    for idx, entry in enumerate(entries):
        if not isinstance(entry, dict):
            continue
        team_obj = entry.get("team") or {}
        trec = _register_team(team_obj, league_code) or {}
        sm = {}
        overall_str = ""
        form_str = str(entry.get("form") or "").strip()
        for s in (entry.get("stats") or []):
            if not isinstance(s, dict):
                continue
            val = s.get("value") if s.get("value") is not None else s.get("displayValue")
            sname = str(s.get("name") or "").strip().lower()
            for key_field in ("name", "type", "abbreviation", "shortDisplayName"):
                k = str(s.get(key_field) or "").strip()
                if k:
                    sm[k] = val
                    sm[k.lower()] = val
            if sname in ("overall", "total") and s.get("displayValue"):
                overall_str = str(s["displayValue"]).strip()
            if sname in ("form", "last5", "recentform") and s.get("displayValue") and not form_str:
                form_str = str(s["displayValue"]).strip()

        wins = _to_int(_stat_pick(sm, ("wins", "W"), 0), 0)
        draws = _to_int(_stat_pick(sm, ("ties", "draws", "D", "T"), 0), 0)
        losses = _to_int(_stat_pick(sm, ("losses", "L"), 0), 0)
        if wins == 0 and draws == 0 and losses == 0 and "-" in overall_str:
            parts = overall_str.split("-")
            if len(parts) >= 3:
                wins, draws, losses = _to_int(parts[0], 0), _to_int(parts[1], 0), _to_int(parts[2], 0)
        played = _to_int(_stat_pick(sm, ("gamesPlayed", "GP", "MP", "played", "games"), wins + draws + losses), wins + draws + losses)
        gf = _to_int(_stat_pick(sm, ("pointsFor", "goalsFor", "GF", "F"), 0), 0)
        ga = _to_int(_stat_pick(sm, ("pointsAgainst", "goalsAgainst", "GA", "A"), 0), 0)
        gd = _to_int(_stat_pick(sm, ("pointDifferential", "goalDifferential", "GD", "diff"), gf - ga), gf - ga)
        pts = _to_int(_stat_pick(sm, ("points", "PTS", "P"), wins * 3 + draws), wins * 3 + draws)
        rank = _to_int(_stat_pick(sm, ("rank", "playoffSeed", "seed", "R"), idx + 1), idx + 1)

        note_obj = entry.get("note") or {}
        note_desc = str(note_obj.get("description") or "") if isinstance(note_obj, dict) else ""
        note_color = _norm_color(note_obj.get("color"), "") if (isinstance(note_obj, dict) and note_obj.get("color")) else ""

        rows.append({
            "rank": rank if rank > 0 else idx + 1,
            "teamId": trec.get("id") or str(team_obj.get("id") or ""),
            "name": trec.get("name") or team_obj.get("displayName") or team_obj.get("name") or "Klub",
            "abbr": trec.get("abbr") or str(team_obj.get("abbreviation") or "")[:5],
            "logo": trec.get("logo") or _extract_logo(team_obj),
            "played": played,
            "wins": wins,
            "draws": draws,
            "losses": losses,
            "gf": gf,
            "ga": ga,
            "gd": gd,
            "pts": pts,
            "form": form_str,
            "note": note_desc,
            "noteColor": note_color,
        })
    rows.sort(key=lambda r: (r["rank"] if r["rank"] > 0 else 999, -r["pts"], -r["gd"], -r["gf"]))
    for i, r in enumerate(rows, 1):
        if r["rank"] <= 0:
            r["rank"] = i
    return rows


def _collect_standing_groups(node, fallback_name, league_code, out, depth=0):
    if depth > 4 or not isinstance(node, dict):
        return
    name = str(node.get("name") or node.get("abbreviation") or fallback_name or LEAGUE_MAP[league_code]["name"]).strip()
    lg_logo = _extract_logo(node)
    if lg_logo and not STATE["league_logos"].get(league_code):
        STATE["league_logos"][league_code] = lg_logo

    standings_obj = node.get("standings")
    if isinstance(standings_obj, dict):
        entries = standings_obj.get("entries") or []
        if entries:
            rows = _parse_standing_entries(entries, league_code)
            if rows:
                out.append({"name": str(standings_obj.get("displayName") or name), "rows": rows})
    elif isinstance(node.get("entries"), list) and node.get("entries"):
        rows = _parse_standing_entries(node["entries"], league_code)
        if rows:
            out.append({"name": name, "rows": rows})

    children = node.get("children") or []
    if isinstance(children, list):
        for ch in children:
            _collect_standing_groups(ch, name, league_code, out, depth + 1)


def py_ingest_espn_standings(raw_json_str, league_code):
    if league_code not in LEAGUE_MAP:
        return json.dumps({"ok": False, "error": "Liga tidak aktif", "groups": 0, "rows": 0})
    data = _safe_load_dict(raw_json_str)
    groups = []
    _collect_standing_groups(data, LEAGUE_MAP[league_code]["name"], league_code, groups)

    seen = set()
    uniq_groups = []
    for g in groups:
        sig = (g["name"], tuple(r["teamId"] for r in g["rows"]))
        if sig not in seen:
            seen.add(sig)
            uniq_groups.append(g)

    total_rows = sum(len(g["rows"]) for g in uniq_groups)
    if uniq_groups and total_rows > 0:
        STATE["standings"][league_code] = uniq_groups
        STATE["last_sync"] = datetime.now(WIB).strftime("%H:%M:%S WIB")
    return json.dumps({
        "ok": True,
        "league": league_code,
        "groups": len(uniq_groups),
        "rows": total_rows,
        "leagueLogo": STATE["league_logos"].get(league_code, ""),
    })


# ---------- INGEST SUMMARY ----------
_STAT_DEFS = [
    ("possessionPct", "Penguasaan Bola (%)", True),
    ("totalShots", "Total Tembakan", False),
    ("shotsOnTarget", "Tembakan Tepat Sasaran", False),
    ("wonCorners", "Sepak Pojok", False),
    ("totalPasses", "Total Operan", False),
    ("accuratePasses", "Operan Akurat", False),
    ("passPct", "Akurasi Operan (%)", True),
    ("foulsCommitted", "Pelanggaran", False),
    ("offsides", "Offside", False),
    ("saves", "Penyelamatan Kiper", False),
    ("yellowCards", "Kartu Kuning", False),
    ("redCards", "Kartu Merah", False),
]


def _extract_stats_map(team_box):
    sm = {}
    if not isinstance(team_box, dict):
        return sm
    for st in (team_box.get("statistics") or []):
        if not isinstance(st, dict):
            continue
        name = str(st.get("name") or st.get("label") or "").strip()
        if not name:
            continue
        disp, val = st.get("displayValue"), st.get("value")
        sm[name] = {
            "label": st.get("label") or name,
            "display": str(disp) if disp is not None else (str(val) if val is not None else "0"),
            "num": _to_num(val if val is not None else disp, 0.0),
        }
    return sm


def _parse_rosters(data, home_id, away_id):
    out = {
        "home": {"formation": "4-3-3", "starters": [], "bench": []},
        "away": {"formation": "4-4-2", "starters": [], "bench": []},
    }
    learned_any = False
    for r in (data.get("rosters") or []):
        if not isinstance(r, dict):
            continue
        tid = str((r.get("team") or {}).get("id") or "")
        side = "home" if (str(r.get("homeAway") or "") == "home" or (tid and tid == home_id)) else "away"
        if r.get("formation"):
            out[side]["formation"] = str(r["formation"]).strip()
        for p in (r.get("roster") or []):
            if not isinstance(p, dict):
                continue
            ath = p.get("athlete") or {}
            pos = p.get("position") or {}
            pid = str(ath.get("id") or f"{side}-{len(out[side]['starters']) + len(out[side]['bench'])}")
            full_name = str(ath.get("displayName") or ath.get("shortName") or "Pemain")
            if isinstance(pos, str):
                raw_abbr, raw_name = pos, pos
            elif isinstance(pos, dict):
                raw_abbr = str(pos.get("abbreviation") or "")
                raw_name = str(pos.get("displayName") or pos.get("name") or "")
            else:
                raw_abbr, raw_name = "", ""
            extra_cands = _collect_raw_pos_candidates(p) + _collect_raw_pos_candidates(ath)
            espn_exact = _extract_exact_pos_from_cands([raw_name, raw_abbr] + extra_cands)
            if espn_exact:
                if pid:
                    STATE["learned_positions"][pid.lower()] = espn_exact
                if full_name:
                    STATE["learned_positions"][_norm_key(full_name)] = espn_exact
                learned_any = True
            pos_code, pos_exact, pos_src = _normalize_position(raw_abbr, raw_name, pid, full_name, extra_cands)
            country, flag_url = _extract_nationality(ath)
            player = {
                "id": pid, "name": full_name, "shortName": ath.get("shortName") or full_name,
                "jersey": str(p.get("jersey") or "-"), "position": pos_code,
                "rawPosition": raw_name or raw_abbr or pos_code, "posExact": pos_exact, "posSource": pos_src,
                "country": country or "-", "flagUrl": flag_url,
                "starter": bool(p.get("starter")), "captain": bool(p.get("captain")),
                "subbedIn": bool(p.get("subbedIn")), "subbedOut": bool(p.get("subbedOut")),
            }
            out[side]["starters" if player["starter"] else "bench"].append(player)
    if learned_any:
        _refresh_all_roster_positions()
    for side in ("home", "away"):
        if len(out[side]["starters"]) < 7:
            defs = ["GK", "LB", "CB", "CB", "RB", "DMF", "CMF", "AMF", "LWF", "ST", "RWF"]
            for i in range(len(out[side]["starters"]), 11):
                out[side]["starters"].append({
                    "id": f"est-{side}-{i + 1}", "name": f"Pemain #{i + 1} ({'H' if side == 'home' else 'A'})",
                    "shortName": f"#{i + 1}", "jersey": str(i + 1), "position": defs[i],
                    "rawPosition": defs[i], "posExact": False, "posSource": "estimated", "country": "-", "flagUrl": "",
                    "starter": True, "captain": (i == 3), "isEstimated": True,
                })
    return out


def _classify_event(ev_type, text, is_scoring=False, is_yellow=False, is_red=False):
    low = f"{ev_type} {text}".lower()
    if any(k in low for k in ("var", "video assistant", "review", "overturned", "disallowed", "check complete")):
        return "var"
    if is_scoring or any(k in low for k in ("goal", "penalty - scored", "own goal")):
        return "goal"
    if is_red or "red card" in low:
        return "red"
    if is_yellow or "yellow card" in low:
        return "yellow"
    if "substitution" in low or "replaces" in low:
        return "sub"
    return "info"


def _parse_events(data, home_id, away_id):
    items, seen = [], set()

    def _add(mstr, et, txt, tid, kind, tname=""):
        clean = str(txt or et or "").strip()
        if not clean:
            return
        mnum = _parse_minute(mstr)
        sig = (mnum, kind, clean[:60].lower())
        if sig in seen:
            return
        seen.add(sig)
        side = "home" if (tid and str(tid) == home_id) else ("away" if (tid and str(tid) == away_id) else "neutral")
        items.append({
            "minuteDisplay": str(mstr or (f"{mnum}'" if mnum else "-")),
            "minute": mnum, "type": str(et or kind.upper()),
            "text": clean, "kind": kind, "side": side, "teamName": tname,
        })

    for ev in (data.get("keyEvents") or []):
        if isinstance(ev, dict):
            et, clock, team = ev.get("type") or {}, ev.get("clock") or {}, ev.get("team") or {}
            kind = _classify_event(
                et.get("text") or "", ev.get("text") or "",
                bool(ev.get("scoringPlay")), bool(ev.get("yellowCard")), bool(ev.get("redCard")),
            )
            _add(
                clock.get("displayValue") or "", et.get("text") or "",
                ev.get("text") or et.get("text") or "", team.get("id") or "",
                kind, team.get("displayName") or "",
            )

    hc = (data.get("header") or {}).get("competitions") or []
    if hc and isinstance(hc[0], dict):
        for d in (hc[0].get("details") or []):
            if isinstance(d, dict):
                et, clock, team = d.get("type") or {}, d.get("clock") or {}, d.get("team") or {}
                names = ", ".join([
                    p.get("athlete", {}).get("displayName", "")
                    for p in (d.get("athletesInvolved") or [])
                    if isinstance(p, dict)
                ])
                kind = _classify_event(
                    et.get("text") or "", names,
                    bool(d.get("scoringPlay")), bool(d.get("yellowCard")), bool(d.get("redCard")),
                )
                _add(
                    clock.get("displayValue") or "", et.get("text") or "",
                    f"{et.get('text') or ''} {names}".strip(), team.get("id") or "", kind,
                )

    items.sort(key=lambda x: (x["minute"], 0 if x["kind"] == "goal" else 1))
    return items


def _build_momentum(events, max_min, home_poss, away_poss, seed):
    buckets = []
    base = (home_poss - away_poss) * 0.65
    upper = max(90, min(150, int(max_min)))
    for start in range(1, upper + 1, 5):
        end = start + 4
        val = base * 0.55 + (_pseudo_rand(seed, start) - 0.5) * 34.0
        for ev in events:
            if start <= ev["minute"] <= end:
                b = 46.0 if ev["kind"] == "goal" else (22.0 if ev["kind"] == "var" else (-10.0 if ev["kind"] == "yellow" else (-28.0 if ev["kind"] == "red" else 0.0)))
                val += b if ev["side"] == "home" else (-b if ev["side"] == "away" else 0.0)
        buckets.append({"minute": end, "label": f"{end}'", "value": round(max(-100.0, min(100.0, val)), 1)})
    return buckets


def _compute_svm(nh, na, hs, as_):
    vec = [
        nh.get("possessionPct", 50.0) - na.get("possessionPct", 50.0),
        nh.get("totalShots", 0.0) - na.get("totalShots", 0.0),
        nh.get("shotsOnTarget", 0.0) - na.get("shotsOnTarget", 0.0),
        nh.get("wonCorners", 0.0) - na.get("wonCorners", 0.0),
        na.get("foulsCommitted", 0.0) - nh.get("foulsCommitted", 0.0),
        float(hs) - float(as_),
        nh.get("passPct", 0.0) - na.get("passPct", 0.0),
    ]
    score, contribs = SVM_MODEL.decision(vec)
    ph, pd, pa = _prob_from_score(score)
    return {
        "decisionScore": round(score, 3),
        "predicted": "home" if score > 0.32 else ("away" if score < -0.32 else "draw"),
        "probHome": ph, "probDraw": pd, "probAway": pa, "margin": round(abs(score), 3),
        "features": [{"label": _SVM_LABELS[i], "diff": round(vec[i], 2), "weight": round(contribs[i], 3)} for i in range(7)],
    }


def py_ingest_espn_summary(raw_json_str, event_id=None, league_code=None):
    data = _safe_load_dict(raw_json_str)
    header = data.get("header") or {}
    h_comp = ((header.get("competitions") or [{}])[0]) or {}
    h_comps = h_comp.get("competitors") or []
    eid = str(event_id or header.get("id") or "")
    em = STATE["matches"].get(eid) or {}
    lcode = str(league_code or em.get("league") or "")
    home_hc = next((c for c in h_comps if isinstance(c, dict) and c.get("homeAway") == "home"), h_comps[0] if h_comps else {}) or {}
    away_hc = next((c for c in h_comps if isinstance(c, dict) and c.get("homeAway") == "away"), h_comps[1] if len(h_comps) > 1 else {}) or {}
    ht, at = home_hc.get("team") or {}, away_hc.get("team") or {}
    hid = str(ht.get("id") or em.get("home", {}).get("id") or "home")
    aid = str(at.get("id") or em.get("away", {}).get("id") or "away")
    if ht.get("id"):
        _register_team(ht, lcode)
    if at.get("id"):
        _register_team(at, lcode)

    gi = data.get("gameInfo") or {}
    vn, vc, vco, vcap = _extract_venue_info(gi)
    if hid in STATE["teams"] and (vn or vcap):
        hrec = STATE["teams"][hid]
        if vn and not hrec.get("stadium"):
            hrec["stadium"] = hrec["venue"] = vn
        if vc and not hrec.get("city"):
            hrec["city"] = vc
        if vco and not hrec.get("country"):
            hrec["country"] = vco
        if vcap and not hrec.get("capacity"):
            hrec["capacity"] = vcap
        _apply_club_override(hrec)

    hs = _to_int(home_hc.get("score") if home_hc.get("score") not in (None, "") else em.get("home", {}).get("score"), 0)
    as_ = _to_int(away_hc.get("score") if away_hc.get("score") not in (None, "") else em.get("away", {}).get("score"), 0)

    b_teams = (data.get("boxscore") or {}).get("teams") or []
    hb = next((t for t in b_teams if isinstance(t, dict) and (str((t.get("team") or {}).get("id") or "") == hid or t.get("homeAway") == "home")), b_teams[0] if b_teams else {}) or {}
    ab = next((t for t in b_teams if isinstance(t, dict) and (str((t.get("team") or {}).get("id") or "") == aid or t.get("homeAway") == "away")), b_teams[1] if len(b_teams) > 1 else {}) or {}
    hm, aw = _extract_stats_map(hb), _extract_stats_map(ab)
    stats_rows, nh, na, used = [], {}, {}, set()
    for key, label, is_pct in _STAT_DEFS:
        if key in hm or key in aw:
            hv = hm.get(key) or {"display": "0", "num": 0.0}
            av = aw.get(key) or {"display": "0", "num": 0.0}
            nh[key], na[key] = hv["num"], av["num"]
            stats_rows.append({
                "key": key, "label": label,
                "homeDisplay": hv["display"] + ("%" if is_pct and "%" not in hv["display"] else ""),
                "awayDisplay": av["display"] + ("%" if is_pct and "%" not in av["display"] else ""),
                "homeNum": hv["num"], "awayNum": av["num"],
            })
            used.add(key)
    for key in sorted((set(hm.keys()) | set(aw.keys())) - used)[:6]:
        hv = hm.get(key) or {"label": key, "display": "0", "num": 0.0}
        av = aw.get(key) or {"label": key, "display": "0", "num": 0.0}
        stats_rows.append({
            "key": key, "label": hv.get("label") or key,
            "homeDisplay": hv["display"], "awayDisplay": av["display"],
            "homeNum": hv["num"], "awayNum": av["num"],
        })

    # Hitung & tampilkan passPct otomatis bila ESPN hanya mengirim totalPasses + accuratePasses
    if "passPct" not in nh and (nh.get("totalPasses", 0) > 0 or na.get("totalPasses", 0) > 0):
        hpct = round(nh.get("accuratePasses", 0) / nh["totalPasses"] * 100, 1) if nh.get("totalPasses", 0) > 0 else 0.0
        apct = round(na.get("accuratePasses", 0) / na["totalPasses"] * 100, 1) if na.get("totalPasses", 0) > 0 else 0.0
        nh["passPct"], na["passPct"] = hpct, apct
        stats_rows.append({
            "key": "passPct", "label": "Akurasi Operan (%)",
            "homeDisplay": f"{hpct}%", "awayDisplay": f"{apct}%",
            "homeNum": hpct, "awayNum": apct,
        })

    rosters = _parse_rosters(data, hid, aid)
    events = _parse_events(data, hid, aid)
    st_obj = h_comp.get("status") or {}
    st_t = st_obj.get("type") or {}
    state = str(st_t.get("state") or em.get("state") or "post")
    status_text = str(st_t.get("shortDetail") or em.get("statusText") or "FT")
    max_min = max(90, max([e["minute"] for e in events], default=0)) if state == "post" else max(15, _parse_minute(st_obj.get("displayClock") or ""), max([e["minute"] for e in events], default=0))
    max_min = min(150, max_min)
    officials = gi.get("officials") or []
    ref = (officials[0] if (officials and isinstance(officials[0], dict)) else {}).get("displayName") or "-"

    # Sinkronkan skor & status terbaru ke daftar scoreboard
    if eid and eid in STATE["matches"]:
        STATE["matches"][eid]["state"] = state
        STATE["matches"][eid]["statusText"] = status_text
        if home_hc.get("score") not in (None, ""):
            STATE["matches"][eid]["home"]["score"] = str(hs)
        if away_hc.get("score") not in (None, ""):
            STATE["matches"][eid]["away"]["score"] = str(as_)

    parsed = {
        "ok": True, "eventId": eid, "league": lcode,
        "leagueLogo": STATE["league_logos"].get(lcode, ""),
        "hasStats": bool(stats_rows), "maxMinute": max_min,
        "state": state, "statusText": status_text,
        "venue": vn or em.get("venue") or "-", "city": vc,
        "attendance": gi.get("attendance"), "referee": ref,
        "home": {
            "id": hid,
            "name": ht.get("displayName") or em.get("home", {}).get("fullName") or "Home",
            "abbr": str(ht.get("abbreviation") or em.get("home", {}).get("abbr") or "HOM")[:5],
            "logo": _extract_logo(ht) or STATE["logos"].get(hid, ""),
            "color": _norm_color(ht.get("color"), "#dd0000"),
            "score": hs, "formation": rosters["home"]["formation"],
        },
        "away": {
            "id": aid,
            "name": at.get("displayName") or em.get("away", {}).get("fullName") or "Away",
            "abbr": str(at.get("abbreviation") or em.get("away", {}).get("abbr") or "AWY")[:5],
            "logo": _extract_logo(at) or STATE["logos"].get(aid, ""),
            "color": _norm_color(at.get("color"), "#38bdf8"),
            "score": as_, "formation": rosters["away"]["formation"],
        },
        "stats": stats_rows, "rosters": rosters, "events": events,
        "momentum": _build_momentum(events, max_min, nh.get("possessionPct", 50.0), na.get("possessionPct", 50.0), _det_seed(eid or f"{hid}-{aid}")),
        "svm": _compute_svm(nh, na, hs, as_),
    }
    if eid:
        STATE["summaries"][eid] = parsed
    return json.dumps(parsed, ensure_ascii=False)


# ---------- QUERIES ----------
def py_get_filtered_matches(league_code="ALL", status_filter="ALL", search_q=""):
    q = _norm_key(search_q)
    rows = []
    for m in STATE["matches"].values():
        if league_code and league_code != "ALL" and m["league"] != league_code:
            continue
        if status_filter and status_filter != "ALL" and m["state"] != status_filter:
            continue
        if q:
            hay = _norm_key(
                f"{m['league']} {m['leagueName']} {m['venue']} {m.get('city', '')} "
                f"{m['home']['name']} {m['home']['fullName']} {m['away']['name']} {m['away']['fullName']}"
            )
            if q not in hay:
                continue
        rows.append({**m, "leagueLogo": STATE["league_logos"].get(m["league"], m.get("leagueLogo", ""))})
    rows.sort(key=_match_sort_key)
    return json.dumps({"matches": rows}, ensure_ascii=False)


def py_get_match_analysis(event_id):
    res = STATE["summaries"].get(str(event_id or ""))
    return json.dumps(res if res else {"ok": False, "error": "Summary belum dimuat."}, ensure_ascii=False)


def py_run_svm_insight(event_id):
    res = STATE["summaries"].get(str(event_id or ""))
    return json.dumps({"ok": True, "svm": res.get("svm")} if res else {"ok": False, "error": "Summary kosong."}, ensure_ascii=False)


def py_get_standings(league_code="EPL"):
    lc = str(league_code or "EPL")
    return json.dumps({
        "league": lc,
        "name": LEAGUE_MAP.get(lc, {}).get("name", lc),
        "leagueLogo": STATE["league_logos"].get(lc, ""),
        "groups": STATE["standings"].get(lc) or [],
    }, ensure_ascii=False)


def py_get_teams(league_code="ALL", search_q=""):
    q = _norm_key(search_q)
    lc = str(league_code or "ALL")
    out = []
    for t in STATE["teams"].values():
        if lc != "ALL" and lc not in (t.get("leagues") or []) and t.get("league") != lc:
            continue
        if q:
            hay = _norm_key(
                f"{t['name']} {t.get('shortName', '')} {t['abbr']} {t.get('stadium', '')} "
                f"{t.get('city', '')} {t.get('country', '')} {t.get('coach', '')} "
                f"{t.get('manager', '')} {t.get('president', '')} {t.get('owner', '')} "
                f"{t.get('sponsor', '')} {t.get('shirt_supplier', '')} {t.get('nickname', '')}"
            )
            if q not in hay:
                continue
        out.append({
            **t,
            "squadSize": len(STATE["rosters_by_team"].get(t["id"]) or []),
            "rosterLoaded": t["id"] in STATE["rosters_by_team"],
        })
    out.sort(key=lambda t: t["name"])
    return json.dumps({"teams": out}, ensure_ascii=False)


def _find_best_standing_row(team_id, preferred_league="ALL"):
    tid = str(team_id or "")
    pref = str(preferred_league or "ALL")
    if pref != "ALL" and pref in STATE["standings"]:
        order = [pref]
    else:
        domestic = [lc for lc in DOMESTIC_LEAGUE_CODES if lc in STATE["standings"]]
        others = [lc for lc in STATE["standings"] if lc not in domestic]
        order = domestic + others

    best = None
    for lc in order:
        for g in (STATE["standings"].get(lc) or []):
            for r in (g.get("rows") or []):
                if str(r.get("teamId")) == tid:
                    cand = {"league": lc, "leagueName": LEAGUE_MAP.get(lc, {}).get("name", lc), **r}
                    # Prioritaskan liga domestik bila ditemukan, atau jumlah main terbanyak
                    if best is None or (cand["league"] in DOMESTIC_LEAGUE_CODES and best["league"] not in DOMESTIC_LEAGUE_CODES) or (
                        (cand["league"] in DOMESTIC_LEAGUE_CODES) == (best["league"] in DOMESTIC_LEAGUE_CODES)
                        and cand["played"] > best["played"]
                    ):
                        best = cand
    return best


def py_get_team_profile(team_id, pos_filter="ALL"):
    tid = str(team_id or "")
    rec = STATE["teams"].get(tid)
    if not rec:
        return json.dumps({"ok": False, "error": "Klub tidak ditemukan."})
    _apply_club_override(rec)
    pf = str(pos_filter or "ALL").upper().strip()
    all_p = STATE["rosters_by_team"].get(tid) or []
    filtered = all_p if pf == "ALL" else [p for p in all_p if p["position"] == pf]
    pos_counts = {p: 0 for p in ALL_POSITIONS}
    unverified_count = 0
    for p in all_p:
        if p["position"] in pos_counts:
            pos_counts[p["position"]] += 1
        else:
            unverified_count += 1
    pos_counts["UNK"] = unverified_count

    # Hanya lima pertandingan selesai terbaru; laga terjadwal/live tidak masuk form.
    recent_matches = [
        m for m in STATE["matches"].values()
        if m.get("state") == "post" and (
            str(m.get("home", {}).get("id") or "") == tid
            or str(m.get("away", {}).get("id") or "") == tid
        )
    ]
    recent_matches.sort(key=_match_sort_key)

    return json.dumps({
        "ok": True,
        "team": {**rec, "squadSize": len(all_p), "rosterLoaded": tid in STATE["rosters_by_team"]},
        "leagueLogo": STATE["league_logos"].get(rec.get("league") or "", ""),
        "standing": _find_best_standing_row(tid, "ALL"),
        "recentMatches": recent_matches[:5],
        "players": filtered, "totalPlayers": len(all_p),
        "posCounts": pos_counts, "positions": ALL_POSITIONS,
        "unverifiedPositionCount": unverified_count,
    }, ensure_ascii=False)


# ---------- TRACKING TAKTIK ----------
def _formation_coords(fstr, side):
    parts = []
    for tok in str(fstr or "").replace(" ", "").split("-"):
        try:
            n = int(tok)
            if 1 <= n <= 6:
                parts.append(n)
        except Exception:
            pass
    lines = parts if (sum(parts) == 10 and len(parts) >= 2) else [4, 3, 3]
    coords = [(6.0 if side == "home" else 94.0, 50.0)]
    for li, cnt in enumerate(lines):
        frac = (li + 1) / (len(lines) + 1)
        x = 12.0 + frac * 46.0 if side == "home" else 88.0 - frac * 46.0
        for pi in range(cnt):
            coords.append((x, 50.0 if cnt == 1 else 14.0 + (pi / (cnt - 1)) * 72.0))
    while len(coords) < 11:
        coords.append((30.0 if side == "home" else 70.0, 50.0))
    return coords[:11]


def py_get_tracking_frame(event_id, minute=16, team_filter="ALL"):
    """Return only provider-backed tracking data. ESPN summary feed used here
    contains lineups/events/momentum but no timestamped player coordinates.
    Never fabricate player or ball positions from formation/momentum.
    """
    eid = str(event_id or "")
    m_num = max(1, min(150, _to_int(minute, 16)))
    summary = STATE["summaries"].get(eid)
    if not summary:
        return json.dumps({"ok": False, "dataAvailable": False, "minute": m_num,
                           "players": [], "ball": None, "phase": "Data belum tersedia",
                           "activeEvent": "", "message": "Summary pertandingan belum tersedia."}, ensure_ascii=False)
    return json.dumps({
        "ok": True, "dataAvailable": False, "source": "ESPN match summary",
        "minute": m_num, "homeForm": summary.get("home", {}).get("formation") or "—",
        "awayForm": summary.get("away", {}).get("formation") or "—",
        "players": [], "ball": None, "phase": "Tracking aktual tidak tersedia",
        "momentum": None, "activeEvent": "",
        "message": "Feed ESPN yang terhubung belum menyediakan koordinat pemain per waktu. NEXSPORT tidak membuat posisi atau lintasan sintetis. Gunakan tab Timeline, Statistik, dan Lineup untuk data pertandingan yang tercatat."
    }, ensure_ascii=False)


# ---------- POISSON + SVM ----------
def _poisson_pmf(lam, k):
    lam = max(0.05, min(6.0, float(lam)))
    return math.exp(-lam) * (lam ** k) / math.factorial(k)


def _find_team_standing_stats(team_id, league_code):
    row = _find_best_standing_row(team_id, league_code)
    if not row:
        return {
            "found": False, "league": "", "played": 0,
            "gfPerGame": 1.35, "gaPerGame": 1.30, "avgLeague": 1.35,
            "ptsPerGame": 1.35, "rank": 0,
        }
    lc = row["league"]
    all_rows = [r for g in (STATE["standings"].get(lc) or []) for r in (g.get("rows") or [])]
    tot_gf = sum(r["gf"] for r in all_rows)
    tot_m = sum(r["played"] for r in all_rows)
    avg = max(0.85, min(2.4, (tot_gf / tot_m) if tot_m > 0 else 1.35))
    mp = max(0, row["played"])
    # Bayesian smoothing ringan bila sampel laga < 6 agar xG tidak ekstrem
    smooth_k = 2.0 if mp < 6 else 0.0
    gf_pg = (row["gf"] + smooth_k * avg) / max(1.0, mp + smooth_k)
    ga_pg = (row["ga"] + smooth_k * avg) / max(1.0, mp + smooth_k)
    pts_pg = (row["pts"] / mp) if mp > 0 else 1.35
    return {
        "found": True, "league": lc, "played": mp,
        "gfPerGame": gf_pg, "gaPerGame": ga_pg,
        "avgLeague": avg, "ptsPerGame": pts_pg, "rank": row["rank"],
    }


def _linear_regression_fit_predict(samples, target, features):
    """OLS dengan ridge kecil agar stabil pada sampel pertandingan terbatas."""
    if not samples:
        return None
    n_features = len(features)
    xtx = [[0.0] * (n_features + 1) for _ in range(n_features + 1)]
    xty = [0.0] * (n_features + 1)
    for row, y in zip(samples, target):
        x = [1.0] + [float(v) for v in row]
        for i in range(n_features + 1):
            xty[i] += x[i] * float(y)
            for j in range(n_features + 1):
                xtx[i][j] += x[i] * x[j]
    for i in range(1, n_features + 1):
        xtx[i][i] += 0.08
    # Eliminasi Gauss-Jordan dengan pivot parsial.
    a = [xtx[i][:] + [xty[i]] for i in range(n_features + 1)]
    for col in range(n_features + 1):
        pivot = max(range(col, n_features + 1), key=lambda r: abs(a[r][col]))
        if abs(a[pivot][col]) < 1e-9:
            return None
        a[col], a[pivot] = a[pivot], a[col]
        div = a[col][col]
        a[col] = [v / div for v in a[col]]
        for r in range(n_features + 1):
            if r == col:
                continue
            factor = a[r][col]
            a[r] = [a[r][c] - factor * a[col][c] for c in range(n_features + 2)]
    return [a[i][-1] for i in range(n_features + 1)]


def _recent_team_form(team_id, matches, before_date=None):
    rows = []
    for m in matches:
        if before_date and str(m.get("date") or "") >= str(before_date):
            continue
        if m.get("state") != "post":
            continue
        h, a = m.get("home") or {}, m.get("away") or {}
        try:
            hs, ass = float(h.get("score")), float(a.get("score"))
        except (TypeError, ValueError):
            continue
        if str(h.get("id")) == str(team_id):
            rows.append((m.get("date") or "", hs, ass, 1.0 if hs > ass else (0.5 if hs == ass else 0.0)))
        elif str(a.get("id")) == str(team_id):
            rows.append((m.get("date") or "", ass, hs, 1.0 if ass > hs else (0.5 if ass == hs else 0.0)))
    rows.sort(key=lambda x: x[0])
    rows = rows[-5:]
    if not rows:
        return None
    n = len(rows)
    return {
        "gf": sum(x[1] for x in rows) / n,
        "ga": sum(x[2] for x in rows) / n,
        "points": sum(x[3] * 3 if x[3] != 0.5 else 1 for x in rows) / n,
        "played": n,
    }


def py_export_historical_matches():
    """Ekspor seluruh hasil ESPN yang selesai untuk cache browser lokal."""
    rows = [m for m in STATE["matches"].values() if m.get("state") == "post"]
    return json.dumps({"schema": 1, "source": "ESPN scoreboard", "exportedAt": datetime.now(WIB).isoformat(), "matches": rows}, ensure_ascii=False)


def py_import_historical_matches(raw_json_str):
    """Pulihkan cache hasil ESPN dari IndexedDB; hanya hasil selesai."""
    data = _safe_load_dict(raw_json_str)
    loaded = 0
    for m in (data.get("matches") or []):
        if not isinstance(m, dict) or not m.get("id") or m.get("state") != "post":
            continue
        lc = str(m.get("league") or "")
        if lc not in LEAGUE_MAP:
            continue
        home, away = m.get("home") or {}, m.get("away") or {}
        try:
            float(home.get("score")); float(away.get("score"))
        except (TypeError, ValueError):
            continue
        if not home.get("id") or not away.get("id") or str(home.get("id")) == str(away.get("id")):
            continue
        STATE["matches"][str(m["id"])] = m
        for side in (m.get("home") or {}, m.get("away") or {}):
            tid = str(side.get("id") or "")
            if tid and tid not in STATE["teams"]:
                _register_team({"id": tid, "displayName": side.get("fullName") or side.get("name"), "shortDisplayName": side.get("name"), "abbreviation": side.get("abbr"), "logo": side.get("logo"), "color": side.get("color")}, lc)
        loaded += 1
    return json.dumps({"ok": True, "loaded": loaded}, ensure_ascii=False)


def py_trim_historical_matches(start_iso):
    """Batasi arsip hasil selesai ke rolling 365 hari; laga live/terjadwal tetap utuh."""
    cutoff = str(start_iso or "")
    removed = 0
    for mid, match in list(STATE["matches"].items()):
        if match.get("state") != "post":
            continue
        match_date = str(match.get("date") or "")
        if match_date and match_date < cutoff:
            del STATE["matches"][mid]
            removed += 1
    return json.dumps({"ok": True, "removed": removed}, ensure_ascii=False)


def py_get_historical_match_stats(league_code="ALL"):
    """Ringkasan pertandingan selesai yang dimuat langsung dari scoreboard ESPN."""
    rows = [m for m in STATE["matches"].values()
            if m.get("state") == "post" and (league_code == "ALL" or m.get("league") == league_code)]
    teams = set()
    for m in rows:
        for side in (m.get("home") or {}, m.get("away") or {}):
            if side.get("id"):
                teams.add(str(side["id"]))
    return json.dumps({"ok": True, "matches": len(rows), "teams": len(teams),
                       "source": "ESPN scoreboard", "league": league_code}, ensure_ascii=False)


def _ai_project_starting_xi(roster):
    """Rule-based AI projection: pilih XI 4-3-3 dari pool pemain klub, bukan lineup resmi."""
    players = [dict(x) for x in (roster or []) if isinstance(x, dict) and x.get("name")]
    if not players:
        return {"formation": "4-3-3", "starters": [], "bench": [], "confidence": "Tidak tersedia", "basis": "Pool pemain klub belum tersedia"}
    def pos(p): return str(p.get("position") or "").upper()
    groups = {
        "GK": ["GK"],
        "DEF": ["LB", "RB", "CB"],
        "MID": ["DMF", "CMF", "LMF", "RMF", "AMF"],
        "ATT": ["LWF", "RWF", "CF", "SS", "ST"],
    }
    def score(p, group):
        q = pos(p); v = 50.0
        if q in groups[group]: v += 35
        elif group == "DEF" and q in ("DMF",): v += 8
        elif group == "MID" and q in ("SS", "LWF", "RWF"): v += 5
        elif group == "ATT" and q in ("AMF", "CMF"): v += 3
        else: v -= 18
        age = p.get("age")
        try:
            age = float(age)
            if 22 <= age <= 29: v += 5
            elif 19 <= age <= 32: v += 2
            elif age > 35: v -= 3
        except Exception: pass
        if p.get("posExact"): v += 3
        if p.get("headshot"): v += 1
        # Stable tie-breaker; not presented as measured player performance.
        jersey = str(p.get("jersey") or "")
        try: v += max(0, 2 - abs(int(jersey) - 10) * 0.03)
        except Exception: pass
        return v
    selected, used = [], set()
    # Slot spesifik menjaga keseimbangan posisi 4-3-3 (2 CB, LB, RB; DMF, CMF, AMF; dua sayap + striker).
    slots = [("GK", ["GK"]), ("CB", ["CB"]), ("CB", ["CB"]), ("LB", ["LB", "LMF"]), ("RB", ["RB", "RMF"]),
             ("DMF", ["DMF", "CMF"]), ("CMF", ["CMF", "AMF", "DMF"]), ("AMF", ["AMF", "CMF", "SS"]),
             ("LWF", ["LWF", "LW", "SS", "CF"]), ("ST", ["ST", "CF", "SS"]), ("RWF", ["RWF", "RW", "SS", "CF"])]
    for role, accepted in slots:
        candidates = [x for x in players if str(x.get("id")) not in used]
        candidates.sort(key=lambda x: (80 if pos(x) == role else (65 if pos(x) in accepted else 30 + score(x, "MID")/10), score(x, "MID")), reverse=True)
        if candidates:
            x = candidates[0]
            x["aiScore"] = round(80 if pos(x) == role else (65 if pos(x) in accepted else 45), 1)
            x["projectedRole"] = role
            selected.append(x); used.add(str(x.get("id")))
    # If pool is smaller than 11, use remaining players transparently as flexible roles.
    for x in sorted([x for x in players if str(x.get("id")) not in used], key=lambda x: max(score(x,g) for g in groups), reverse=True):
        if len(selected) >= min(11, len(players)): break
        x["aiScore"] = round(max(score(x,g) for g in groups), 1)
        x["projectedRole"] = "FLEX"
        selected.append(x); used.add(str(x.get("id")))
    bench = []
    for x in sorted([x for x in players if str(x.get("id")) not in used], key=lambda x: max(score(x,g) for g in groups), reverse=True)[:7]:
        x["aiScore"] = round(max(score(x,g) for g in groups), 1); bench.append(x)
    conf = "Tinggi" if len(players) >= 18 else ("Sedang" if len(players) >= 11 else "Rendah")
    return {"formation": "4-3-3", "starters": selected[:11], "bench": bench, "confidence": conf,
            "basis": "AI heuristik: kecocokan posisi, kelengkapan roster, rentang usia, dan kualitas metadata; bukan performa live atau lineup resmi"}


def py_predict_linear_regression(home_id, away_id, league_code="ALL"):
    hid, aid = str(home_id or ""), str(away_id or "")
    if not hid or not aid or hid == aid:
        return json.dumps({"ok": False, "error": "Pilih dua klub berbeda."})
    ht = STATE["teams"].get(hid) or {"name": "Home", "abbr": "HOM"}
    at = STATE["teams"].get(aid) or {"name": "Away", "abbr": "AWY"}
    matches = [m for m in STATE["matches"].values()
               if m.get("state") == "post"
               and (league_code == "ALL" or m.get("league") == league_code)
               and (m.get("home") or {}).get("id") and (m.get("away") or {}).get("id")]
    matches.sort(key=lambda m: str(m.get("date") or ""))

    # Bentuk dataset supervised dari laga selesai. Fitur setiap sampel hanya
    # memakai lima laga sebelumnya, agar hasil pertandingan itu sendiri tidak bocor.
    # Index hasil per klub sekali saja. Versi sebelumnya memindai seluruh
    # pertandingan untuk setiap sampel (O(N^2)) sehingga browser tampak freeze.
    team_history = {}
    for row in matches:
        if row.get("state") != "post":
            continue
        rh, ra = row.get("home") or {}, row.get("away") or {}
        try:
            gh, ga = float(rh.get("score")), float(ra.get("score"))
        except (TypeError, ValueError):
            continue
        dt = str(row.get("date") or "")
        hid0, aid0 = str(rh.get("id") or ""), str(ra.get("id") or "")
        if hid0:
            team_history.setdefault(hid0, []).append((dt, gh, ga, 3.0 if gh > ga else (1.0 if gh == ga else 0.0)))
        if aid0:
            team_history.setdefault(aid0, []).append((dt, ga, gh, 3.0 if ga > gh else (1.0 if ga == gh else 0.0)))
    for rows in team_history.values():
        rows.sort(key=lambda x: x[0])

    def indexed_form(team_id, before_date=None):
        rows = team_history.get(str(team_id), [])
        if before_date:
            end = bisect_left([x[0] for x in rows], str(before_date))
            rows = rows[max(0, end - 5):end]
        else:
            rows = rows[-5:]
        if not rows:
            return None
        n = len(rows)
        return {"gf": sum(x[1] for x in rows) / n, "ga": sum(x[2] for x in rows) / n,
                "points": sum(x[3] for x in rows) / n, "played": n}

    samples_h, targets_h, samples_a, targets_a = [], [], [], []
    for m in matches:
        h, a = m.get("home") or {}, m.get("away") or {}
        try:
            hg, ag = float(h.get("score")), float(a.get("score"))
        except (TypeError, ValueError):
            continue
        hf = indexed_form(h.get("id"), m.get("date"))
        af = indexed_form(a.get("id"), m.get("date"))
        if not hf or not af:
            continue
        samples_h.append([hf["gf"], af["ga"], hf["ga"], af["gf"], 1.0, hf["points"], af["points"]])
        targets_h.append(hg)
        samples_a.append([af["gf"], hf["ga"], af["ga"], hf["gf"], 0.0, af["points"], hf["points"]])
        targets_a.append(ag)

    home_form = indexed_form(hid)
    away_form = indexed_form(aid)

    def recent_detail(team_id):
        rows = team_history.get(str(team_id), [])[-5:]
        out, wins, draws, losses = [], 0, 0, 0
        for dt, gf, ga, pts in reversed(rows):
            source = next((m for m in reversed(matches) if str(m.get("date") or "") == dt and str((m.get("home") or {}).get("id") or "") == str(team_id)), None)
            if source:
                is_home = True; opponent = (source.get("away") or {}).get("name") or "Lawan"
            else:
                source = next((m for m in reversed(matches) if str(m.get("date") or "") == dt and str((m.get("away") or {}).get("id") or "") == str(team_id)), None)
                is_home = False; opponent = (source.get("home") or {}).get("name") if source else "Lawan"
            result = "W" if pts == 3 else ("D" if pts == 1 else "L")
            wins += result == "W"; draws += result == "D"; losses += result == "L"
            out.append({"date": dt, "opponent": opponent, "homeAway": "home" if is_home else "away", "result": result, "score": f"{int(gf)}-{int(ga)}"})
        n = len(rows) or 1
        return {"last5": out, "formSummary": f"{wins}M {draws}S {losses}K", "avgGF": round(sum(x[1] for x in rows)/n, 2), "avgGA": round(sum(x[2] for x in rows)/n, 2), "avgPoints": round(sum(x[3] for x in rows)/n, 2)}

    home_recent = recent_detail(hid)
    away_recent = recent_detail(aid)
    home_squad = STATE["rosters_by_team"].get(hid) or []
    away_squad = STATE["rosters_by_team"].get(aid) or []
    home_xi = _ai_project_starting_xi(home_squad)
    away_xi = _ai_project_starting_xi(away_squad)
    enough = len(samples_h) >= 6 and len(samples_a) >= 6 and home_form is not None and away_form is not None
    if not enough:
        return json.dumps({"ok": False, "error": "Data historis ESPN belum cukup untuk melatih Linear Regression. Tekan 'Muat Data Historis ESPN (12 Bulan)' lalu coba lagi. Pastikan klub memiliki minimal beberapa pertandingan selesai."}, ensure_ascii=False)
    bh = _linear_regression_fit_predict(samples_h, targets_h, samples_h[0])
    ba = _linear_regression_fit_predict(samples_a, targets_a, samples_a[0])
    if not bh or not ba:
        return json.dumps({"ok": False, "error": "Model regresi gagal dilatih dari data pertandingan ESPN yang tersedia."})
    xh = [1.0, home_form["gf"], away_form["ga"], home_form["ga"], away_form["gf"], 1.0, home_form["points"], away_form["points"]]
    xa = [1.0, away_form["gf"], home_form["ga"], away_form["ga"], home_form["gf"], 0.0, away_form["points"], home_form["points"]]
    pred_h = sum(c * x for c, x in zip(bh, xh))
    pred_a = sum(c * x for c, x in zip(ba, xa))
    model_source = "Linear Regression OLS · Data historis ESPN · rolling 5 laga"
    lam_h = max(0.05, min(5.0, pred_h))
    lam_a = max(0.05, min(5.0, pred_a))

    # Konversi estimasi gol regresi ke distribusi skor Poisson untuk peluang 1X2.
    ph = pd = pa = btts = over25 = 0.0
    scores = []
    for i in range(9):
        pi = _poisson_pmf(lam_h, i)
        for j in range(9):
            prob = pi * _poisson_pmf(lam_a, j)
            if i > j: ph += prob
            elif i == j: pd += prob
            else: pa += prob
            if i > 0 and j > 0: btts += prob
            if i + j > 2: over25 += prob
            scores.append({"score": f"{i}-{j}", "prob": round(prob * 100, 1)})
    total = ph + pd + pa or 1.0
    scores.sort(key=lambda x: -x["prob"])
    return json.dumps({
        "ok": True, "model": "LINEAR REGRESSION", "modelSource": model_source,
        "trainingMatches": len(samples_h), "trained": enough, "historicalSource": "ESPN scoreboard",
        "home": {"id": hid, "name": ht["name"], "abbr": ht["abbr"], "logo": ht.get("logo", ""), "xG": round(lam_h, 2), "recentGames": home_form["played"], **home_recent, "squadAvailable": bool(home_xi["starters"]), "squadProjection": [{"name": p.get("name", "Pemain"), "position": p.get("position", "POS"), "jersey": p.get("jersey", ""), "aiScore": p.get("aiScore"), "role": p.get("projectedRole")} for p in home_xi["starters"]], "squadBench": [{"name": p.get("name", "Pemain"), "position": p.get("position", "POS"), "jersey": p.get("jersey", ""), "aiScore": p.get("aiScore")} for p in home_xi["bench"]], "squadFormation": home_xi["formation"], "squadConfidence": home_xi["confidence"], "squadBasis": home_xi["basis"]},
        "away": {"id": aid, "name": at["name"], "abbr": at["abbr"], "logo": at.get("logo", ""), "xG": round(lam_a, 2), "recentGames": away_form["played"], **away_recent, "squadAvailable": bool(away_xi["starters"]), "squadProjection": [{"name": p.get("name", "Pemain"), "position": p.get("position", "POS"), "jersey": p.get("jersey", ""), "aiScore": p.get("aiScore"), "role": p.get("projectedRole")} for p in away_xi["starters"]], "squadBench": [{"name": p.get("name", "Pemain"), "position": p.get("position", "POS"), "jersey": p.get("jersey", ""), "aiScore": p.get("aiScore")} for p in away_xi["bench"]], "squadFormation": away_xi["formation"], "squadConfidence": away_xi["confidence"], "squadBasis": away_xi["basis"]},
        "probHome": round(ph / total * 100, 1), "probDraw": round(pd / total * 100, 1), "probAway": round(pa / total * 100, 1),
        "btts": round(btts * 100, 1), "over25": round(over25 * 100, 1), "under25": round(max(0.0, 100.0-over25*100), 1),
        "homeCleanSheet": round(sum(_poisson_pmf(lam_a, j) for j in range(9)) * 100 * _poisson_pmf(lam_h, 0), 1),
        "awayCleanSheet": round(sum(_poisson_pmf(lam_h, i) for i in range(9)) * 100 * _poisson_pmf(lam_a, 0), 1),
        "topScores": scores[:6], "expectedTotalGoals": round(lam_h + lam_a, 2),
    }, ensure_ascii=False)

def py_predict_poisson(home_id, away_id, league_code="ALL"):
    hid, aid = str(home_id or ""), str(away_id or "")
    if not hid or not aid or hid == aid:
        return json.dumps({"ok": False, "error": "Pilih dua klub berbeda."})
    ht = STATE["teams"].get(hid) or {"name": "Home", "abbr": "HOM"}
    at = STATE["teams"].get(aid) or {"name": "Away", "abbr": "AWY"}
    hs = _find_team_standing_stats(hid, league_code)
    as_ = _find_team_standing_stats(aid, league_code)
    avg = (hs["avgLeague"] + as_["avgLeague"]) / 2.0
    lam_h = max(0.25, min(4.2, (hs["gfPerGame"] / avg) * (as_["gaPerGame"] / avg) * avg * 1.12))
    lam_a = max(0.25, min(4.0, (as_["gfPerGame"] / avg) * (hs["gaPerGame"] / avg) * avg))
    ph = pd = pa = btts = over25 = 0.0
    scores = []
    for i in range(11):
        pi = _poisson_pmf(lam_h, i)
        for j in range(11):
            p = pi * _poisson_pmf(lam_a, j)
            if i > j:
                ph += p
            elif i == j:
                pd += p
            else:
                pa += p
            if i > 0 and j > 0:
                btts += p
            if i + j > 2:
                over25 += p
            if i <= 5 and j <= 5:
                scores.append({"score": f"{i}-{j}", "prob": round(p * 100, 1)})
    tot = ph + pd + pa or 1.0
    scores.sort(key=lambda s: -s["prob"])
    dxg = lam_h - lam_a
    svms, _ = SVM_MODEL.decision([
        (hs["ptsPerGame"] - as_["ptsPerGame"]) * 8.0, dxg * 4.0, dxg * 2.2,
        dxg * 1.4, 0.5, dxg * 0.9, (hs["ptsPerGame"] - as_["ptsPerGame"]) * 3.0,
    ])
    sh, sd, sa = _prob_from_score(svms)
    return json.dumps({
        "ok": True,
        "home": {"id": hid, "name": ht["name"], "abbr": ht["abbr"], "logo": ht.get("logo", ""), "xG": round(lam_h, 2), "rank": hs["rank"], "sampleGames": hs["played"], "leagueRef": hs["league"]},
        "away": {"id": aid, "name": at["name"], "abbr": at["abbr"], "logo": at.get("logo", ""), "xG": round(lam_a, 2), "rank": as_["rank"], "sampleGames": as_["played"], "leagueRef": as_["league"]},
        "expectedTotalGoals": round(lam_h + lam_a, 2),
        "probHome": round(ph / tot * 100, 1), "probDraw": round(pd / tot * 100, 1), "probAway": round(pa / tot * 100, 1),
        "btts": round(btts * 100, 1), "over25": round(over25 * 100, 1),
        "topScores": scores[:6], "usingStandingsData": hs["found"] or as_["found"],
        "svmCheck": {"decision": round(svms, 3), "probHome": sh, "probDraw": sd, "probAway": sa},
    }, ensure_ascii=False)
