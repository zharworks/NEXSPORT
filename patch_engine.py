import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent
SRC_CANDIDATES = [ROOT / "engine.py.txt", ROOT / "engine.py"]
SRC = next((p for p in SRC_CANDIDATES if p.is_file()), None)
if SRC is None:
    print("[ERROR] engine.py.txt maupun engine.py tidak ditemukan di:", ROOT)
    sys.exit(1)

raw = SRC.read_text(encoding="utf-8").replace("\r\n", "\n")

if 'ENGINE_VERSION = "3.4.0-pyodide"' in raw:
    print("[OK] File sudah berada di versi 3.4.0-pyodide.")
    if SRC.name != "engine.py":
        (ROOT / "engine.py").write_text(raw, encoding="utf-8")
        print("[OK] Disalin ke engine.py")
    sys.exit(0)


def replace_span(text, start_marker, end_marker, replacement, label):
    s = text.find(start_marker)
    if s == -1:
        raise RuntimeError(f"Anchor awal tidak ditemukan ({label}): {start_marker!r}")
    e = text.find(end_marker, s + len(start_marker))
    if e == -1:
        raise RuntimeError(f"Anchor akhir tidak ditemukan ({label}): {end_marker!r}")
    return text[:s] + replacement + text[e:]


# 1. Versi engine
if 'ENGINE_VERSION = "3.3.0-pyodide"' not in raw:
    raise RuntimeError("ENGINE_VERSION 3.3.0-pyodide tidak ditemukan. Pastikan memakai engine.py.txt terbaru.")
raw = raw.replace('ENGINE_VERSION = "3.3.0-pyodide"', 'ENGINE_VERSION = "3.4.0-pyodide"', 1)

# 2. Tambah CLUB_ALIAS_INDEX
old_ov_block = (
    "# Override lokal opsional (dari overrides.json & edit langsung di aplikasi).\n"
    "CLUB_OVERRIDES = {}\n"
    "PLAYER_POS_OVERRIDES = {}"
)
new_ov_block = (
    "# Override lokal opsional (dari overrides.json & edit langsung di aplikasi).\n"
    "CLUB_OVERRIDES = {}\n"
    "CLUB_ALIAS_INDEX = {}\n"
    "PLAYER_POS_OVERRIDES = {}"
)
if old_ov_block not in raw:
    raise RuntimeError("Blok CLUB_OVERRIDES tidak ditemukan.")
raw = raw.replace(old_ov_block, new_ov_block, 1)

# 3. _find_override_entries & _apply_club_override (dukungan president, owner, leagues, WCL guard)
new_apply_override = r'''def _find_override_entries(rec):
    base_keys = [
        _norm_key(rec.get("id")),
        _norm_key(rec.get("abbr")),
        _norm_key(rec.get("name")),
        _norm_key(rec.get("shortName")),
    ]
    candidates = []
    for k in base_keys:
        if k:
            candidates.append(k)
            mapped = CLUB_ALIAS_INDEX.get(k)
            if mapped:
                candidates.append(mapped)

    tid = _norm_key(rec.get("id"))
    league_code = str(rec.get("league") or "").strip()
    league_slug = LEAGUE_MAP.get(league_code, {}).get("slug", "").lower()
    if tid and league_slug:
        candidates.append(f"{league_slug}:{tid}")
    if tid:
        candidates.extend(k for k in CLUB_OVERRIDES if k.endswith(f":{tid}"))

    seen = set()
    matched = []
    for ck in candidates:
        if ck and ck not in seen and ck in CLUB_OVERRIDES:
            seen.add(ck)
            matched.append(CLUB_OVERRIDES[ck])
    return matched


def _apply_club_override(rec):
    aliases = {
        "sponsor": ("sponsor", "kit_sponsor"),
        "stadium": ("stadium", "venue"),
        "capacity": ("capacity",),
        "city": ("city",),
        "country": ("country",),
        "founded": ("founded",),
        "nickname": ("nickname",),
        "shirt_supplier": ("shirt_supplier",),
        "president": ("president", "chairman", "presiden"),
        "owner": ("owner", "pemilik"),
    }
    rec_leagues = set(rec.get("leagues") or ([] if not rec.get("league") else [rec.get("league")]))
    is_wcl_only = rec_leagues == {"WCL"} or (not rec_leagues and rec.get("league") == "WCL")

    for ov in _find_override_entries(rec):
        if not isinstance(ov, dict):
            continue
        ov_lgs_upper = {
            str(lc).strip().upper()
            for lc in (ov.get("leagues") or [])
            if str(lc).strip().upper() in LEAGUE_MAP
        }
        # Hindari menyalin pelatih/liga tim putra ke tim putri WCL
        if is_wcl_only and "WCL" not in ov_lgs_upper:
            for field in ("stadium", "capacity", "city", "country", "founded", "sponsor", "shirt_supplier"):
                val = next((str(ov.get(fk) or "").strip() for fk in aliases[field] if str(ov.get(fk) or "").strip()), "")
                if val and not rec.get(field):
                    rec[field] = val
                    if field == "stadium":
                        rec["venue"] = val
            continue

        for field, field_keys in aliases.items():
            val = next((str(ov.get(fk) or "").strip() for fk in field_keys if str(ov.get(fk) or "").strip()), "")
            if val:
                rec[field] = val
                if field == "stadium":
                    rec["venue"] = val

        # Jangan menimpa pelatih live ESPN kecuali forceCoach=True atau ESPN kosong
        ov_coach = next((str(ov.get(fk) or "").strip() for fk in ("coach", "manager") if str(ov.get(fk) or "").strip()), "")
        if ov_coach and (ov.get("forceCoach") or not rec.get("coach")):
            rec["coach"] = ov_coach
            rec["manager"] = ov_coach

        if ov_lgs_upper:
            cur = list(rec.get("leagues") or [])
            for lcs in ov_lgs_upper:
                if lcs not in cur:
                    cur.append(lcs)
            rec["leagues"] = cur
            if not rec.get("league") and cur:
                rec["league"] = cur[0]
    return rec'''

raw = replace_span(
    raw,
    "def _apply_club_override(rec):\n",
    "\n\ndef _extract_venue_info(obj):\n",
    new_apply_override,
    "_apply_club_override",
)

# 4. _drop_matching_override_seed & _register_team
new_register = r'''def _drop_matching_override_seed(real_rec, league_code):
    real_keys = {_norm_key(real_rec.get("name")), _norm_key(real_rec.get("shortName"))}
    real_keys = {k for k in real_keys if k}
    for k in list(real_keys):
        if k in CLUB_ALIAS_INDEX:
            real_keys.add(CLUB_ALIAS_INDEX[k])

    to_delete = []
    for tid, existing in STATE["teams"].items():
        if not existing.get("isOverrideSeed") and not str(tid).startswith("ov-"):
            continue
        ex_keys = {
            _norm_key(existing.get("name")),
            _norm_key(existing.get("shortName")),
            _norm_key(existing.get("ovKey")),
        }
        ex_keys = {k for k in ex_keys if k}
        for ek in list(ex_keys):
            if ek in CLUB_ALIAS_INDEX:
                ex_keys.add(CLUB_ALIAS_INDEX[ek])
        if not (real_keys & ex_keys):
            continue
        ex_leagues = existing.get("leagues") or []
        if league_code == "WCL" and "WCL" not in ex_leagues:
            continue
        if not ex_leagues or league_code in ex_leagues or existing.get("league") == league_code or league_code != "WCL":
            to_delete.append(tid)

    for tid in to_delete:
        old = STATE["teams"].pop(tid, None)
        if old:
            for field in ("president", "owner", "capacity", "founded", "nickname", "shirt_supplier", "sponsor"):
                if not real_rec.get(field) and old.get(field):
                    real_rec[field] = old[field]
            if not real_rec.get("coach") and old.get("coach"):
                real_rec["coach"] = old["coach"]
                real_rec["manager"] = old.get("manager") or old["coach"]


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
    v_name, v_city, v_country = _extract_venue_info(team_obj)
    leagues = list(existing.get("leagues") or [])
    if league_code and league_code in LEAGUE_MAP and league_code not in leagues:
        leagues.append(league_code)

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
        "capacity": existing.get("capacity") or "",
        "city": v_city or existing.get("city") or "",
        "country": v_country or existing.get("country") or "",
        "coach": existing.get("coach") or existing.get("manager") or "",
        "manager": existing.get("manager") or existing.get("coach") or "",
        "president": existing.get("president") or "",
        "owner": existing.get("owner") or "",
        "sponsor": existing.get("sponsor") or "",
        "shirt_supplier": existing.get("shirt_supplier") or "",
        "founded": existing.get("founded") or "",
        "nickname": existing.get("nickname") or "",
        "league": league_code or existing.get("league") or "",
        "leagues": leagues,
        "rosterLoaded": bool(existing.get("rosterLoaded") or (tid in STATE["rosters_by_team"])),
        "detailLoaded": bool(existing.get("detailLoaded")),
        "isOverrideSeed": False,
    }
    _apply_club_override(rec)
    if not tid.startswith("ov-"):
        _drop_matching_override_seed(rec, league_code or rec.get("league") or "")
    STATE["teams"][tid] = rec
    return rec'''

raw = replace_span(
    raw,
    "def _register_team(team_obj, league_code):\n",
    "\n\ndef _extract_nationality(ath):\n",
    new_register,
    "_register_team",
)

# 5. Perluas _extract_coach_name
new_coach = r'''def _extract_coach_name(data):
    if not isinstance(data, dict):
        return ""
    sources = [data, data.get("team") or {}]
    if isinstance(data.get("franchise"), dict):
        sources.append(data["franchise"])
    for src in sources:
        if not isinstance(src, dict):
            continue
        for key in ("coach", "coaches", "headCoach", "manager"):
            val = src.get(key)
            items = val if isinstance(val, list) else ([val] if isinstance(val, dict) else [])
            for c0 in items:
                if not isinstance(c0, dict):
                    continue
                full = str(
                    c0.get("displayName")
                    or c0.get("fullName")
                    or c0.get("name")
                    or f"{c0.get('firstName', '')} {c0.get('lastName', '')}"
                ).strip()
                if full:
                    return full
            if isinstance(val, str) and val.strip():
                return val.strip()
    return ""'''

raw = replace_span(
    raw,
    "def _extract_coach_name(data):\n",
    "\n\ndef _prob_from_score(score):\n",
    new_coach,
    "_extract_coach_name",
)

# 6. _seed_teams_from_overrides & py_ingest_overrides
new_ingest_ov = r'''def _seed_teams_from_overrides():
    # Buat entri cadangan ov-* agar filter liga tidak pernah kosong jika ESPN /teams gagal
    real_non_wcl = set()
    real_wcl = set()
    for t in STATE["teams"].values():
        if t.get("isOverrideSeed") or str(t.get("id") or "").startswith("ov-"):
            continue
        tlgs = set(t.get("leagues") or ([] if not t.get("league") else [t.get("league")]))
        for k in (_norm_key(t.get("name")), _norm_key(t.get("shortName"))):
            if not k:
                continue
            ck = CLUB_ALIAS_INDEX.get(k, k)
            if tlgs - {"WCL"}:
                real_non_wcl.add(ck)
            if "WCL" in tlgs:
                real_wcl.add(ck)

    for nk, ov in CLUB_OVERRIDES.items():
        if ":" in nk or not isinstance(ov, dict):
            continue
        raw_leagues = ov.get("leagues") or ([ov.get("league")] if ov.get("league") else [])
        leagues = [str(lc).strip().upper() for lc in raw_leagues if str(lc).strip().upper() in LEAGUE_MAP]
        if not leagues:
            continue
        display_name = str(ov.get("name") or nk.title()).strip()
        check_keys = {nk, _norm_key(display_name)}
        for al in (ov.get("aliases") or []):
            alk = _norm_key(al)
            if alk:
                check_keys.add(alk)
        canon_keys = {CLUB_ALIAS_INDEX.get(k, k) for k in check_keys if k}
        if (set(leagues) - {"WCL"}) and (canon_keys & real_non_wcl):
            continue
        if set(leagues) == {"WCL"} and (canon_keys & real_wcl):
            continue

        seed_id = "ov-" + re.sub(r"[^a-z0-9]+", "-", nk).strip("-")
        if seed_id in STATE["teams"]:
            _apply_club_override(STATE["teams"][seed_id])
            continue
        abbr_raw = str(ov.get("abbr") or "".join(w[0] for w in display_name.split()[:3]) or display_name[:3]).upper()[:4]
        rec = {
            "id": seed_id,
            "ovKey": nk,
            "name": display_name,
            "shortName": display_name,
            "abbr": abbr_raw,
            "color": "#dd0000",
            "altColor": "#1f2937",
            "logo": "",
            "venue": "",
            "stadium": "",
            "capacity": "",
            "city": "",
            "country": "",
            "coach": "",
            "manager": "",
            "president": "",
            "owner": "",
            "sponsor": "",
            "shirt_supplier": "",
            "founded": "",
            "nickname": "",
            "league": leagues[0],
            "leagues": leagues,
            "rosterLoaded": False,
            "detailLoaded": False,
            "isOverrideSeed": True,
        }
        _apply_club_override(rec)
        STATE["teams"][seed_id] = rec


def py_ingest_overrides(raw_json_str):
    data = _safe_load(raw_json_str)
    if not isinstance(data, dict):
        return json.dumps({"ok": False, "error": "Format overrides JSON tidak valid."})
    clubs = data.get("clubs") or {}
    players = data.get("players") or {}
    c_count = 0
    if isinstance(clubs, dict):
        for k, v in clubs.items():
            if isinstance(v, dict):
                nk = _norm_key(k) if ":" not in str(k) else str(k).strip().lower()
                CLUB_OVERRIDES[nk] = v
                if ":" not in nk:
                    CLUB_ALIAS_INDEX[nk] = nk
                    if v.get("name"):
                        CLUB_ALIAS_INDEX[_norm_key(v["name"])] = nk
                    for al in (v.get("aliases") or []):
                        alk = _norm_key(al)
                        if alk:
                            CLUB_ALIAS_INDEX[alk] = nk
                c_count += 1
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
    _seed_teams_from_overrides()
    _refresh_all_roster_positions()
    return json.dumps({"ok": True, "clubs": c_count, "players": p_count, "totalTeams": len(STATE["teams"])})'''

raw = replace_span(
    raw,
    "def py_ingest_overrides(raw_json_str):\n",
    "\n\ndef py_set_player_position(team_id, player_id, player_name, pos_code):\n",
    new_ingest_ov,
    "py_ingest_overrides",
)

# 7. Lengkapi slim_teams di py_get_snapshot
new_slim = r'''        slim_teams.append({
            "id": t["id"], "name": t["name"], "shortName": t["shortName"], "abbr": t["abbr"],
            "color": t["color"], "logo": t["logo"], "stadium": t.get("stadium", ""),
            "capacity": t.get("capacity", ""), "city": t.get("city", ""), "country": t.get("country", ""),
            "coach": t.get("coach", ""), "manager": t.get("manager", ""),
            "president": t.get("president", ""), "owner": t.get("owner", ""),
            "sponsor": t.get("sponsor", ""), "shirt_supplier": t.get("shirt_supplier", ""),
            "founded": t.get("founded", ""), "nickname": t.get("nickname", ""),
            "league": t.get("league", ""), "leagues": t.get("leagues", []),
            "isOverrideSeed": bool(t.get("isOverrideSeed")),
        })'''

raw = replace_span(
    raw,
    "        slim_teams.append({\n",
    "\n    return json.dumps({\n",
    new_slim,
    "py_get_snapshot slim_teams",
)

# 8. Perdalam parsing klasemen & dedup grup identik
new_standings = r'''def _collect_standing_groups(node, fallback_name, league_code, out, depth=0):
    if depth > 6 or not isinstance(node, dict):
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

    if isinstance(node.get("content"), dict):
        _collect_standing_groups(node["content"], name, league_code, out, depth + 1)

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

    # Dedup jika node induk dan anak mengembalikan daftar tim identik
    seen = set()
    uniq_groups = []
    for g in groups:
        sig = (len(g["rows"]), tuple(r["teamId"] for r in g["rows"]))
        if sig not in seen:
            seen.add(sig)
            uniq_groups.append(g)'''

raw = replace_span(
    raw,
    "def _collect_standing_groups(node, fallback_name, league_code, out, depth=0):\n",
    '\n\n    total_rows = sum(len(g["rows"]) for g in uniq_groups)\n',
    new_standings,
    "_collect_standing_groups & py_ingest_espn_standings",
)

# 9. Pin jadwal mendatang paling atas di py_get_filtered_matches
new_filtered_matches = r'''def _iso_sort_ts(iso_str):
    try:
        return datetime.fromisoformat(str(iso_str or "").replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0


def py_get_filtered_matches(league_code="ALL", status_filter="ALL", search_q=""):
    q = str(search_q or "").strip().lower()
    rows = []
    for m in STATE["matches"].values():
        if league_code and league_code != "ALL" and m["league"] != league_code:
            continue
        if status_filter and status_filter != "ALL" and m["state"] != status_filter:
            continue
        if q and q not in f"{m['league']} {m['leagueName']} {m['venue']} {m.get('city', '')} {m['home']['name']} {m['home']['fullName']} {m['away']['name']} {m['away']['fullName']}".lower():
            continue
        rows.append({
            **m,
            "pinned": m.get("state") == "pre",
            "leagueLogo": STATE["league_logos"].get(m["league"], m.get("leagueLogo", "")),
        })

    # Urutan: Jadwal Mendatang (pre) dipin paling atas -> Live (in) -> Selesai terbaru (post)
    order = {"pre": 0, "in": 1, "post": 2}
    rows.sort(key=lambda m: (
        order.get(m["state"], 9),
        -_iso_sort_ts(m.get("date")) if m["state"] == "post" else _iso_sort_ts(m.get("date")),
    ))
    pinned_upcoming = [m for m in rows if m["state"] == "pre"]
    return json.dumps({"matches": rows, "pinnedUpcoming": pinned_upcoming}, ensure_ascii=False)'''

raw = replace_span(
    raw,
    'def py_get_filtered_matches(league_code="ALL", status_filter="ALL", search_q=""):\n',
    "\n\ndef py_get_match_analysis(event_id):\n",
    new_filtered_matches,
    "py_get_filtered_matches",
)

# 10. Perbaiki dedup & pencarian presiden/owner di py_get_teams
new_get_teams = r'''def py_get_teams(league_code="ALL", search_q=""):
    q, lc = str(search_q or "").strip().lower(), str(league_code or "ALL")
    real_leagues_by_canon = {}
    for t in STATE["teams"].values():
        if t.get("isOverrideSeed") or str(t.get("id") or "").startswith("ov-"):
            continue
        t_lgs = set(t.get("leagues") or ([] if not t.get("league") else [t.get("league")]))
        for k in (_norm_key(t.get("name")), _norm_key(t.get("shortName"))):
            if k:
                ck = CLUB_ALIAS_INDEX.get(k, k)
                real_leagues_by_canon.setdefault(ck, set()).update(t_lgs)

    out = []
    for t in STATE["teams"].values():
        is_seed = bool(t.get("isOverrideSeed")) or str(t.get("id") or "").startswith("ov-")
        if is_seed:
            seed_keys = {_norm_key(t.get("ovKey")), _norm_key(t.get("name"))}
            seed_canon = {CLUB_ALIAS_INDEX.get(k, k) for k in seed_keys if k}
            covered = set()
            for ck in seed_canon:
                covered.update(real_leagues_by_canon.get(ck) or set())
            if lc == "WCL" and "WCL" in covered:
                continue
            if lc != "ALL" and lc != "WCL" and lc in covered:
                continue
            if lc == "ALL" and (covered - {"WCL"}):
                continue

        if lc != "ALL" and lc not in (t.get("leagues") or []) and t.get("league") != lc:
            continue
        haystack = " ".join([
            str(t.get("name") or ""),
            str(t.get("abbr") or ""),
            str(t.get("nickname") or ""),
            str(t.get("stadium") or ""),
            str(t.get("city") or ""),
            str(t.get("country") or ""),
            str(t.get("coach") or ""),
            str(t.get("president") or ""),
            str(t.get("owner") or ""),
            str(t.get("sponsor") or ""),
        ]).lower()
        if q and q not in haystack:
            continue
        out.append({
            **t,
            "squadSize": len(STATE["rosters_by_team"].get(t["id"]) or []),
            "rosterLoaded": t["id"] in STATE["rosters_by_team"],
        })
    out.sort(key=lambda t: (1 if t.get("isOverrideSeed") else 0, t["name"]))
    return json.dumps({"teams": out}, ensure_ascii=False)'''

raw = replace_span(
    raw,
    'def py_get_teams(league_code="ALL", search_q=""):\n',
    '\n\ndef py_get_team_profile(team_id, pos_filter="ALL"):\n',
    new_get_teams,
    "py_get_teams",
)

# Validasi sintaks Python sebelum menyimpan
compile(raw, "engine.py", "exec")

dst = ROOT / "engine.py"
if dst.exists() and SRC == dst:
    backup = ROOT / "engine.py.bak"
    backup.write_text(SRC.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"[INFO] Backup tersimpan ke {backup.name}")

dst.write_text(raw, encoding="utf-8")
print(f"[OK] engine.py v3.4.0-pyodide berhasil dibuat dari {SRC.name} ({len(raw)} karakter).")
