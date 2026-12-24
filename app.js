(() => {
  const ESPN_BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer";
  const ESPN_V2_BASE = "https://site.api.espn.com/apis/v2/sports/soccer";
  const PYODIDE_VERSION = "0.26.4";
  const PYODIDE_LOCAL_REL = "./pyodide/";
  const PYODIDE_CDN_SOURCES = [
    { indexURL: `https://cdn.jsdelivr.net/pyodide/v${PYODIDE_VERSION}/full/`, label: "CDN jsDelivr" },
    { indexURL: `https://fastly.jsdelivr.net/pyodide/v${PYODIDE_VERSION}/full/`, label: "CDN Fastly jsDelivr" },
    { indexURL: `https://gcore.jsdelivr.net/pyodide/v${PYODIDE_VERSION}/full/`, label: "CDN Gcore jsDelivr" },
  ];

  const REQUIRED_PY_FNS = [
    "py_ingest_overrides", "py_get_meta", "py_export_state",
    "py_ingest_espn_teams", "py_ingest_espn_team_detail", "py_ingest_espn_team_roster",
    "py_ingest_espn_scoreboard", "py_ingest_espn_standings", "py_ingest_espn_summary",
    "py_get_filtered_matches", "py_get_match_analysis", "py_get_tracking_frame",
    "py_get_standings", "py_get_teams", "py_get_team_profile",
    "py_predict_linear_regression", "py_run_svm_insight", "py_trim_historical_matches"
  ];

  const UI = {
    view: "matches",
    league: "ALL",
    status: "ALL",
    search: "",
    showAllPinned: false,
    standingsLeague: "EPL",
    clubsLeague: "ALL",
    selectedEventId: null,
    analysisSub: "tracking",
    trackMinute: 16,
    trackTeamFilter: "ALL",
    trackTimer: null,
    selectedPlayerId: null,
    lastFrame: null,
    activeClubId: null,
    activePosFilter: "ALL",
    leagues: [],
    leagueLogos: {},
  };

  let pyodide = null;
  let pyReady = false;
  let pyQueue = Promise.resolve();
  let syncing = false;
  let batchLoading = false;
  let trackBusy = false;
  let eventsBound = false;
  let standingsUpdatedAt = null;
  let standingsTimer = null;
  let liveSyncTimer = null;
  let scoreboardSyncTimer = null;
  let liveSyncBusy = false;
  let scoreboardSyncBusy = false;
  let matchClockTimer = null;
  let matchClockState = null;
  let lineupPredictionBusy = false;
  let historyLoading = false;
  let historyPersistTimer = null;
  let historyPersistBusy = false;
  let activeAnalysisSummary = null;
  let bootLogLines = [];
  let bootElapsedTimer = null;
  let bootAttemptId = 0;
  let loadedScriptIndex = null;
  let currentBootStep = "Memulai aplikasi";
  let bootStartedAt = 0;
  let viewRefreshTimer = null;
  const viewRenderCache = new Map();
  const VIEW_CACHE_TTL = 12000;
  let searchRenderTimer = null;
  const broadcastGuideCache = new Map();

  const $ = (id) => document.getElementById(id);

  // Jam di header dashboard memakai waktu perangkat dan berjalan independen
  // dari proses sinkronisasi ESPN maupun inisialisasi Pyodide.
  function updateDashboardClock() {
    const now = new Date();
    const clock = $("headerClock");
    const date = $("headerDate");
    if (clock) clock.textContent = now.toLocaleTimeString("id-ID", { hour12: false });
    if (date) date.textContent = now.toLocaleDateString("id-ID", {
      weekday: "short", day: "2-digit", month: "short", year: "numeric"
    });
  }
  updateDashboardClock();
  setInterval(updateDashboardClock, 1000);

  function esc(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function withTimeout(promise, ms, msg) {
    let timer;
    return Promise.race([
      promise,
      new Promise((_, reject) => {
        timer = setTimeout(() => reject(new Error(msg)), ms);
      }),
    ]).finally(() => clearTimeout(timer));
  }

  function toast(msg) {
    const c = $("toastContainer");
    if (!c) return;
    const el = document.createElement("div");
    el.className = "toast";
    el.textContent = msg;
    c.appendChild(el);
    setTimeout(() => el.remove(), 4200);
  }

  function setSyncState(mode, text) {
    if ($("syncDot")) $("syncDot").className = `sync-dot ${mode}`;
    // Jangan tampilkan jam/WIB pada pill sinkronisasi; cukup status singkat.
    const raw = String(text ?? "");
    const isClock = /\b\d{1,2}:\d{2}(?::\d{2})?\s*(?:WIB)?\b/i.test(raw);
    if ($("syncText")) $("syncText").textContent = isClock ? "Tersinkron" : raw;
  }

  function bootLog(msg) {
    const t = new Date().toLocaleTimeString("id-ID", { hour12: false });
    bootLogLines.push(`[${t}] ${msg}`);
    if (bootLogLines.length > 30) bootLogLines.shift();
    const el = $("bootLog");
    if (el) {
      el.textContent = bootLogLines.join("\n");
      el.scrollTop = el.scrollHeight;
    }
    console.info("[NEXSPORT]", msg);
  }

  function stopBootTimer() {
    if (bootElapsedTimer) {
      clearInterval(bootElapsedTimer);
      bootElapsedTimer = null;
    }
  }

  function startBootTimer() {
    stopBootTimer();
    bootStartedAt = Date.now();
    bootElapsedTimer = setInterval(() => {
      const sec = Math.floor((Date.now() - bootStartedAt) / 1000);
      if ($("bootSub")) {
        $("bootSub").textContent = `${currentBootStep} • ${sec} dtk`;
      }
    }, 400);
  }

  function setBootStep(text) {
    currentBootStep = text;
    if ($("bootText")) $("bootText").textContent = text;
    if ($("bootSub")) {
      const sec = bootStartedAt ? Math.floor((Date.now() - bootStartedAt) / 1000) : 0;
      $("bootSub").textContent = `${text} • ${sec} dtk`;
    }
  }

  function showBootError(msg) {
    stopBootTimer();
    bootLog(`ERROR: ${msg}`);
    setSyncState("err", "Perlu diperiksa");
    toast(`Inisialisasi belum berhasil: ${msg}`);
  }

  // Tidak menampilkan layar loading. Beranda tetap langsung terlihat saat engine
  // disiapkan di belakang layar.
  function resetBootUI(msg) {
    currentBootStep = msg || "Menyiapkan engine";
  }

  function leagueBadgeHtml(code, size = 18) {
    const lg = UI.leagues.find((x) => x.code === code) || { code, color: "#dd0000" };
    const logo = UI.leagueLogos[code] || lg.logo || "";
    if (logo) {
      return `<img class="lg-logo-sm" style="width:${size}px;height:${size}px" src="${esc(logo)}" alt="${esc(code)}" loading="lazy" onerror="this.style.display='none'" />`;
    }
    return `<span class="lg-dot" style="background:${esc(lg.color || "#dd0000")}"></span>`;
  }

  function clubLogoHtml(url, abbr, size = 24) {
    const safeAbbr = esc((abbr || "CLB").slice(0, 3));
    if (url) {
      return `<img src="${esc(url)}" alt="${safeAbbr}" style="width:${size}px;height:${size}px;object-fit:contain;flex-shrink:0" loading="lazy" onerror="this.outerHTML='<span class=\\'club-fallback\\' style=\\'width:${size}px;height:${size}px\\'>${safeAbbr}</span>'" />`;
    }
    return `<span class="club-fallback" style="width:${size}px;height:${size}px">${safeAbbr}</span>`;
  }

  function positionLabel(code) {
    const labels = {
      GK: "Goalkeeper", LB: "Left Back", RB: "Right Back", CB: "Centre Back",
      DMF: "Defensive Midfielder", LMF: "Left Midfielder", RMF: "Right Midfielder",
      CMF: "Central Midfielder", AMF: "Attacking Midfielder",
      LWF: "Left Winger", RWF: "Right Winger", CF: "Centre Forward",
      SS: "Second Striker", ST: "Striker", UNK: "Unknown / belum terverifikasi"
    };
    const key = String(code || "").toUpperCase();
    return labels[key] || "Unknown / belum terverifikasi";
  }

  function playerPositionText(player) {
    const code = String(player?.position || "").toUpperCase();
    if (code === "UNK") {
      const raw = String(player?.rawPosition || player?.rawAbbr || "").trim();
      if (raw && !["F", "M", "D", "G", "UNK"].includes(raw.toUpperCase())) return `${raw} (umum)`;
      return "Belum terpetakan";
    }
    return positionLabel(code);
  }

  function posBadgeClass(pos) {
    if (pos === "GK") return "pos-gk";
    if (["LB", "RB", "CB"].includes(pos)) return "pos-def";
    if (["DMF", "CMF", "LMF", "RMF", "AMF"].includes(pos)) return "pos-mid";
    if (pos === "UNK" || !pos) return "pos-unknown";
    return "pos-att";
  }

  function slugForLeague(code) {
    const found = UI.leagues.find((l) => l.code === code);
    return found ? found.slug : "eng.1";
  }

  // Serialized mutex call to Pyodide (aman dari kebocoran PyProxy)
  function callPy(fnName, ...args) {
    const run = async () => {
      if (!pyReady || !pyodide) throw new Error("Python engine belum siap.");
      const fn = pyodide.globals.get(fnName);
      if (!fn) throw new Error(`Fungsi Python tidak ditemukan: ${fnName}`);
      let raw;
      try {
        raw = fn(...args);
        if (typeof raw === "string") return JSON.parse(raw);
        if (raw && typeof raw.toJs === "function") return raw.toJs();
        return raw;
      } finally {
        if (raw && typeof raw.destroy === "function") raw.destroy();
        if (typeof fn.destroy === "function") fn.destroy();
      }
    };
    pyQueue = pyQueue.then(run, run);
    return pyQueue;
  }

  async function fetchText(url, timeoutMs = 12000) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      const res = await fetch(url, { cache: "no-store", signal: ctrl.signal });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return await res.text();
    } catch (err) {
      if (err.name === "AbortError") throw new Error("Timeout koneksi (server tidak merespons)");
      throw err;
    } finally {
      clearTimeout(timer);
    }
  }

  async function fetchTextRetry(url, timeoutMs = 15000, retries = 1) {
    let lastErr = null;
    for (let i = 0; i <= retries; i += 1) {
      try {
        return await fetchText(url, timeoutMs);
      } catch (err) {
        lastErr = err;
        if (i < retries) await new Promise((r) => setTimeout(r, 350));
      }
    }
    throw lastErr || new Error("Gagal mengambil data ESPN");
  }

  async function fetchStandingsPayload(slug) {
    const urls = [
      `${ESPN_V2_BASE}/${slug}/standings`,
      `${ESPN_BASE}/${slug}/standings`,
    ];
    let lastErr = null;
    for (const url of urls) {
      try {
        const txt = await fetchTextRetry(url, 8000, 0);
        if (txt && txt.includes('"entries"')) return txt;
        lastErr = new Error("Respons klasemen tidak memuat data entries");
      } catch (err) {
        lastErr = err;
      }
    }
    throw lastErr || new Error(`Klasemen ${slug} tidak tersedia`);
  }

  function formatEspnDate(d) {
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${y}${m}${day}`;
  }

  function getUpcomingDateRange(daysAhead = 10) {
    const start = new Date();
    const end = new Date(start.getTime() + daysAhead * 24 * 60 * 60 * 1000);
    return `${formatEspnDate(start)}-${formatEspnDate(end)}`;
  }

  function loadScriptWithTimeout(src, timeoutMs = 20000) {
    return new Promise((resolve, reject) => {
      const oldTags = document.querySelectorAll("script[data-pyodide-src]");
      oldTags.forEach((tag) => {
        if (tag.dataset.pyodideSrc === src) tag.remove();
      });

      const script = document.createElement("script");
      script.src = src;
      script.async = true;
      script.dataset.pyodideSrc = src;

      const timer = setTimeout(() => {
        script.remove();
        reject(new Error(`Timeout (${Math.round(timeoutMs / 1000)} dtk) memuat ${src}`));
      }, timeoutMs);

      script.onload = () => {
        clearTimeout(timer);
        resolve();
      };
      script.onerror = () => {
        clearTimeout(timer);
        script.remove();
        reject(new Error(`Gagal memuat script ${src}`));
      };
      document.head.appendChild(script);
    });
  }

  async function probeLocalFile(url, timeoutMs = 2500) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      const res = await fetch(url, { method: "HEAD", cache: "no-store", signal: ctrl.signal });
      if (!res.ok) return false;
      const ctype = (res.headers.get("content-type") || "").toLowerCase();
      if (ctype.includes("text/html")) return false;
      const clen = res.headers.get("content-length");
      if (clen === "0") return false;
      return true;
    } catch (_) {
      return false;
    } finally {
      clearTimeout(timer);
    }
  }

  async function hasLocalPyodide(localBase) {
    const [okJs, okLock] = await Promise.all([
      probeLocalFile(`${localBase}pyodide.js`),
      probeLocalFile(`${localBase}pyodide-lock.json`),
    ]);
    return okJs && okLock;
  }

  async function ensurePyodideInstance(attemptId) {
    if (pyodide) return pyodide;

    const localBase = new URL(PYODIDE_LOCAL_REL, location.href).href;
    const candidates = [];

    bootLog("Memeriksa folder lokal ./pyodide/ ...");
    if (await hasLocalPyodide(localBase)) {
      candidates.push({
        indexURL: localBase,
        label: "lokal (./pyodide/)",
        scriptTimeout: 10000,
        wasmTimeout: 35000,
      });
      bootLog("Pyodide lokal ditemukan! Akan diprioritaskan.");
    } else {
      bootLog("Pyodide lokal tidak ditemukan/belum lengkap, beralih ke CDN.");
    }

    PYODIDE_CDN_SOURCES.forEach((src) => {
      candidates.push({
        indexURL: src.indexURL,
        label: src.label,
        scriptTimeout: 20000,
        wasmTimeout: 45000,
      });
    });

    let lastErr = null;
    for (let i = 0; i < candidates.length; i += 1) {
      if (attemptId !== bootAttemptId) return null;
      const c = candidates[i];
      const tag = `${i + 1}/${candidates.length}`;

      try {
        setBootStep(`[1/5] Memuat pyodide.js dari ${c.label} (${tag})`);
        if (typeof window.loadPyodide !== "function" || loadedScriptIndex !== c.indexURL) {
          bootLog(`[1/5] Mengambil ${c.indexURL}pyodide.js ...`);
          try {
            await loadScriptWithTimeout(`${c.indexURL}pyodide.js`, c.scriptTimeout);
            loadedScriptIndex = c.indexURL;
          } catch (scriptErr) {
            if (typeof window.loadPyodide !== "function") {
              throw scriptErr;
            }
            bootLog(`[1/5] Memakai loadPyodide yang sudah ada, mencoba indexURL ${c.label}.`);
          }
        }
        if (typeof window.loadPyodide !== "function") {
          throw new Error("Fungsi global window.loadPyodide tidak tersedia setelah script dimuat.");
        }
        bootLog(`[1/5] pyodide.js siap (${c.label}).`);

        if (attemptId !== bootAttemptId) return null;
        setBootStep(`[2/5] Memuat WASM Pyodide dari ${c.label}`);
        bootLog(`[2/5] Menjalankan loadPyodide({ indexURL: "${c.indexURL}" }) ...`);

        const instance = await withTimeout(
          window.loadPyodide({ indexURL: c.indexURL }),
          c.wasmTimeout,
          `Timeout (${Math.round(c.wasmTimeout / 1000)} dtk) memuat WASM dari ${c.label}`
        );

        if (attemptId !== bootAttemptId) return null;
        pyodide = instance;
        bootLog(`[2/5] Runtime WASM Pyodide v${PYODIDE_VERSION} aktif (${c.label}).`);
        return pyodide;
      } catch (err) {
        lastErr = err;
        pyodide = null;
        bootLog(`GAGAL (${c.label}): ${err.message || err}`);
      }
    }

    throw new Error(
      `Semua sumber Pyodide gagal (${lastErr ? lastErr.message : "unknown"}). ` +
      "Jalankan python download_pyodide.py untuk mode offline lokal."
    );
  }

  async function initPyodideEngine(attemptId) {
    pyReady = false;
    bootLogLines = [];
    if ($("bootLog")) $("bootLog").textContent = "";
    resetBootUI("Memeriksa lingkungan browser...");
    startBootTimer();

    try {
      if (location.protocol === "file:") {
        throw new Error(
          "Dibuka langsung lewat file://. Jalankan JALANKAN_NEXSPORT.bat atau ketik: python server.py"
        );
      }
      bootLog(`URL aktif: ${location.href}`);

      const py = await ensurePyodideInstance(attemptId);
      if (!py || attemptId !== bootAttemptId) return false;

      setBootStep("[3/5] Mengambil engine.py");
      bootLog("[3/5] Fetch ./engine.py ...");
      const code = await fetchText("./engine.py", 15000);
      if (attemptId !== bootAttemptId) return false;
      bootLog(`[3/5] engine.py terbaca (${code.length} karakter).`);

      setBootStep("[4/5] Menjalankan engine.py di Pyodide");
      bootLog("[4/5] Menjalankan pyodide.runPython(code) ...");
      py.runPython(code);

      const missing = REQUIRED_PY_FNS.filter((name) => {
        const fn = py.globals.get(name);
        const ok = Boolean(fn);
        if (fn && typeof fn.destroy === "function") fn.destroy();
        return !ok;
      });
      if (missing.length) {
        throw new Error(`Fungsi engine.py belum lengkap: ${missing.join(", ")}`);
      }
      pyReady = true;
      bootLog(`[4/5] Semua ${REQUIRED_PY_FNS.length} fungsi Python terverifikasi.`);

      setBootStep("[5/5] Membaca overrides.json & metadata");
      await loadOptionalOverrides();
      if (attemptId !== bootAttemptId) return false;

      const meta = await callPy("py_get_meta");
      if (attemptId !== bootAttemptId) return false;

      UI.leagues = meta.leagues || [];
      populateLeagueSelectors();
      renderLeagueStrip();

      const elapsed = ((Date.now() - bootStartedAt) / 1000).toFixed(1);
      bootLog(`[5/5] Selesai dalam ${elapsed} dtk. Python Engine v${meta.engineVersion}.`);
      stopBootTimer();
      if ($("bootOverlay")) $("bootOverlay").classList.add("hidden");
      setSyncState("ok", "Siap");
      return true;
    } catch (err) {
      if (attemptId === bootAttemptId) stopBootTimer();
      throw err;
    }
  }

  async function loadOptionalOverrides() {
    try {
      const txt = await fetchText("./overrides.json", 8000);
      const out = await callPy("py_ingest_overrides", txt);
      if (out && out.ok) {
        bootLog(`[5/5] overrides.json dimuat: ${out.clubs} klub, ${out.players} pemain.`);
        if (out.clubs || out.players) {
          toast(`Overrides dimuat: ${out.clubs} klub, ${out.players} posisi pemain.`);
        }
      } else {
        bootLog(`[5/5] Peringatan overrides.json: ${(out && out.error) || "format tidak valid"}`);
      }
    } catch (err) {
      bootLog(`[5/5] overrides.json dilewati (${err.message || "tidak ditemukan"}).`);
    }
  }

  function populateLeagueSelectors() {
    const cf = $("clubsLeagueFilter");
    const pf = $("predLeague");
    const opts = ['<option value="ALL">Semua Liga</option>']
      .concat(UI.leagues.map((l) => `<option value="${esc(l.code)}">${esc(l.name)} (${esc(l.code)})</option>`))
      .join("");
    cf.innerHTML = opts;
    pf.innerHTML = opts;
    cf.value = UI.clubsLeague || "ALL";
  }

  // Central renderer: setiap navigasi harus memiliki handler yang nyata.
  async function refreshCurrentView() {
    if (!pyReady) return;
    const requestedView = UI.view;
    try {
      if (requestedView === "matches") await renderMatches();
      else if (requestedView === "standings") await renderStandings();
      else if (requestedView === "clubs") await renderClubs();
      else if (requestedView === "analysis") {
        if (activeAnalysisSummary) await renderAnalysisSub(activeAnalysisSummary);
      } else if (requestedView === "predict") await populatePredictTeams();
      // Jangan menandai halaman sebagai segar bila pengguna sudah pindah menu
      // ketika proses render asinkron masih berjalan.
      if (UI.view === requestedView) viewRenderCache.set(requestedView, Date.now());
    } catch (err) {
      console.error("Refresh tampilan:", err);
      const target = requestedView === "matches" ? $("matchesContainer")
        : requestedView === "standings" ? $("standingsContainer")
        : requestedView === "clubs" ? $("clubsGrid")
        : requestedView === "analysis" ? $("analysisBody") : $("predictResult");
      if (target) target.innerHTML = `<div class="empty-state">Gagal memperbarui tampilan: ${esc(err.message || String(err))}. Coba Sync kembali.</div>`;
    }
  }

  // Score ticker dibangun dari data pertandingan yang sudah masuk ke engine.
  async function renderTicker() {
    if (!pyReady || !$("scoreTicker")) return;
    const host = $("scoreTicker");
    try {
      const data = await callPy("py_get_filtered_matches", "ALL", "ALL", "");
      const matches = (data.matches || []).filter(m => m && m.home && m.away)
        .sort((a,b) => {
          const rank = x => x.state === "in" ? 0 : x.state === "pre" ? 1 : 2;
          return rank(a)-rank(b) || String(a.date || "").localeCompare(String(b.date || ""));
        }).slice(0, 30);
      if (!matches.length) {
        host.innerHTML = `<div class="ticker-empty">Belum ada pertandingan dari ESPN. Periksa koneksi lalu tekan Sync.</div>`;
        return;
      }
      host.innerHTML = matches.map(m => {
        const h = m.home || {}, a = m.away || {};
        const hs = h.score == null || h.score === "" ? "–" : esc(h.score);
        const as = a.score == null || a.score === "" ? "–" : esc(a.score);
        const status = m.state === "in" ? (m.clock ? `LIVE ${m.clock}` : "LIVE") : (m.state === "post" ? "FT" : (m.dateWib || m.statusText || "JADWAL"));
        return `<button class="ticker-match" type="button" data-eid="${esc(m.id)}" data-lg="${esc(m.league)}">
          <small class="ticker-match-meta">${esc(m.leagueName || m.league || "LIGA")} · ${esc(status)}</small>
          <span class="ticker-match-row"><span class="ticker-team">${clubLogoHtml(h.logo, h.abbr, 16)} ${esc(h.abbr || h.name || "Home")}</span><strong class="ticker-score">${hs} : ${as}</strong><span class="ticker-team">${clubLogoHtml(a.logo, a.abbr, 16)} ${esc(a.abbr || a.name || "Away")}</span></span>
        </button>`;
      }).join("");
      host.querySelectorAll(".ticker-match").forEach(el => el.addEventListener("click", () => openMatchAnalysis(el.dataset.eid, el.dataset.lg)));
    } catch (err) {
      console.warn("Ticker ESPN:", err);
      host.innerHTML = `<div class="ticker-empty">Ticker gagal dimuat: ${esc(err.message || String(err))}. Tekan Sync untuk mencoba lagi.</div>`;
    }
  }

  function renderLeagueStrip() {
    const html = [
      `<button class="league-pill ${UI.league === "ALL" ? "active" : ""}" data-lg="ALL">Semua Liga</button>`,
      ...UI.leagues.map((l) => `
        <button class="league-pill ${UI.league === l.code ? "active" : ""}" data-lg="${esc(l.code)}">
          ${leagueBadgeHtml(l.code, 18)}
          <span>${esc(l.code)}</span>
        </button>
      `),
    ].join("");
    $("leagueStrip").innerHTML = html;
    $("leagueStrip").querySelectorAll(".league-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        UI.league = btn.dataset.lg;
        UI.clubsLeague = UI.league;
        if ($("clubsLeagueFilter")) $("clubsLeagueFilter").value = UI.league;
        if (UI.league !== "ALL") UI.standingsLeague = UI.league;
        renderLeagueStrip();
        refreshCurrentView();
      });
    });
  }


  function setStandingsUpdated() {
    standingsUpdatedAt = new Date();
    const el = $("standingsUpdated");
    if (el) el.textContent = `Update: ${standingsUpdatedAt.toLocaleTimeString("id-ID", { hour: "2-digit", minute: "2-digit" })}`;
  }

  async function refreshStandingsOnly() {
    if (!pyReady || syncing) return;
    const btn = $("btnRefreshStandings");
    if (btn) { btn.disabled = true; btn.textContent = "Memuat..."; }
    try {
      let success = 0;
      const failed = [];
      for (const lg of UI.leagues) {
        try {
          const payload = await fetchStandingsPayload(lg.slug);
          const out = await callPy("py_ingest_espn_standings", payload, lg.code);
          if (out && out.ok && out.rows > 0) {
            success += 1;
          } else {
            failed.push(lg.code);
            console.warn("Standings 0 baris:", lg.code, out);
          }
        } catch (err) {
          failed.push(lg.code);
          console.warn("Standings gagal:", lg.code, err);
        }
      }
      if (success > 0) {
        setStandingsUpdated();
        await renderStandings();
        const extra = failed.length ? ` (kosong/gagal: ${failed.join(", ")})` : "";
        toast(`Klasemen ESPN diperbarui: ${success}/${UI.leagues.length} kompetisi${extra}.`);
      } else {
        toast("Belum ada data klasemen masuk dari ESPN. Periksa koneksi lalu coba lagi.");
      }
    } catch (err) {
      toast(`Gagal memperbarui klasemen: ${err.message}`);
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = "↻ Perbarui Klasemen"; }
    }
  }

  async function syncAll() {
    if (!pyReady || syncing) return;
    syncing = true;
    setSyncState("busy", "Menghubungkan ESPN...");
    let sbOk = 0, stOk = 0, tmOk = 0;
    const failed = [];
    const upcomingRange = getUpcomingDateRange(10);
    const leagues = [...UI.leagues];
    let cursor = 0;
    let stopSyncWorkers = false;

    async function syncLeague(lg) {
      setSyncState("busy", `Sync ${lg.code}...`);
      const jobs = await Promise.allSettled([
        fetchTextRetry(`${ESPN_BASE}/${lg.slug}/scoreboard?limit=100`, 9000, 0),
        fetchText(`${ESPN_BASE}/${lg.slug}/scoreboard?dates=${upcomingRange}&limit=100`, 8000),
        fetchStandingsPayload(lg.slug),
        fetchTextRetry(`${ESPN_BASE}/${lg.slug}/teams?limit=200`, 9000, 0),
      ]);
      if (jobs[0].status === "fulfilled") {
        try {
          const out = await callPy("py_ingest_espn_scoreboard", jobs[0].value, lg.code);
          if (out && out.leagueLogo) UI.leagueLogos[lg.code] = out.leagueLogo;
          sbOk++;
        } catch (e) { failed.push(`${lg.code}: scoreboard parse`); console.warn(e); }
      } else { failed.push(`${lg.code}: scoreboard`); }
      if (jobs[1].status === "fulfilled") {
        try { await callPy("py_ingest_espn_scoreboard", jobs[1].value, lg.code); }
        catch (e) { console.warn("Upcoming ingest", lg.code, e); }
      }
      if (jobs[2].status === "fulfilled") {
        try {
          const out = await callPy("py_ingest_espn_standings", jobs[2].value, lg.code);
          if (out && out.ok && out.rows > 0) stOk++; else failed.push(`${lg.code}: standings kosong`);
        } catch (e) { failed.push(`${lg.code}: standings parse`); console.warn(e); }
      } else { failed.push(`${lg.code}: standings`); }
      if (jobs[3].status === "fulfilled") {
        try { await callPy("py_ingest_espn_teams", jobs[3].value, lg.code); tmOk++; }
        catch (e) { failed.push(`${lg.code}: teams parse`); console.warn(e); }
      } else { failed.push(`${lg.code}: teams`); }
    }

    try {
      // Maksimal dua liga sekaligus agar tidak membanjiri endpoint ESPN.
      const workers = Array.from({length: Math.min(2, leagues.length)}, async () => {
        while (!stopSyncWorkers && cursor < leagues.length) {
          const lg = leagues[cursor++];
          await syncLeague(lg);
        }
      });
      try {
        await withTimeout(Promise.all(workers), 90000, "Sinkronisasi ESPN melewati batas 90 detik");
      } catch (timeoutError) {
        stopSyncWorkers = true;
        await Promise.allSettled(workers);
        failed.push(timeoutError.message);
      }
    } catch (e) {
      console.warn("Sinkronisasi utama:", e);
      failed.push(e.message || "sinkronisasi terhenti");
    } finally {
      try {
        const meta = await callPy("py_get_meta");
        UI.leagues = meta.leagues || UI.leagues;
        (UI.leagues || []).forEach((l) => { if (l.logo) UI.leagueLogos[l.code] = l.logo; });
        renderLeagueStrip();
        await renderTicker();
        await populatePredictTeams();
        await refreshCurrentView();
        if (stOk > 0) setStandingsUpdated();
        if (sbOk || stOk || tmOk) {
          setSyncState("ok", `${sbOk}/${leagues.length} liga`);
          toast(`Sinkronisasi selesai: ${meta.matchCount || 0} laga, ${meta.clubCount || 0} klub. ESPN ${sbOk}/${leagues.length} liga.`);
        } else {
          setSyncState("err", "Data ESPN gagal");
          toast("ESPN belum mengirim data. Beranda tetap aktif; periksa koneksi lalu coba Sync lagi.");
        }
      } catch (e) {
        console.error("Render setelah sync:", e);
        setSyncState("err", "Render gagal");
        toast(`Data diterima sebagian, tetapi tampilan gagal diperbarui: ${e.message}`);
      }
      syncing = false;
      startLiveSync();
      setTimeout(() => { refreshScoreboardsLive(); refreshSelectedLiveSummary(); }, 250);
    }
  }

  function matchCardHtml(m, isPinned = false) {
    return `
      <button class="match-card" data-eid="${esc(m.id)}" data-lg="${esc(m.league)}">
        <div class="mc-top">
          <span class="mc-status ${m.state === "in" ? "live" : (m.state === "post" ? "post" : "pre")}">${isPinned ? `PIN • ${esc(m.statusText)}` : esc(m.statusText)}</span>
          <span>${esc(m.dateWib)}</span>
        </div>
        <div class="mc-teams">
          <div class="mc-row">
            <div class="mc-team">${clubLogoHtml(m.home.logo, m.home.abbr, 24)} <span>${esc(m.home.name)}</span></div>
            <div class="mc-score">${esc(m.home.score)}</div>
          </div>
          <div class="mc-row">
            <div class="mc-team">${clubLogoHtml(m.away.logo, m.away.abbr, 24)} <span>${esc(m.away.name)}</span></div>
            <div class="mc-score">${esc(m.away.score)}</div>
          </div>
        </div>
        <div class="mc-foot">
          <span>${leagueBadgeHtml(m.league, 14)} ${esc(m.venue)}</span>
          <span>Analisis &rarr;</span>
        </div>
      </button>
    `;
  }

  async function renderMatches() {
    if (!pyReady) return;
    const data = await callPy("py_get_filtered_matches", UI.league, UI.status, UI.search);
    const list = data.matches || [];
    const pinnedUpcoming = data.pinnedUpcoming || list.filter((m) => m.state === "pre");
    $("matchCountBadge").textContent = `${list.length} laga`;
    if (!list.length) {
      $("matchesContainer").innerHTML = `<div class="empty-state">Tidak ada pertandingan sesuai filter.</div>`;
      return;
    }

    const parts = [];

    // Bagan jadwal mendatang selalu dipin paling atas
    if ((UI.status === "ALL" || UI.status === "pre") && pinnedUpcoming.length) {
      const cap = 12;
      const collapsed = UI.status === "ALL" && !UI.showAllPinned && pinnedUpcoming.length > cap;
      const visiblePinned = collapsed ? pinnedUpcoming.slice(0, cap) : pinnedUpcoming;
      const toggleBtn = (UI.status === "ALL" && pinnedUpcoming.length > cap)
        ? `<button id="btnTogglePinned" class="btn btn-ghost" type="button" style="padding:4px 10px;font-size:12px">${UI.showAllPinned ? "Ringkas" : `Lihat semua (${pinnedUpcoming.length})`}</button>`
        : "";
      parts.push(`
        <div class="league-group" style="border:1.5px solid rgba(250,204,21,0.55);border-radius:12px;padding:12px;background:rgba(250,204,21,0.08);margin-bottom:18px">
          <div class="league-group-head" style="flex-wrap:wrap;gap:8px">
            <div class="league-group-title">
              <span>Jadwal Mendatang (Disematkan)</span>
            </div>
            <div style="display:flex;align-items:center;gap:8px">
              <span class="count-badge">${pinnedUpcoming.length} jadwal</span>
              ${toggleBtn}
            </div>
          </div>
          <div class="matches-grid">
            ${visiblePinned.map((m) => matchCardHtml(m, true)).join("")}
          </div>
        </div>
      `);
    }

    // Laga Live & Selesai tetap ditampilkan di bawah per liga
    const rest = UI.status === "ALL"
      ? list.filter((m) => m.state !== "pre")
      : (UI.status === "pre" ? [] : list);
    const groups = new Map();
    for (const m of rest) {
      if (!groups.has(m.league)) groups.set(m.league, { name: m.leagueName, logo: m.leagueLogo, items: [] });
      groups.get(m.league).items.push(m);
    }
    for (const [code, g] of groups.entries()) {
      parts.push(`
        <div class="league-group">
          <div class="league-group-head">
            <div class="league-group-title">
              ${leagueBadgeHtml(code, 20)}
              <span>${esc(g.name)}</span>
            </div>
            <span class="muted">${g.items.length} laga</span>
          </div>
          <div class="matches-grid">
            ${g.items.map((m) => matchCardHtml(m, false)).join("")}
          </div>
        </div>
      `);
    }

    $("matchesContainer").innerHTML = parts.join("");
    renderCommunityPanel("liveCommunity", "live-general", "Diskusi Live Umum");

  }

  let communityPollTimer = null;
  const communityState = { live: { room: "live-general", type: "chat" }, analysis: { room: "", type: "chat" } };
  function renderCommunityPanel(containerId, room, title) {
    const host = $(containerId); if (!host) return;
    const mode = containerId === "liveCommunity" ? "live" : "analysis";
    if (host.dataset.room === room && host.dataset.initialized === "1") return;
    host.dataset.room = room; host.dataset.initialized = "1";
    communityState[mode] = { room, type: communityState[mode]?.type || "chat" };
    host.innerHTML = `<div class="community-head"><div><h3>${esc(title)}</h3><p class="muted">Berbagi komentar dan diskusi bersama pengguna lain.</p></div><div class="community-tabs"><button type="button" class="community-tab active" data-community-type="chat">Live Chat</button><button type="button" class="community-tab" data-community-type="comment">Komentar</button></div></div><div class="community-messages" id="${containerId}Messages" aria-live="polite"><div class="muted">Memuat diskusi...</div></div><form class="community-form" id="${containerId}Form"><input name="author" maxlength="28" placeholder="Nama pengguna" aria-label="Nama pengguna" required /><textarea name="message" maxlength="600" rows="2" placeholder="Tulis pesan atau komentar..." aria-label="Pesan" required></textarea><button class="btn btn-red" type="submit">Kirim</button></form><div class="community-foot muted">Pesan dibagikan melalui server NEXSPORT. Hindari membagikan data pribadi.</div>`;
    host.querySelectorAll("[data-community-type]").forEach(btn => btn.addEventListener("click", () => { communityState[mode].type = btn.dataset.communityType; host.querySelectorAll("[data-community-type]").forEach(x => x.classList.toggle("active", x === btn)); loadCommunityMessages(containerId, room); }));
    $(containerId + "Form").addEventListener("submit", async e => { e.preventDefault(); const form=e.currentTarget, data=new FormData(form); const author=String(data.get("author")||"").trim().slice(0,28), message=String(data.get("message")||"").trim().slice(0,600); if(!author||!message)return; const button=form.querySelector("button"); button.disabled=true; try { const res=await fetch("./api/chat",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({room,type:communityState[mode].type,author,message})}); const result=await res.json(); if(!res.ok||!result.ok)throw new Error(result.error||"Gagal mengirim pesan"); form.elements.message.value=""; await loadCommunityMessages(containerId,room); } catch(err){alert("Pesan belum terkirim: "+err.message);} finally{button.disabled=false;} });
    loadCommunityMessages(containerId, room);
    if (!communityPollTimer) communityPollTimer=setInterval(()=>{if(!document.hidden){if($("liveCommunity"))loadCommunityMessages("liveCommunity",communityState.live.room);if($("analysisCommunity")&&communityState.analysis.room)loadCommunityMessages("analysisCommunity",communityState.analysis.room);}},5000);
  }
  async function loadCommunityMessages(containerId, room) {
    const box=$(containerId+"Messages"); if(!box)return; try { const mode=containerId==="liveCommunity"?"live":"analysis", type=communityState[mode].type; const res=await fetch(`./api/chat?room=${encodeURIComponent(room)}&type=${encodeURIComponent(type)}`,{cache:"no-store"}); const data=await res.json(); if(!data.ok)throw new Error(data.error||"API diskusi tidak tersedia"); box.innerHTML=data.messages.length?data.messages.map(m=>`<article class="community-message"><div><strong>${esc(m.author)}</strong><time>${esc(new Date(m.createdAt).toLocaleString("id-ID",{hour:"2-digit",minute:"2-digit",day:"2-digit",month:"short"}))}</time></div><p>${esc(m.message)}</p></article>`).join(""):`<div class="empty-state">Belum ada ${type==="chat"?"percakapan":"komentar"}. Jadilah yang pertama berbagi.</div>`; box.scrollTop=box.scrollHeight; } catch(_){box.innerHTML=`<div class="muted">Layanan diskusi tidak tersedia. Jalankan melalui server.py, bukan membuka HTML langsung.</div>`;}
  }

  function switchView(name) {
    if (!name || UI.view === name) {
      closeMobileDashboardMenu();
      return;
    }
    UI.view = name;
    document.querySelectorAll(".nav-btn").forEach((b) => b.classList.toggle("active", b.dataset.view === name));
    document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${name}`));
    if (name !== "analysis") stopTrackTimer();
    closeMobileDashboardMenu();
    // Tampilkan halaman lebih dulu; hanya render menu terakhir bila pengguna
    // mengklik beberapa menu dengan cepat. Tidak ada jeda throttle saat kembali.
    if (viewRefreshTimer) cancelAnimationFrame(viewRefreshTimer);
    viewRefreshTimer = requestAnimationFrame(() => {
      if (UI.view !== name) return;
      const lastRendered = viewRenderCache.get(name) || 0;
      // Gunakan DOM yang sudah ada saat pengguna berpindah cepat antar-menu.
      // Sinkronisasi berkala tetap memperbarui data di latar sesuai intervalnya.
      if (Date.now() - lastRendered < VIEW_CACHE_TTL) return;
      refreshCurrentView();
    });
  }

  function closeMobileDashboardMenu() {
    const nav = $("mainDashboardNav");
    const btn = $("btnMobileMenu");
    if (nav) nav.classList.remove("mobile-open");
    if (btn) {
      btn.classList.remove("is-open");
      btn.setAttribute("aria-expanded", "false");
      btn.setAttribute("aria-label", "Buka menu dashboard");
    }
  }

  async function openMatchAnalysis(eventId, leagueCode) {
    if (!pyReady) {
      toast("Python engine belum siap.");
      return;
    }
    UI.selectedEventId = eventId;
    switchView("analysis");
    $("analysisHeader").innerHTML = `<div class="empty-state">Memuat detail &amp; statistik laga dari ESPN...</div>`;
    $("analysisSubTabs").classList.add("hidden");
    $("analysisBody").innerHTML = "";
    try {
      const slug = slugForLeague(leagueCode);
      const raw = await fetchTextRetry(`${ESPN_BASE}/${slug}/summary?event=${encodeURIComponent(eventId)}`, 15000, 1);
      const data = await callPy("py_ingest_espn_summary", raw, eventId, leagueCode);
      const clockMeta = extractClockMeta(raw);
      if (clockMeta) data.clockMeta = clockMeta;
      if (!data.ok) throw new Error(data.error || "Gagal membaca summary.");
      activeAnalysisSummary = data;
      renderAnalysisHeader(data);
      $("analysisSubTabs").classList.remove("hidden");
      UI.trackMinute = Math.min(data.maxMinute || 90, 16);
      await renderAnalysisSub(data);
      renderCommunityPanel("analysisCommunity", `match-${String(eventId)}`, `${data.home?.name || "Home"} vs ${data.away?.name || "Away"}`);
    } catch (e) {
      $("analysisHeader").innerHTML = `<div class="empty-state">Gagal mengambil summary ESPN: ${esc(e.message)}</div>`;
    }
  }

  function parseClockSeconds(value) {
    if (value === null || value === undefined || value === "") return null;
    if (typeof value === "number" && Number.isFinite(value)) {
      // ESPN soccer clock values are seconds elapsed within the current period.
      return Math.max(0, Math.floor(value));
    }
    const text = String(value).trim();
    let m = text.match(/(?:^|\s)(\d{1,3}):(\d{2})(?:\.\d+)?(?:\s|$)/);
    if (m) return Number(m[1]) * 60 + Number(m[2]);
    m = text.match(/^(\d{1,3})(?:\+(\d{1,2}))?\s*['′]?$/);
    if (m) return Number(m[1]) * 60 + Number(m[2] || 0);
    if (/^\d+(?:\.\d+)?$/.test(text)) return Math.floor(Number(text));
    return null;
  }

  function extractClockMeta(raw) {
    try {
      const payload = typeof raw === "string" ? JSON.parse(raw) : raw;
      if (!payload || typeof payload !== "object") return null;
      const nodes = [], queue = [payload], seen = new Set();
      while (queue.length && nodes.length < 4000) {
        const node = queue.shift();
        if (!node || typeof node !== "object" || seen.has(node)) continue;
        seen.add(node); nodes.push(node);
        for (const value of (Array.isArray(node) ? node : Object.values(node)))
          if (value && typeof value === "object") queue.push(value);
      }
      const header = payload.header || {};
      const competition = (header.competitions || payload.competitions || [])[0] || {};
      const event = payload.event || {};
      const statuses = [competition.status, event.status, payload.status,
        ...nodes.filter(n => n && typeof n === "object" && (n.type || n.displayClock !== undefined || n.clockDisplay !== undefined))]
        .filter(n => n && typeof n === "object");
      const status = statuses.find(n => n.displayClock !== undefined || n.clockDisplay !== undefined) ||
        statuses.find(n => n.type && typeof n.type === "object") || {};
      const type = status.type && typeof status.type === "object" ? status.type : {};
      const stateNode = statuses.find(n => n.type && typeof n.type === "object" && n.type.state) || status;
      const stateRaw = String(stateNode.type?.state || stateNode.state || type.state || status.state ||
        competition.status?.type?.state || event.status?.type?.state || payload.status?.type?.state || "").toLowerCase();
      const details = statuses.flatMap(n => {
        const t = n.type && typeof n.type === "object" ? n.type : {};
        return [t.name, t.detail, t.shortDetail, t.description, n.detail, n.shortDetail, n.description];
      }).filter(v => typeof v === "string" && v.trim());
      const statusText = details.join(" ").toLowerCase();
      const completed = statuses.some(n => n.completed === true || n.type?.completed === true) || stateRaw === "post" ||
        /full.?time|\bfinal\b|ended|complete/.test(statusText);
      const paused = /half.?time|halftime|half time|break|suspend|postponed|delayed|interrupted/.test(statusText);
      const liveText = /live|in progress|1st half|2nd half|first half|second half|extra time|penalt(y|ies)/.test(statusText);
      const stateLooksLive = stateRaw === "in" || liveText;
      // Cari displayClock di seluruh payload, bukan pada node pertama yang kebetulan punya `period`.
      const clockNodes = statuses.filter(n => n.displayClock !== undefined || n.clockDisplay !== undefined);
      const clockCandidates = [
        ...clockNodes.flatMap(n => [n.displayClock, n.clockDisplay, n.type?.displayClock]),
        ...statuses.map(n => n.clock), competition.displayClock, event.displayClock, payload.displayClock
      ];
      let clockSeconds = null;
      for (const candidate of clockCandidates) {
        const parsed = parseClockSeconds(candidate);
        if (parsed !== null && parsed <= 150 * 60) { clockSeconds = parsed; break; }
      }
      const period = Number(status.period || competition.status?.period || event.status?.period || competition.period || 0);
      if (clockSeconds === null && !stateRaw && !statusText) return null;
      return {
        clock: clockCandidates.find(x => typeof x === "string" && x.trim()) ||
          (clockSeconds !== null ? formatMatchClock(clockSeconds) : (details[0] || "")),
        clockSeconds,
        clockRunning: stateLooksLive && !paused && !completed && clockSeconds !== null,
        period, periodLabel: details[0] || "", state: stateRaw || (completed ? "post" : (paused ? "break" : (stateLooksLive ? "in" : ""))),
        clockUpdatedAt: Date.now()
      };
    } catch (_) { return null; }
  }

  function stopMatchClock() {
    if (matchClockTimer) clearInterval(matchClockTimer);
    matchClockTimer = null;
  }

  function formatMatchClock(seconds) {
    const safe = Math.max(0, Math.floor(seconds || 0));
    return `${Math.floor(safe / 60)}:${String(safe % 60).padStart(2, "0")}`;
  }

  function renderMatchClock() {
    const el = $("ahLiveClock");
    if (!matchClockState) return;
    if (!el) return;
    if (matchClockState.clockSeconds == null) {
      el.textContent = "";
      el.classList.remove("clock-running");
      return;
    }
    // Hitung dari timestamp sumber, bukan jumlah tick interval. Ini tetap akurat
    // setelah browser Android men-throttle timer di latar belakang.
    const elapsed = matchClockState.clockRunning
      ? Math.max(0, Math.floor((Date.now() - matchClockState.clockUpdatedAt) / 1000)) : 0;
    el.textContent = formatMatchClock(matchClockState.clockSeconds + elapsed);
    el.classList.toggle("clock-running", !!matchClockState.clockRunning);
    el.dataset.period = String(matchClockState.period || "");
  }

  function startMatchClock(meta) {
    if (meta) matchClockState = { ...meta };
    if (!matchClockState) return;
    renderMatchClock();
    // Satu timer permanen menggerakkan tampilan; sinkronisasi sumber dilakukan terpisah.
    if (!matchClockTimer) matchClockTimer = setInterval(renderMatchClock, 1000);
  }

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) {
      renderMatchClock();
      // Browser mobile often throttles background requests; catch up immediately.
      refreshScoreboardsLive();
      refreshSelectedLiveSummary();
    }
  });

  function renderAnalysisHeader(d) {
    activeAnalysisSummary = d;
    $("analysisHeader").innerHTML = `
      <div class="ah-meta">
        ${leagueBadgeHtml(d.league, 18)}
        <span>${esc(d.league)}</span> •
        <span>${esc(d.venue)}${d.city ? `, ${esc(d.city)}` : ""}</span> •
        <span>Wasit: ${esc(d.referee)}</span>
        ${d.attendance ? `• <span>Penonton: ${Number(d.attendance).toLocaleString("id-ID")}</span>` : ""}
      </div>
      <div class="ah-scoreboard">
        <div class="ah-team">
          ${clubLogoHtml(d.home.logo, d.home.abbr, 50)}
          <strong>${esc(d.home.name)}</strong>
          <span class="mini-tag">${esc(d.home.formation)}</span>
        </div>
        <div>
          <div class="ah-score"><span>${d.home.score}</span><span class="muted">-</span><span>${d.away.score}</span></div>
          <div class="ah-status">${esc(d.statusText)} <strong id="ahLiveClock" class="ah-live-clock" aria-live="off"></strong></div>
        </div>
        <div class="ah-team">
          ${clubLogoHtml(d.away.logo, d.away.abbr, 50)}
          <strong>${esc(d.away.name)}</strong>
          <span class="mini-tag">${esc(d.away.formation)}</span>
        </div>
      </div>
      <section id="broadcastGuide" class="broadcast-guide" aria-label="Panduan siaran resmi"><div class="broadcast-loading">Memeriksa penyedia siaran resmi...</div></section>
    `;
    loadBroadcastGuide(d).catch((err) => { const box = $("broadcastGuide"); if (box) box.innerHTML = `<div class="broadcast-empty">Panduan siaran belum tersedia: ${esc(err.message)}</div>`; });
    if (d.clockMeta && d.clockMeta.clockSeconds !== null && d.clockMeta.clockSeconds !== undefined) {
      startMatchClock(d.clockMeta);
    } else if (matchClockState) {
      // Keep the last trusted clock running through partial ESPN responses.
      renderMatchClock();
    } else {
      stopMatchClock();
    }
    renderUpcomingLineupPrediction(d).catch((err) => console.warn("Prediksi lineup:", err));
  }

  async function loadBroadcastGuide(match) {
    const box = $("broadcastGuide");
    if (!box || !match) return;
    const params = new URLSearchParams({
      league: String(match.league || ""), country: "ID", event: String(UI.selectedEventId || ""),
      home: String(match.home?.name || ""), away: String(match.away?.name || ""),
      kickoff: String(match.date || "")
    });
    const cacheKey = params.toString();
    const cached = broadcastGuideCache.get(cacheKey);
    let data;
    if (cached && Date.now() - cached.savedAt < 10 * 60 * 1000) {
      data = cached.data;
    } else {
      const response = await fetch(`./api/broadcast?${cacheKey}`, { cache: "no-store" });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      data = await response.json();
      if (!data.ok) throw new Error(data.error || "API broadcast gagal");
      broadcastGuideCache.set(cacheKey, { data, savedAt: Date.now() });
      // Batasi ukuran cache agar tidak terus tumbuh selama sesi panjang.
      if (broadcastGuideCache.size > 32) broadcastGuideCache.delete(broadcastGuideCache.keys().next().value);
    }
    if (String(UI.selectedEventId || "") !== String(data.eventId || "")) return;
    const providers = Array.isArray(data.providers) ? data.providers : [];
    const statusLabel = (p) => ({
      "platform-rights": "Platform pemegang hak",
      "selected-matches": "Pertandingan pilihan",
      "check-schedule": "Periksa jadwal resmi"
    }[p.availability] || "Cek ketersediaan");
    const detection = data.detection || { label: providers.length ? "Jadwal siaran belum ditemukan" : "Belum terverifikasi", detail: data.message || "Status siaran belum dapat diverifikasi." };
    const detectionClass = detection.status === "unverified" ? "is-unverified" : "is-pending";
    box.innerHTML = `<div class="broadcast-head"><div><strong><span class="broadcast-icon">▶</span> Tonton Pertandingan</strong><small>${esc(data.competition || match.league || "Kompetisi")} · ${esc(data.season || "Musim berjalan")} · Indonesia</small></div><span class="broadcast-live-tag">AUTO DETECT</span></div><div class="broadcast-detection ${detectionClass}"><span class="broadcast-detection-pulse"></span><div><strong>${esc(detection.label || "Belum terverifikasi")}</strong><small>${esc(detection.detail || data.message || "Menunggu verifikasi jadwal resmi.")}</small></div></div>${providers.length ? `<div class="broadcast-providers">${providers.map(p => `<a class="broadcast-provider" href="${esc(p.url)}" target="_blank" rel="noopener noreferrer"><span class="broadcast-provider-main"><strong>${esc(p.name)}</strong><small>${esc(statusLabel(p))}</small></span><span class="broadcast-open">Buka ↗</span><span class="broadcast-note">${esc(p.note || "Cek jadwal penyedia.")}</span></a>`).join("")}</div>` : `<div class="broadcast-empty">${esc(data.message || "Belum ada penyedia siaran yang terverifikasi untuk kompetisi ini di Indonesia.")}</div>`}<p class="broadcast-disclaimer">${esc(data.message || "Ketersediaan siaran pertandingan dapat berubah sesuai wilayah dan jadwal pemegang hak siar.")} Tautan mengarah ke layanan resmi; NEXSPORT tidak meng-host atau membuka stream berbayar.</p>`;
  }

  async function getSelectedMatchRecord() {
    const data = await callPy("py_get_filtered_matches", "ALL", "ALL", "");
    return (data.matches || []).find((m) => String(m.id) === String(UI.selectedEventId)) || null;
  }

  function formatKickoffCountdown(ms) {
    const total = Math.max(0, Math.floor(ms / 1000));
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const sec = total % 60;
    return `${h}j ${m}m ${sec}d`;
  }

  function predictedPlayerRows(players) {
    const valid = (players || []).filter((p) => p && p.name && p.name !== "Pemain");
    const groups = { gk: [], def: [], mid: [], att: [], other: [] };
    valid.forEach((p) => {
      const code = String(p.position || "").toUpperCase();
      const raw = String(p.rawPosition || p.positionLabel || "").toLowerCase();
      if (code === "GK" || /goal.?keeper|keeper/.test(raw)) groups.gk.push(p);
      else if (["CB", "RB", "LB"].includes(code) || /defend|back/.test(raw)) groups.def.push(p);
      else if (["DMF", "CMF", "AMF", "RMF", "LMF"].includes(code) || /midfield/.test(raw)) groups.mid.push(p);
      else if (["RWF", "LWF", "CF", "SS", "ST"].includes(code) || /forward|striker|winger|attack/.test(raw)) groups.att.push(p);
      else groups.other.push(p);
    });
    const starters = [...groups.gk.slice(0, 1), ...groups.def.slice(0, 4), ...groups.mid.slice(0, 3), ...groups.att.slice(0, 3)];
    const used = new Set(starters.map((p) => String(p.id)));
    for (const p of valid) { if (starters.length >= 11) break; if (!used.has(String(p.id))) { starters.push(p); used.add(String(p.id)); } }
    const bench = valid.filter((p) => !used.has(String(p.id))).slice(0, 7);
    const row = (p) => `<li class="predicted-player"><span class="predicted-number">#${esc(p.jersey || "—")}</span><span><strong>${esc(p.name)}</strong><small>${esc(p.positionLabel || p.rawPosition || "Posisi belum terverifikasi")}</small></span></li>`;
    return `<div class="predicted-formation">Proyeksi 4-3-3 · ${starters.length}/11 pemain</div><ol class="predicted-player-list">${starters.map(row).join("") || '<li class="muted">Data skuad belum tersedia.</li>'}</ol>${bench.length ? `<details class="predicted-bench"><summary>Kandidat cadangan (${bench.length})</summary><ol class="predicted-player-list">${bench.map(row).join("")}</ol></details>` : ""}`;
  }

  async function loadPredictionRoster(teamId, leagueCode) {
    let profile = await callPy("py_get_team_profile", teamId, "ALL");
    if (!profile.ok || !profile.players || !profile.players.length) {
      const slug = slugForLeague(leagueCode);
      const raw = await fetchTextRetry(`${ESPN_BASE}/${slug}/teams/${encodeURIComponent(teamId)}/roster`, 14000, 1);
      await callPy("py_ingest_espn_team_roster", raw, teamId, leagueCode);
      profile = await callPy("py_get_team_profile", teamId, "ALL");
    }
    return profile.players || [];
  }

  async function renderUpcomingLineupPrediction(summary) {
    const header = $("analysisHeader");
    if (!header || !UI.selectedEventId) return;
    let panel = $("preMatchLineupPanel");
    if (!panel) {
      panel = document.createElement("section");
      panel.id = "preMatchLineupPanel";
      panel.className = "prematch-lineup-panel";
      header.appendChild(panel);
    }
    const match = await getSelectedMatchRecord();
    if (!match || !match.date || match.state !== "pre") { panel.innerHTML = ""; return; }
    const kickoff = new Date(match.date).getTime();
    if (!Number.isFinite(kickoff)) { panel.innerHTML = ""; return; }
    const remaining = kickoff - Date.now();
    if (remaining > 2 * 60 * 60 * 1000) {
      panel.innerHTML = `<div class="prematch-countdown"><strong>Prediksi Line Up</strong><span>Aktif otomatis 2 jam sebelum kick-off</span><b>${formatKickoffCountdown(remaining - 2 * 60 * 60 * 1000)}</b><small>Hitung mundur menuju waktu aktivasi prediksi.</small></div>`;
      return;
    }
    if (remaining <= 0) { panel.innerHTML = `<div class="muted">Waktu kick-off telah tiba. Menunggu lineup resmi dari ESPN.</div>`; return; }
    if (lineupPredictionBusy) return;
    lineupPredictionBusy = true;
    panel.innerHTML = `<div class="empty-state">Menyiapkan prediksi susunan pemain dari roster ESPN...</div>`;
    try {
      const [homePlayers, awayPlayers] = await Promise.all([
        loadPredictionRoster(match.home.id, match.league),
        loadPredictionRoster(match.away.id, match.league),
      ]);
      const officialHome = summary && summary.rosters && summary.rosters.home && summary.rosters.home.starters && summary.rosters.home.starters.length >= 11;
      const officialAway = summary && summary.rosters && summary.rosters.away && summary.rosters.away.starters && summary.rosters.away.starters.length >= 11;
      const side = (label, players, official, officialRows) => `<article class="predicted-team"><h4>${esc(label)} <span>${official ? "LINEUP RESMI ESPN" : "PREDIKSI BERBASIS ROSTER"}</span></h4>${official ? predictedPlayerRows(officialRows) : predictedPlayerRows(players)}</article>`;
      panel.innerHTML = `<div class="prematch-title"><div><strong>Line Up Prediction</strong><small>Aktif dalam jendela 2 jam sebelum kick-off</small></div><span class="prediction-live-dot"></span></div><div class="prematch-teams">${side(match.home.fullName || match.home.name, homePlayers, officialHome, summary.rosters.home.starters)}${side(match.away.fullName || match.away.name, awayPlayers, officialAway, summary.rosters.away.starters)}</div><p class="prediction-disclaimer">Proyeksi 4-3-3 disusun dari kategori posisi dan urutan roster ESPN yang tersedia. Ini bukan konfirmasi starter, belum memperhitungkan cedera atau rotasi, dan dapat berubah. Susunan resmi hanya ditandai jika ESPN menyediakan minimal 11 starter.</p>`;
    } catch (err) {
      panel.innerHTML = `<div class="muted">Prediksi belum tersedia: ${esc(err.message)}. Roster ESPN belum dapat dimuat.</div>`;
    } finally { lineupPredictionBusy = false; }
  }

  function stopTrackTimer() {
    if (UI.trackTimer) {
      clearInterval(UI.trackTimer);
      UI.trackTimer = null;
    }
    const btn = $("btnTrackPlay");
    if (btn) btn.textContent = "Play";
  }

  async function renderAnalysisSub(cachedData = null) {
    stopTrackTimer();
    if (!pyReady) return;
    document.querySelectorAll(".sub-tab").forEach((b) => b.classList.toggle("active", b.dataset.sub === UI.analysisSub));
    const d = cachedData || (await callPy("py_get_match_analysis", UI.selectedEventId));
    if (!d || !d.ok) return;
    const body = $("analysisBody");

    if (UI.analysisSub === "tracking") {
      const svm = d.svm || {};
      const features = Array.isArray(svm.features) ? svm.features : [];
      const hasModel = Boolean(d.hasStats) && Number.isFinite(Number(svm.probHome)) && Number.isFinite(Number(svm.probDraw)) && Number.isFinite(Number(svm.probAway));
      const leader = hasModel ? (Number(svm.probHome) >= Number(svm.probAway) && Number(svm.probHome) >= Number(svm.probDraw) ? "home" : (Number(svm.probAway) >= Number(svm.probDraw) ? "away" : "draw")) : "draw";
      const outcomeLabel = leader === "home" ? d.home.name : (leader === "away" ? d.away.name : "Hasil imbang");
      const featureRows = features.map(f => `<tr><td>${esc(f.label)}</td><td class="num">${esc(f.diff)}</td><td class="num">${esc(f.weight)}</td></tr>`).join("");
      body.innerHTML = `
        <div class="card tracking-truth-card">
          <div class="tracking-truth-head"><strong>Tracking & evaluasi taktik berbasis data</strong><span class="count-badge">SVM aktif</span></div>
          <p>Panel ini membaca statistik dan event yang benar-benar diterima dari ESPN. Model Linear SVM mengevaluasi kecenderungan pertandingan; NEXSPORT tidak mengarang koordinat, lintasan, jarak, atau pergerakan pemain.</p>
          <div class="tracking-source-note">Sumber: ESPN Match Summary / Boxscore • Koordinat pemain bertimestamp: tidak tersedia pada feed ini</div>
        </div>
        ${hasModel ? `<div class="card tactical-svm-card">
          <h3>Evaluasi kondisi pertandingan — Linear SVM</h3>
          <p class="muted">Indikasi model berdasarkan statistik yang tersedia saat sinkronisasi, bukan kepastian hasil.</p>
          <div class="prob-bar"><div class="prob-seg" style="width:${Number(svm.probHome)}%;background:${esc(d.home.color)}">${Number(svm.probHome)}%</div><div class="prob-seg" style="width:${Number(svm.probDraw)}%;background:#64748b">${Number(svm.probDraw)}%</div><div class="prob-seg" style="width:${Number(svm.probAway)}%;background:${esc(d.away.color)}">${Number(svm.probAway)}%</div></div>
          <div class="tactical-scenario-grid">
            <article class="tactical-scenario"><small>Skenario A · dominasi tuan rumah</small><strong>${Number(svm.probHome)}%</strong><p>${Number(svm.probHome) >= 40 ? `${esc(d.home.name)} lebih berpeluang mempertahankan inisiatif berdasarkan indikator statistik saat ini.` : `Data saat ini belum menunjukkan dukungan kuat untuk dominasi ${esc(d.home.name)}.`}</p></article>
            <article class="tactical-scenario"><small>Skenario B · pertandingan seimbang</small><strong>${Number(svm.probDraw)}%</strong><p>${Number(svm.probDraw) >= 35 ? "Kedua tim berpotensi saling menahan; perubahan kecil pada efektivitas serangan dapat mengubah arah laga." : "Indikasi hasil imbang relatif lebih rendah dibanding skenario lainnya."}</p></article>
            <article class="tactical-scenario"><small>Skenario C · dominasi tim tamu</small><strong>${Number(svm.probAway)}%</strong><p>${Number(svm.probAway) >= 40 ? `${esc(d.away.name)} lebih berpeluang mengambil inisiatif berdasarkan indikator statistik saat ini.` : `Data saat ini belum menunjukkan dukungan kuat untuk dominasi ${esc(d.away.name)}.`}</p></article>
          </div>
          <p class="tactical-conclusion">Indikasi tertinggi model: <strong>${esc(outcomeLabel)}</strong> · skor keputusan ${esc(svm.decisionScore ?? "—")}</p>
          <h4>Faktor data yang memengaruhi evaluasi</h4>
          <div class="table-wrap"><table><thead><tr><th>Indikator ESPN</th><th class="num">Selisih (H−A)</th><th class="num">Kontribusi SVM</th></tr></thead><tbody>${featureRows || '<tr><td colspan="3">Fitur model belum tersedia.</td></tr>'}</tbody></table></div>
        </div>` : `<div class="card"><div class="empty-state">Evaluasi SVM belum dapat ditampilkan karena statistik pertandingan belum tersedia. NEXSPORT tidak akan mengganti data kosong dengan angka perkiraan.</div></div>`}
        <div class="card"><h3>Batas data pergerakan pemain</h3><p>Visualisasi posisi seluruh pemain baru dapat dibuat jika penyedia data mengirim koordinat setiap pemain beserta timestamp. Formasi lineup hanya menunjukkan susunan awal, bukan posisi aktual selama pertandingan.</p><p class="muted">Untuk sementara, kemungkinan di atas adalah skenario hasil/arah pertandingan dari SVM, bukan prediksi koordinat atau rute gerak pemain.</p></div>`;
      stopTrackTimer();
    } else if (UI.analysisSub === "timeline") {
      const evs = d.events || [];
      body.innerHTML = `<div class="card">${evs.length ? evs.map((e) => `
        <div class="timeline-item">
          <div class="tl-min">${esc(e.minuteDisplay)}</div>
          <div class="tl-badge ${esc(e.kind)}">${esc(e.kind)}</div>
          <div>${esc(e.text)} ${e.playerName ? `<strong>${esc(e.playerName)}${e.jersey ? ` (#${esc(e.jersey)})` : ""}</strong>` : ""} ${e.teamName ? `<span class="muted">(${esc(e.teamName)})</span>` : ""}</div>
        </div>
      `).join("") : '<div class="empty-state">Belum ada event timeline tercatat.</div>'}</div>`;
    } else if (UI.analysisSub === "stats") {
      const st = d.stats || [];
      body.innerHTML = `<div class="card">${st.length ? st.map((s) => {
        const tot = (Number(s.homeNum) || 0) + (Number(s.awayNum) || 0) || 1;
        const hw = Math.min(100, Math.round(((Number(s.homeNum) || 0) / tot) * 100));
        const aw = 100 - hw;
        return `
          <div class="stat-row">
            <div class="stat-head">
              <span>${esc(s.homeDisplay)}</span>
              <span class="muted">${esc(s.label)}</span>
              <span>${esc(s.awayDisplay)}</span>
            </div>
            <div class="stat-bar-wrap">
              <div class="stat-bar-left"><div class="stat-fill" style="width:${hw}%;background:${esc(d.home.color)}"></div></div>
              <div class="stat-bar-right"><div class="stat-fill" style="width:${aw}%;background:${esc(d.away.color)}"></div></div>
            </div>
          </div>
        `;
      }).join("") : '<div class="empty-state">Statistik boxscore belum tersedia dari ESPN.</div>'}</div>`;
    } else if (UI.analysisSub === "lineup") {
      const renderSide = (side, label) => {
        const r = d.rosters[side];
        const row = (p) => `<tr><td class="num"><strong>${esc(p.jersey || "—")}</strong></td><td>${esc(p.name || "Pemain belum teridentifikasi")} ${p.captain ? "(C)" : ""}</td><td><span class="pos-badge ${posBadgeClass(p.position)}">${esc(playerPositionText(p))}</span>${p.posExact ? "" : " *"}</td><td>${esc(p.country || "—")}</td></tr>`;
        return `
          <div class="card">
            <h3 style="margin:0 0 8px">${esc(label)} — ${esc(r.formation)}</h3>
            <div class="table-wrap"><table><thead><tr><th class="num">#</th><th>Pemain</th><th>Posisi</th><th>Negara</th></tr></thead><tbody>
              ${r.starters.length ? r.starters.map(row).join("") : `<tr><td colspan="4" class="muted">Susunan pemain belum tersedia dari ESPN untuk tim ini.</td></tr>`}
              ${r.bench.length ? `<tr><td colspan="4" class="muted"><strong>Cadangan</strong></td></tr>${r.bench.map(row).join("")}` : ""}
            </tbody></table></div>
          </div>
        `;
      };
      body.innerHTML = `<div class="two-col">${renderSide("home", d.home.name)}${renderSide("away", d.away.name)}</div>`;
    } else if (UI.analysisSub === "svm") {
      const svm = d.svm;
      const mom = d.momentum || [];
      body.innerHTML = `
        <div class="card mb-12">
          <h3 style="margin:0 0 6px">Momentum Pertandingan (per 5 menit)</h3>
          <div class="mom-bars">
            ${mom.map((m) => {
              const h = Math.min(48, Math.max(4, Math.abs(m.value) * 0.48));
              const isH = m.value >= 0;
              return `<div class="mom-col" title="${esc(m.label)}: ${m.value}"><div class="mom-fill" style="height:${h}%;margin-${isH ? "bottom" : "top"}:auto;background:${isH ? esc(d.home.color) : esc(d.away.color)}"></div></div>`;
            }).join("")}
          </div>
        </div>
        <div class="card">
          <h3 style="margin:0 0 6px">Evaluasi Linear SVM (Skor Keputusan: ${svm.decisionScore})</h3>
          <div class="prob-bar">
            <div class="prob-seg" style="width:${svm.probHome}%;background:${esc(d.home.color)}">${svm.probHome}%</div>
            <div class="prob-seg" style="width:${svm.probDraw}%;background:#52525b">${svm.probDraw}%</div>
            <div class="prob-seg" style="width:${svm.probAway}%;background:${esc(d.away.color)}">${svm.probAway}%</div>
          </div>
          <div class="table-wrap"><table><thead><tr><th>Fitur</th><th class="num">Selisih (H-A)</th><th class="num">Kontribusi Bobot</th></tr></thead><tbody>
            ${svm.features.map((f) => `<tr><td>${esc(f.label)}</td><td class="num">${f.diff}</td><td class="num">${f.weight}</td></tr>`).join("")}
          </tbody></table></div>
        </div>
      `;
    }
  }

  async function updateTrackingFrame() {
    if (!pyReady || !UI.selectedEventId) return;
    const frame = await callPy("py_get_tracking_frame", UI.selectedEventId, UI.trackMinute, UI.trackTeamFilter);
    UI.lastFrame = frame;
    if ($("trackPhase")) $("trackPhase").textContent = `${frame.phase} (Mom: ${frame.momentum})`;
    if ($("trackEvent")) $("trackEvent").textContent = frame.activeEvent || "Tidak ada event kunci pada menit ini";
    const list = $("trackingPlayersList");
    if (list) {
      const players = frame.players || [];
      list.innerHTML = players.length ? `<div class="tracking-list-title">Pemain pada lapangan</div><div class="tracking-list-grid">${players.map(p => `<button type="button" class="tracking-player-chip ${p.id === UI.selectedPlayerId ? "active" : ""}" data-player-id="${esc(p.id)}"><strong>#${esc(p.jersey || "—")}</strong><span>${esc(p.name || p.shortName || "Pemain")}</span><small>${esc(p.teamAbbr || "")}</small></button>`).join("")}</div>` : `<div class="muted">Data pemain tracking tidak tersedia pada summary pertandingan ini.</div>`;
      list.querySelectorAll("[data-player-id]").forEach(btn => btn.addEventListener("click", () => {
        const chosen = players.find(p => String(p.id) === btn.dataset.playerId);
        if (!chosen) return;
        UI.selectedPlayerId = chosen.id;
        drawPitch(frame);
        showTrackingPlayer(chosen);
        list.querySelectorAll(".tracking-player-chip").forEach(x => x.classList.toggle("active", x === btn));
      }));
    }
    drawPitch(frame);
  }

  function drawPitch(frame) {
    const canvas = $("pitchCanvas");
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    if (rect.width < 60 || rect.height < 60) return;
    const dpr = Math.max(1, window.devicePixelRatio || 1);
    canvas.width = Math.round(rect.width * dpr);
    canvas.height = Math.round(rect.height * dpr);
    const ctx = canvas.getContext("2d");
    ctx.scale(dpr, dpr);
    const w = rect.width, h = rect.height;

    ctx.fillStyle = "#165c36";
    ctx.fillRect(0, 0, w, h);
    for (let i = 0; i < 10; i++) {
      ctx.fillStyle = i % 2 === 0 ? "rgba(255,255,255,0.035)" : "rgba(0,0,0,0.04)";
      ctx.fillRect((w / 10) * i, 0, w / 10, h);
    }
    ctx.strokeStyle = "rgba(255,255,255,0.75)";
    ctx.lineWidth = 1.6;
    ctx.strokeRect(10, 10, w - 20, h - 20);
    ctx.beginPath();
    ctx.moveTo(w / 2, 10);
    ctx.lineTo(w / 2, h - 10);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(w / 2, h / 2, Math.min(w, h) * 0.14, 0, Math.PI * 2);
    ctx.stroke();
    const bw = w * 0.15, bh = h * 0.5;
    ctx.strokeRect(10, (h - bh) / 2, bw, bh);
    ctx.strokeRect(w - 10 - bw, (h - bh) / 2, bw, bh);

    for (const p of frame.players || []) {
      const x = 10 + (p.x / 100) * (w - 20);
      const y = 10 + (p.y / 100) * (h - 20);
      const sel = p.id === UI.selectedPlayerId;
      ctx.beginPath();
      ctx.arc(x, y, sel ? 14 : 11, 0, Math.PI * 2);
      ctx.fillStyle = p.color || "#dd0000";
      ctx.fill();
      ctx.lineWidth = sel ? 3 : 1.8;
      ctx.strokeStyle = sel ? "#facc15" : "#fff";
      ctx.stroke();

      ctx.fillStyle = "#fff";
      ctx.font = `bold ${Math.max(10, Math.min(12, w / 34))}px Arial`;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(String(p.jersey || "-"), x, y);

      const label = String(p.shortName || p.name || "").trim();
      ctx.font = `600 ${Math.max(9, Math.min(11, w / 38))}px Arial`;
      ctx.lineWidth = 3;
      ctx.strokeStyle = "rgba(0,0,0,.72)";
      ctx.strokeText(label.slice(0, 12), x, y + 19);
      ctx.fillStyle = "#fff";
      ctx.fillText(label.slice(0, 12), x, y + 19);
    }

    if (frame.ball) {
      const bx = 10 + (frame.ball.x / 100) * (w - 20);
      const by = 10 + (frame.ball.y / 100) * (h - 20);
      ctx.beginPath();
      ctx.arc(bx, by, 5.5, 0, Math.PI * 2);
      ctx.fillStyle = "#ffffff";
      ctx.fill();
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = "#111827";
      ctx.stroke();
    }
  }

  function showTrackingPlayer(player) {
    const inspector = $("playerInspector");
    if (!inspector || !player) return;
    const m = player.metrics || {};
    inspector.innerHTML = `
      <div style="display:flex;align-items:center;gap:8px;margin-bottom:8px;flex-wrap:wrap">
        <span class="pos-badge ${posBadgeClass(player.position)}">${esc(playerPositionText(player))}</span>
        <strong>#${esc(player.jersey || "—")} ${esc(player.name || player.shortName || "Pemain")}</strong>
      </div>
      <div class="muted">${esc(player.teamAbbr || "—")} • Asal: ${esc(player.country || "—")}</div>
      <div class="inspector-kv">
        <div class="kv-box"><small>Jarak estimasi</small><strong>${m.distanceKm ?? "—"} km</strong></div>
        <div class="kv-box"><small>Top Sprint estimasi</small><strong>${m.sprintKmh ?? "—"} km/j</strong></div>
        <div class="kv-box"><small>Operan estimasi</small><strong>${m.passes ?? "—"} (${m.passAcc ?? "—"}%)</strong></div>
        <div class="kv-box"><small>Rating estimasi</small><strong>${m.rating ?? "—"}</strong></div>
      </div>`;
  }

  function onCanvasClick(e) {
    if (!UI.lastFrame) return;
    const rect = e.currentTarget.getBoundingClientRect();
    const cx = e.clientX - rect.left, cy = e.clientY - rect.top;
    const w = rect.width, h = rect.height;
    let best = null, bestDist = 28;
    for (const p of UI.lastFrame.players || []) {
      const x = 10 + (p.x / 100) * (w - 20);
      const y = 10 + (p.y / 100) * (h - 20);
      const dist = Math.hypot(cx - x, cy - y);
      if (dist < bestDist) { bestDist = dist; best = p; }
    }
    if (best) {
      UI.selectedPlayerId = best.id;
      drawPitch(UI.lastFrame);
      showTrackingPlayer(best);
    }
  }

  function standingsZone(league, rank, total) {
    const rules = {
      EPL: { ucl: 4, uel: 5, uecl: 6, relegation: 3 }, LAL: { ucl: 4, uel: 5, uecl: 6, relegation: 3 },
      SA: { ucl: 4, uel: 5, uecl: 6, relegation: 3 }, BUN: { ucl: 4, uel: 5, uecl: 0, relegation: 2, playoff: 1 },
      L1: { ucl: 3, uel: 5, uecl: 6, relegation: 2 }, ERE: { ucl: 2, uel: 4, uecl: 5, relegation: 2 },
      POR: { ucl: 2, uel: 3, uecl: 4, relegation: 2, playoff: 1 },
      UCL: { ucl: 8, uel: 24, uecl: 0 }, UEL: { ucl: 8, uel: 24, uecl: 0 },
      SPL: { relegation: 3 }, MLS: {}, BRA: { ucl: 4, uel: 6, uecl: 7, relegation: 4 }, ARG: {}, JPN: { relegation: 3 }
    };
    const r = rules[league] || {};
    if (r.relegation && rank > total - r.relegation) return { cls: "zone-relegation", label: "Degradasi" };
    if (r.playoff && rank === total - r.relegation) return { cls: "zone-playoff", label: "Play-off degradasi" };
    if (league === "UCL" || league === "UEL") {
      if (rank <= 8) return { cls: "zone-ucl", label: "Lolos 16 besar" };
      if (rank <= 24) return { cls: "zone-uel", label: "Play-off gugur" };
      return { cls: "zone-relegation", label: "Tersingkir" };
    }
    if (r.ucl && rank <= r.ucl) return { cls: "zone-ucl", label: "Liga Champions" };
    if (r.uel && rank <= r.uel) return { cls: "zone-uel", label: "Liga Europa" };
    if (r.uecl && rank <= r.uecl) return { cls: "zone-uecl", label: "Conference League" };
    return { cls: "", label: "" };
  }

  async function renderStandings() {
    if (!pyReady) return;
    // Klasemen memakai satu-satunya kontrol liga: leagueStrip di header.
    if (UI.league !== "ALL") UI.standingsLeague = UI.league;
    const data = await callPy("py_get_standings", UI.standingsLeague);
    const groups = data.groups || [];
    if (!groups.length) {
      $("standingsContainer").innerHTML = `<div class="empty-state">Klasemen untuk ${esc(data.name)} belum tersedia. Klik <strong>↻ Perbarui Klasemen</strong> untuk mencoba lagi.</div>`;
      return;
    }
    $("standingsContainer").innerHTML = groups.map((g) => `
      <div style="margin-bottom:16px">
        <div style="display:flex;align-items:center;gap:8px;margin-bottom:10px;font-weight:800">
          ${leagueBadgeHtml(UI.standingsLeague, 22)}
          <span>${esc(g.name)}</span>
        </div>
        <div class="table-wrap"><table>
          <thead><tr>
            <th>#</th><th>Klub</th><th class="num">M</th><th class="num">W</th><th class="num">D</th>
            <th class="num">L</th><th class="num">GF</th><th class="num">GA</th><th class="num">GD</th><th class="num">Poin</th>
          </tr></thead>
          <tbody>
            ${g.rows.map((r) => {
              const zone = standingsZone(UI.standingsLeague, Number(r.rank), g.rows.length);
              return `
              <tr class="${zone.cls}">
                <td><strong>${r.rank}</strong></td>
                <td><button class="club-link-btn" data-tid="${esc(r.teamId)}">${clubLogoHtml(r.logo, r.abbr, 20)} <span>${esc(r.name)}</span></button></td>
                <td class="num">${r.played}</td><td class="num">${r.wins}</td><td class="num">${r.draws}</td>
                <td class="num">${r.losses}</td><td class="num">${r.gf}</td><td class="num">${r.ga}</td>
                <td class="num">${r.gd > 0 ? `+${r.gd}` : r.gd}</td><td class="num"><strong>${r.pts}</strong></td>
              </tr>`;
            }).join("")}
          </tbody>
        </table></div>
      </div>
    `).join("");

  }

  async function renderClubs() {
    if (!pyReady) return;
    const data = await callPy("py_get_teams", UI.clubsLeague, "");
    const teams = data.teams || [];
    const loaded = teams.filter((t) => t.rosterLoaded).length;
    $("clubsSummary").textContent = `${teams.length} klub ditampilkan • ${loaded} skuad sudah dimuat. Klik kartu klub untuk melihat pelatih, presiden klub, stadion, kota asal, sponsor & seluruh pemain.`;
    if (!teams.length) {
      $("clubsGrid").innerHTML = `<div class="empty-state">Belum ada klub sesuai filter. Tekan Sync terlebih dahulu.</div>`;
      return;
    }
    $("clubsGrid").innerHTML = teams.map((t) => {
      const isSeed = t.isOverrideSeed || String(t.id || "").startsWith("ov-");
      return `
      <button class="club-card" data-tid="${esc(t.id)}">
        <div class="cc-head">
          ${clubLogoHtml(t.logo, t.abbr, 42)}
          <div style="min-width:0">
            <div class="cc-name">${esc(t.name)}</div>
            <div class="cc-leagues">
              ${(t.leagues || []).map((l) => `<span class="mini-tag">${esc(l)}</span>`).join("")}
              ${t.rosterLoaded ? `<span class="mini-tag" style="color:#86efac">${t.squadSize} pemain</span>` : `<span class="mini-tag">${isSeed ? "Metadata lokal" : "Klik muat skuad"}</span>`}
            </div>
          </div>
        </div>
        <div class="cc-meta">
          <div class="cc-meta-row"><span>Manajer / Pelatih</span><strong>${esc(t.manager || t.coach || "—")}</strong></div>
          <div class="cc-meta-row"><span>Presiden Klub</span><strong>${esc(t.president || "—")}</strong></div>
          <div class="cc-meta-row"><span>Stadion</span><strong>${esc(t.stadium || t.venue || "—")}</strong></div>
          <div class="cc-meta-row"><span>Kota Asal</span><strong>${esc(t.city || "—")}</strong></div>
          <div class="cc-meta-row"><span>Sponsor</span><strong>${esc(t.sponsor || "—")}</strong></div>
        </div>
      </button>
    `;
    }).join("");

  }

  async function fetchClubDetailAndRoster(teamId, force = false) {
    if (String(teamId || "").startsWith("ov-")) return;
    const prof = await callPy("py_get_team_profile", teamId, "ALL");
    if (!prof.ok) return;
    const t = prof.team;
    if (!force && t.detailLoaded && t.rosterLoaded) return;
    const slug = slugForLeague(t.league || (t.leagues && t.leagues[0]) || "EPL");
    const [dRes, rRes] = await Promise.allSettled([
      fetchTextRetry(`${ESPN_BASE}/${slug}/teams/${encodeURIComponent(teamId)}`, 14000, 1),
      fetchTextRetry(`${ESPN_BASE}/${slug}/teams/${encodeURIComponent(teamId)}/roster`, 14000, 1),
    ]);
    if (dRes.status === "fulfilled") await callPy("py_ingest_espn_team_detail", dRes.value, teamId, t.league || "");
    if (rRes.status === "fulfilled") await callPy("py_ingest_espn_team_roster", rRes.value, teamId, t.league || "");
  }

  async function openClubModal(teamId) {
    if (!pyReady) {
      toast("Python engine belum siap.");
      return;
    }
    UI.activeClubId = teamId;
    UI.activePosFilter = "ALL";
    $("clubModal").classList.remove("hidden");
    $("clubModalBody").innerHTML = `<div class="empty-state">Memuat profil klub &amp; skuad dari ESPN...</div>`;
    try {
      await fetchClubDetailAndRoster(teamId, false);
      await renderClubModalContent();
      if (UI.view === "clubs") await renderClubs();
    } catch (e) {
      $("clubModalBody").innerHTML = `<div class="empty-state">Gagal memuat detail klub: ${esc(e.message)}</div>`;
    }
  }

  async function renderClubModalContent() {
    const prof = await callPy("py_get_team_profile", UI.activeClubId, UI.activePosFilter);
    if (!prof.ok) {
      $("clubModalBody").innerHTML = `<div class="empty-state">${esc(prof.error)}</div>`;
      return;
    }
    const t = prof.team;
    const isSeed = Boolean(t.isOverrideSeed) || String(t.id || "").startsWith("ov-");
    const valOrMiss = (v, hint = "Belum tersedia (isi overrides.json)") =>
      v ? `<strong>${esc(v)}</strong>` : `<span class="missing">${esc(hint)}</span>`;

    const posChips = [
      `<button class="pos-chip ${UI.activePosFilter === "ALL" ? "active" : ""}" data-pos="ALL">ALL<span class="cnt">${prof.totalPlayers}</span></button>`,
      ...(prof.positions || []).map((p) => `
        <button class="pos-chip ${UI.activePosFilter === p ? "active" : ""}" data-pos="${esc(p)}">${esc(p)} · ${esc(positionLabel(p))}<span class="cnt">${prof.posCounts[p] || 0}</span></button>
      `),
      ...(prof.unverifiedPositionCount ? [`<button class="pos-chip ${UI.activePosFilter === "UNK" ? "active" : ""}" data-pos="UNK">Belum terverifikasi<span class="cnt">${prof.unverifiedPositionCount}</span></button>`] : []),
    ].join("");

    $("clubModalBody").innerHTML = `
      <div class="club-hero">
        ${clubLogoHtml(t.logo, t.abbr, 64)}
        <div style="flex:1;min-width:200px">
          <h2 id="clubModalTitle">${esc(t.name)}</h2>
          <div style="display:flex;align-items:center;gap:8px;margin-top:4px;flex-wrap:wrap">
            ${(t.leagues || []).map((l) => `<span class="mini-tag" style="display:inline-flex;align-items:center;gap:5px">${leagueBadgeHtml(l, 14)} ${esc(l)}</span>`).join("")}
            <span class="mini-tag">${isSeed ? "Cadangan lokal (overrides.json)" : `ID ESPN: ${esc(t.id)}`}</span>
          </div>
        </div>
        ${isSeed ? "" : `<button id="btnRefreshClub" class="btn btn-outline" type="button">Segarkan Skuad</button>`}
      </div>

      <div class="info-grid">
        <div class="info-tile"><small>Kompetisi</small>${valOrMiss((t.leagues || [t.league]).filter(Boolean).join(", "))}</div>
        <div class="info-tile"><small>Musim Data Skuad</small>${valOrMiss(t.season, "Belum diberikan oleh sumber data")}</div>
        <div class="info-tile"><small>Pembaruan Detail Klub</small>${valOrMiss(t.detailUpdatedAt ? new Date(t.detailUpdatedAt).toLocaleString("id-ID") : "", "Belum disinkronkan")}</div>
        <div class="info-tile"><small>Pembaruan Skuad</small>${valOrMiss(t.rosterUpdatedAt ? new Date(t.rosterUpdatedAt).toLocaleString("id-ID") : "", "Belum disinkronkan")}</div>
        <div class="info-tile"><small>Manajer / Pelatih Kepala</small>${valOrMiss(t.manager || t.coach)}</div>
        <div class="info-tile"><small>Asisten Pelatih</small>${valOrMiss(t.assistant_coach || t.assistantCoach, "Belum tersedia / belum terverifikasi")}</div>
        <div class="info-tile"><small>Presiden Klub / Ketua</small>${valOrMiss(t.president, "Belum tersedia / belum terverifikasi")}</div>
        <div class="info-tile"><small>Pemilik</small>${valOrMiss(t.owner, "Belum tersedia / belum terverifikasi")}</div>
        <div class="info-tile"><small>Sponsor Utama Jersey</small>${valOrMiss(t.sponsor, "Belum tersedia / belum terverifikasi")}</div>
        <div class="info-tile"><small>Produsen Apparel / Kit</small>${valOrMiss(t.kit_manufacturer || t.kitManufacturer || t.shirt_supplier || t.apparel_manufacturer, "Belum tersedia / belum terverifikasi")}</div>
        <div class="info-tile"><small>Stadion / Kandang</small>${valOrMiss(t.stadium || t.venue)}</div>
        ${t.capacity ? `<div class="info-tile"><small>Kapasitas</small><strong>${esc(t.capacity)}</strong></div>` : ""}
        <div class="info-tile"><small>Kota Stadion / Negara</small>${valOrMiss([t.city, t.country].filter(Boolean).join(", "))}</div>
        ${t.nickname ? `<div class="info-tile"><small>Julukan</small><strong>${esc(t.nickname)}</strong></div>` : ""}
        ${t.founded ? `<div class="info-tile"><small>Didirikan</small><strong>${esc(t.founded)}</strong></div>` : ""}
      </div>

      <h3 style="margin:14px 0 8px">5 Pertandingan Terakhir</h3>
      <div class="table-wrap">
        ${(prof.recentMatches || []).length ? `<table>
          <thead><tr><th>Tanggal</th><th>Pertandingan</th><th class="num">Skor</th><th>Hasil</th></tr></thead>
          <tbody>${prof.recentMatches.map((m) => {
            const isHome = String(m.home && m.home.id) === String(t.id);
            const own = Number((isHome ? m.home : m.away).score);
            const opp = Number((isHome ? m.away : m.home).score);
            const valid = Number.isFinite(own) && Number.isFinite(opp);
            const outcome = !valid ? "—" : own > opp ? "Menang" : own < opp ? "Kalah" : "Seri";
            const opponent = isHome ? m.away : m.home;
            return `<tr><td><small>${esc(m.dateWib || m.date || "—")}</small></td><td>${isHome ? "vs" : "@"} ${esc(opponent && (opponent.fullName || opponent.name) || "Lawan")}</td><td class="num"><strong>${valid ? `${own}–${opp}` : "—"}</strong></td><td>${outcome}</td></tr>`;
          }).join("")}</tbody>
        </table>` : `<div class="empty-state">Belum ada hasil pertandingan selesai dari ESPN untuk klub ini. Muat arsip historis 12 bulan untuk mengisi bagian ini.</div>`}
      </div>

      <h3 style="margin:6px 0 8px">Skuad Pemain (${prof.players.length} dari ${prof.totalPlayers})</h3>
      <div class="pos-chips">${posChips}</div>
      <div class="table-wrap">
        ${prof.players.length ? `<table>
          <thead><tr>
            <th class="num">#</th><th>Pemain</th><th>Posisi</th><th>Asal Negara</th><th class="num">Usia</th><th>Tinggi</th><th>Info Tambahan</th>
          </tr></thead>
          <tbody>
            ${prof.players.map((p) => {
              const initials = esc((p.name || "P").split(" ").map((x) => x[0]).slice(0, 2).join(""));
              return `
              <tr>
                <td class="num"><strong>${esc(p.jersey)}</strong></td>
                <td>
                  <div class="player-cell">
                    ${p.headshot ? `<img class="player-avatar" src="${esc(p.headshot)}" alt="Foto ${esc(p.name)}" loading="lazy" onerror="this.outerHTML='<span class=\\'player-avatar player-avatar-fallback\\'>${initials}</span>'" />` : `<span class="player-avatar player-avatar-fallback">${initials}</span>`}
                    <div>
                      <strong>${esc(p.name)}</strong>
                      ${p.posExact ? "" : `<div class="muted" style="font-size:11px">Sumber posisi: ${esc(p.rawPosition || "tidak tersedia")} · belum terverifikasi</div>`}
                    </div>
                  </div>
                </td>
                <td><span class="pos-badge ${posBadgeClass(p.position)}" title="${esc(p.rawPosition)}">${p.position === "UNK" ? "Belum terverifikasi" : `<strong>${esc(p.position)}</strong> · ${esc(positionLabel(p.position))}`}</span><div class="muted" style="font-size:10px">Sumber: ${esc(p.posSource || "tidak tersedia")}</div>${p.secondaryPositions && p.secondaryPositions.length ? `<div class="muted" style="font-size:10px">Sekunder: ${esc(p.secondaryPositions.join(", "))}</div>` : ""}</td>
                <td>
                  <span class="flag-cell">
                    ${p.flagUrl ? `<img class="flag-img" src="${esc(p.flagUrl)}" alt="" loading="lazy" onerror="this.style.display='none'" />` : ""}
                    <span>${esc(p.country)}</span>
                  </span>
                </td>
                <td class="num">${p.age || "—"}</td>
                <td>${esc(p.height || "—")}</td>
                <td><small>${esc([p.birthDate || p.birth_date, p.preferredFoot || p.preferred_foot, ...(Array.isArray(p.secondaryPositions) ? p.secondaryPositions : [])].filter(Boolean).join(" · ") || "—")}</small></td>
              </tr>
            `;
            }).join("")}
          </tbody>
        </table>` : `<div class="empty-state">${isSeed ? "Entri ini berasal dari overrides.json (belum terhubung ke ID ESPN). Tekan Sync saat terhubung internet untuk memuat roster pemain." : (prof.totalPlayers === 0 ? "Roster ESPN kosong untuk klub ini atau belum termuat." : `Tidak ada pemain pada posisi ${esc(UI.activePosFilter)}.`)}</div>`}
      </div>
      <p class="muted" style="margin-top:10px">Posisi hanya diberi kode GK–ST jika didukung posisi spesifik ESPN, data lineup, atau verifikasi pemain. Kategori umum Defender/Midfielder/Forward tidak dipaksakan menjadi CB/CMF/ST. Avatar memakai headshot ESPN; jika foto tidak tersedia, inisial pemain menjadi fallback.</p>
      ${t.fieldSources && Object.keys(t.fieldSources).length ? `<details class="muted" style="margin-top:8px"><summary>Sumber dan status verifikasi data klub</summary><div style="margin-top:6px">${Object.entries(t.fieldSources).map(([k,v]) => `<div>${esc(k)}: ${esc(v)}</div>`).join("")}</div></details>` : ""}
    `;

    if ($("btnRefreshClub")) {
      $("btnRefreshClub").addEventListener("click", async () => {
        $("btnRefreshClub").disabled = true;
        $("btnRefreshClub").textContent = "Memuat...";
        try {
          await fetchClubDetailAndRoster(UI.activeClubId, true);
          await renderClubModalContent();
          await renderClubs();
          toast("Profil & skuad klub diperbarui.");
        } catch (err) {
          toast(`Gagal memperbarui klub: ${err.message}`);
        } finally {
          if ($("btnRefreshClub")) {
            $("btnRefreshClub").disabled = false;
            $("btnRefreshClub").textContent = "Segarkan Skuad";
          }
        }
      });
    }
    $("clubModalBody").querySelectorAll(".pos-chip").forEach((b) => {
      b.addEventListener("click", async () => {
        UI.activePosFilter = b.dataset.pos;
        await renderClubModalContent();
      });
    });
  }

  async function loadAllClubCoaches() {
    if (!pyReady || batchLoading) return;
    const data = await callPy("py_get_teams", "ALL", "");
    const all = data.teams || [];
    // Hanya klub dengan ID ESPN asli yang dapat diminta profil pelatihnya.
    // Refresh detail untuk semua klub ESPN agar musim, venue, kapasitas, kota,
    // negara dan staf tidak tertinggal hanya karena nama pelatih lama sudah ada.
    const list = all.filter((t) => !String(t.id || "").startsWith("ov-") && (
      !t.detailLoaded || !(t.manager || t.coach) || !(t.stadium || t.venue) || !t.capacity || !t.city
    ));
    const unavailable = all.filter((t) => String(t.id || "").startsWith("ov-")).length;
    if (!list.length) {
      toast(`Metadata ESPN sudah tersinkron untuk klub yang tersedia. Klub cadangan lokal: ${unavailable}.`);
      return;
    }
    batchLoading = true;
    const btn = $("btnLoadClubCoaches");
    btn.disabled = true;
    let done = 0, found = 0, failed = 0;
    btn.textContent = `Memuat metadata 0/${list.length}...`;
    try {
      // Batasi tiga permintaan bersamaan agar tidak membebani endpoint ESPN.
      for (let i = 0; i < list.length; i += 3) {
        const chunk = list.slice(i, i + 3);
        const results = await Promise.allSettled(chunk.map(async (t) => {
          const league = t.league || (t.leagues || [])[0] || "EPL";
          const slug = slugForLeague(league);
          const raw = await fetchTextRetry(`${ESPN_BASE}/${slug}/teams/${encodeURIComponent(t.id)}`, 14000, 1);
          const out = await callPy("py_ingest_espn_team_detail", raw, t.id, league);
          if (out && out.ok && (out.team?.manager || out.team?.coach)) return true;
          return false;
        }));
        for (const r of results) {
          if (r.status === "rejected") failed++;
          else if (r.value) found++;
        }
        done += chunk.length;
        btn.textContent = `Memuat metadata ${Math.min(done, list.length)}/${list.length}...`;
      }
      await renderClubs();
      const finalData = await callPy("py_get_teams", "ALL", "");
      const withCoach = (finalData.teams || []).filter((t) => t.manager || t.coach).length;
      const total = (finalData.teams || []).length;
      toast(`Sinkronisasi metadata selesai: pelatih ${withCoach}/${total}. Detail berhasil ${found}; gagal ${failed}; klub tanpa ID ESPN ${unavailable}.`);
    } finally {
      batchLoading = false;
      btn.disabled = false;
      btn.textContent = "Sinkronkan Metadata Semua Klub";
    }
  }

  async function loadAllSquadsForCurrentLeague() {
    if (!pyReady || batchLoading) return;
    const targetLeague = UI.clubsLeague;
    if (targetLeague === "ALL") {
      toast("Pilih satu liga terlebih dahulu di dropdown agar tidak terkena rate-limit ESPN.");
      return;
    }
    const data = await callPy("py_get_teams", targetLeague, "");
    const list = (data.teams || []).filter((t) => !t.rosterLoaded && !t.isOverrideSeed && !String(t.id || "").startsWith("ov-"));
    if (!list.length) {
      toast(`Semua skuad ESPN yang tersedia di ${targetLeague} sudah termuat.`);
      return;
    }
    batchLoading = true;
    $("btnLoadLeagueSquads").disabled = true;
    $("btnLoadLeagueSquads").textContent = `Memuat 0/${list.length}...`;
    let done = 0;
    try {
      for (let i = 0; i < list.length; i += 3) {
        const chunk = list.slice(i, i + 3);
        await Promise.allSettled(chunk.map((t) => fetchClubDetailAndRoster(t.id, false)));
        done += chunk.length;
        $("btnLoadLeagueSquads").textContent = `Memuat ${Math.min(done, list.length)}/${list.length}...`;
      }
      await renderClubs();
      toast(`Selesai memuat ${done} skuad klub (${targetLeague}).`);
    } finally {
      batchLoading = false;
      $("btnLoadLeagueSquads").disabled = false;
      $("btnLoadLeagueSquads").textContent = "Muat Semua Skuad Liga Ini";
    }
  }

  async function populatePredictTeams() {
    if (!pyReady) return;
    const lg = $("predLeague").value || "ALL";
    const data = await callPy("py_get_teams", lg, "");
    const opts = (data.teams || []).map((t) => `<option value="${esc(t.id)}">${esc(t.name)} (${esc(t.abbr)})</option>`).join("");
    const prevH = $("predHome").value, prevA = $("predAway").value;
    $("predHome").innerHTML = opts;
    $("predAway").innerHTML = opts;
    if (prevH) $("predHome").value = prevH;
    if (prevA) $("predAway").value = prevA;
    if ($("predAway").selectedIndex === $("predHome").selectedIndex && $("predAway").options.length > 1) {
      $("predAway").selectedIndex = 1;
    }
  }

  function shiftDateDays(date, days) {
    const d = new Date(date);
    d.setDate(d.getDate() + days);
    return d;
  }

  const HISTORY_DB_NAME = "nexsport-espn-history";
  const HISTORY_DB_STORE = "datasets";
  function openHistoryDb() {
    return new Promise((resolve, reject) => {
      if (!window.indexedDB) return reject(new Error("IndexedDB tidak tersedia"));
      const req = indexedDB.open(HISTORY_DB_NAME, 1);
      req.onupgradeneeded = () => { if (!req.result.objectStoreNames.contains(HISTORY_DB_STORE)) req.result.createObjectStore(HISTORY_DB_STORE); };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error || new Error("Gagal membuka cache"));
    });
  }
  async function readHistoryCache() {
    const db = await openHistoryDb();
    return new Promise((resolve, reject) => {
      const req = db.transaction(HISTORY_DB_STORE, "readonly").objectStore(HISTORY_DB_STORE).get("completed-matches");
      req.onsuccess = () => { db.close(); resolve(req.result || null); };
      req.onerror = () => { db.close(); reject(req.error); };
    });
  }
  async function writeHistoryCache(json) {
    const db = await openHistoryDb();
    return new Promise((resolve, reject) => {
      const tx = db.transaction(HISTORY_DB_STORE, "readwrite");
      tx.objectStore(HISTORY_DB_STORE).put(json, "completed-matches");
      tx.oncomplete = () => { db.close(); resolve(true); };
      tx.onerror = () => { db.close(); reject(tx.error); };
    });
  }
  async function restoreHistoryCache() {
    try {
      const cached = await readHistoryCache();
      if (!cached) return 0;
      const result = await callPy("py_import_historical_matches", cached);
      return Number(result.loaded || 0);
    } catch (err) { console.warn("Cache historis belum tersedia:", err); return 0; }
  }
  async function persistHistoryCache() {
    try {
      const json = await callPy("py_export_historical_matches");
      await writeHistoryCache(json);
    } catch (err) { console.warn("Cache historis gagal disimpan:", err); }
  }
  function scheduleHistoryCacheSave() {
    // Simpan hasil ESPN terbaru secara berkala, bukan pada setiap polling 3 detik.
    if (historyPersistTimer) clearTimeout(historyPersistTimer);
    historyPersistTimer = setTimeout(async () => {
      if (historyPersistBusy || !pyReady) return;
      historyPersistBusy = true;
      try { await persistHistoryCache(); }
      finally { historyPersistBusy = false; }
    }, 12000);
  }

  async function loadEspnHistoricalData(forceAll = false) {
    if (!pyReady) throw new Error("Python engine belum siap.");
    const waitStarted = Date.now();
    while (syncing && Date.now() - waitStarted < 30000) await new Promise(r => setTimeout(r, 250));
    if (syncing) throw new Error("Sinkronisasi utama masih berjalan lebih dari 30 detik. Coba lagi sebentar.");
    if (historyLoading) {
      const waitHistory = Date.now();
      while (historyLoading && Date.now() - waitHistory < 120000) await new Promise(r => setTimeout(r, 300));
      if (historyLoading) throw new Error("Pemuatan historis sebelumnya belum selesai. Muat ulang halaman jika proses macet.");
      return;
    }
    historyLoading = true;
    const btn = $("btnLoadHistory"), status = $("historyStatus");
    if (btn) { btn.disabled = true; btn.textContent = "Memuat ESPN..."; }
    const selected = forceAll ? "ALL" : ($("predLeague").value || "ALL");
    const leagues = selected === "ALL" ? [...UI.leagues] : UI.leagues.filter(x => x.code === selected);
    const end = new Date();
    const start = shiftDateDays(end, -365);
    // ESPN Soccer Scoreboard menolak rentang YYYYMMDD-YYYYMMDD pada sejumlah liga.
    // Gunakan query tahun kalender (dates=YYYY) dengan limit tinggi, lalu trim lokal
    // ke rolling window 365 hari agar tidak ada rentang 35 hari yang semuanya HTTP 400.
    const years = [...new Set([start.getFullYear(), end.getFullYear()])];
    const tasks = [];
    for (const lg of leagues) for (const year of years) tasks.push({lg, year});
    let requests = 0, ingested = 0, failed = 0, cursor = 0;
    let stopHistoryWorkers = false;
    const total = tasks.length;
    try {
      if (!total) throw new Error("Daftar kompetisi ESPN belum tersedia.");
      if (status) status.textContent = `Menyiapkan ${total} permintaan arsip ESPN dari ${leagues.length} liga...`;
      const worker = async () => {
        while (!stopHistoryWorkers && cursor < tasks.length) {
          const task = tasks[cursor++];
          try {
            const url = `${ESPN_BASE}/${task.lg.slug}/scoreboard?dates=${task.year}&limit=500`;
            const raw = await fetchTextRetry(url, 18000, 2);
            const payload = JSON.parse(raw);
            if (!payload || !Array.isArray(payload.events)) throw new Error("Respons ESPN tidak memiliki daftar events.");
            const result = await callPy("py_ingest_espn_scoreboard", raw, task.lg.code);
            if (result && result.ok) ingested += Number(result.count || 0); else failed++;
          } catch (err) {
            failed++;
            console.warn("Data historis ESPN gagal:", task.lg.code, task.year, err);
          } finally {
            requests++;
            if (status) status.textContent = `Data historis ESPN: ${requests}/${total} permintaan · ${ingested} entri diterima · ${failed} gagal`;
          }
        }
      };
      const workers = Array.from({length: Math.min(3, total)}, worker);
      try {
        await withTimeout(Promise.all(workers), 240000, "Pemuatan historis melebihi 4 menit.");
      } catch (timeoutError) {
        stopHistoryWorkers = true;
        await Promise.allSettled(workers);
        failed += Math.max(0, total - requests);
        console.warn(timeoutError);
      }
      await callPy("py_trim_historical_matches", start.toISOString());
      await persistHistoryCache();
      const counts = await callPy("py_get_historical_match_stats", selected);
      if (status) status.textContent = `Selesai: ${counts.matches || 0} pertandingan selesai · ${counts.teams || 0} klub · ${failed} permintaan gagal dari ${total}.`;
      // Arsip historis hanya untuk hasil selesai. Ambil ulang scoreboard terkini
      // agar jadwal mendatang dan pertandingan live selalu dipulihkan ke dashboard.
      if (!syncing) await syncAll();
      await refreshCurrentView();
      toast(`Arsip ESPN: ${counts.matches || 0} pertandingan selesai berhasil disimpan. Jadwal diperbarui.`);
      if (!counts.matches && failed === total) throw new Error("Semua permintaan arsip ESPN gagal. Periksa koneksi atau endpoint ESPN.");
      return counts;
    } finally {
      historyLoading = false;
      if (btn) { btn.disabled = false; btn.textContent = "Muat Data Historis ESPN (12 Bulan)"; }
    }
  }

  async function runPrediction() {
    if (!pyReady) { toast("Python engine belum siap."); return; }
    const predictBtn = $("btnPredict");
    const resultBox = $("predictResult");
    if (predictBtn) { predictBtn.disabled = true; predictBtn.textContent = "Menyiapkan model OLS..."; }
    if (resultBox) resultBox.innerHTML = '<div class="empty-state">Menyiapkan data dan melatih model Linear Regression OLS...</div>';
    try {
      const waitStarted = Date.now();
      while ((syncing || historyLoading) && Date.now() - waitStarted < 45000) {
        if (resultBox) resultBox.innerHTML = '<div class="empty-state">Menunggu sinkronisasi ESPN selesai...</div>';
        await new Promise(resolve => setTimeout(resolve, 350));
      }
      if (syncing || historyLoading) throw new Error("Sinkronisasi data masih berjalan. Coba kembali setelah proses selesai.");
      let hist = await withTimeout(callPy("py_get_historical_match_stats", $("predLeague").value || "ALL"), 15000, "Pemeriksaan arsip terlalu lama.");
      if (!hist || Number(hist.matches || 0) < 12) {
        if (resultBox) resultBox.innerHTML = '<div class="empty-state">Arsip belum cukup. Mengambil data historis ESPN terlebih dahulu...</div>';
        if (predictBtn) predictBtn.textContent = "Memuat arsip ESPN...";
        await loadEspnHistoricalData(true);
        hist = await withTimeout(callPy("py_get_historical_match_stats", $("predLeague").value || "ALL"), 15000, "Pemeriksaan arsip terlalu lama.");
      }
      if (!hist || Number(hist.matches || 0) < 12) throw new Error(`Data historis belum cukup (${Number(hist && hist.matches || 0)} pertandingan). Muat arsip ESPN dan coba lagi.`);
      if (resultBox) resultBox.innerHTML = '<div class="empty-state">AI sedang menyusun proyeksi starting XI 4-3-3 dari database pemain klub. Tidak menunggu lineup resmi pertandingan...</div>';
      if (predictBtn) predictBtn.textContent = "AI menyusun skuad...";
      // Ambil master roster hanya bila cache belum tersedia; tidak meminta endpoint lineup resmi.
      await Promise.allSettled([
        loadPredictionRoster($("predHome").value, $("predLeague").value),
        loadPredictionRoster($("predAway").value, $("predLeague").value)
      ]);
      if (predictBtn) predictBtn.textContent = "Menghitung prediksi OLS + AI Squad...";
      const res = await withTimeout(callPy("py_predict_linear_regression", $("predHome").value, $("predAway").value, $("predLeague").value), 45000, "Perhitungan OLS melewati 45 detik. Dataset terlalu besar atau mesin Python tertahan; coba lagi.");
      if (!res || !res.ok) throw new Error((res && res.error) || "Model OLS tidak menghasilkan prediksi.");
      resultBox.innerHTML = `
        <div class="card">
          <div class="ah-scoreboard" style="margin-bottom:10px">
            <div class="ah-team">${clubLogoHtml(res.home.logo, res.home.abbr, 44)}<strong>${esc(res.home.name)}</strong><span class="mini-tag">xG: ${res.home.xG}</span></div>
            <div class="muted"><strong>LINEAR REGRESSION OLS</strong></div>
            <div class="ah-team">${clubLogoHtml(res.away.logo, res.away.abbr, 44)}<strong>${esc(res.away.name)}</strong><span class="mini-tag">xG: ${res.away.xG}</span></div>
          </div>
          <div class="prob-bar"><div class="prob-seg" style="width:${res.probHome}%;background:#dd0000">${res.probHome}%</div><div class="prob-seg" style="width:${res.probDraw}%;background:#52525b">${res.probDraw}%</div><div class="prob-seg" style="width:${res.probAway}%;background:#2563eb">${res.probAway}%</div></div>
          <div class="info-grid">
            <div class="info-tile"><small>BTTS (Kedua Tim Gol)</small><strong>${res.btts}%</strong></div>
            <div class="info-tile"><small>Over 2.5 Gol</small><strong>${res.over25}%</strong></div>
            <div class="info-tile"><small>Under 2.5 Gol</small><strong>${res.under25}%</strong></div>
            <div class="info-tile"><small>Clean Sheet Home / Away</small><strong>${res.homeCleanSheet}% / ${res.awayCleanSheet}%</strong></div>
            <div class="info-tile"><small>Total Gol Ekspektasi</small><strong>${res.expectedTotalGoals}</strong></div>
            <div class="info-tile"><small>Data Latih OLS</small><strong>${res.trainingMatches || 0} pertandingan</strong></div>
            <div class="info-tile"><small>Metode</small><strong>${esc(res.modelSource || "Linear Regression OLS")}</strong></div>
            <div class="info-tile"><small>Skor Paling Mungkin</small><strong>${(res.topScores || []).slice(0, 3).map(x => `${x.score} (${x.prob}%)`).join(", ")}</strong></div>
          </div>
          <section class="prediction-detail"><h3>Form 5 Pertandingan Terakhir</h3><div class="prediction-form-grid">
            ${[res.home,res.away].map(t => `<div class="prediction-form-card"><strong>${esc(t.name)}</strong><div class="form-summary">${esc(t.formSummary || "Data belum lengkap")} · GF ${t.avgGF} · GA ${t.avgGA} · Poin ${t.avgPoints}</div><ol>${(t.last5 || []).map(g => `<li><span>${esc(g.opponent)} (${g.homeAway === "home" ? "K" : "T"})</span><b>${g.result} ${g.score}</b></li>`).join("")}</ol></div>`).join("")}
          </div></section>
          <section class="prediction-detail"><h3>Proyeksi Skuad</h3><div class="prediction-form-grid">
            ${[res.home,res.away].map(t => `<div class="prediction-form-card"><strong>${esc(t.name)}</strong>${t.squadAvailable ? `<div class="mini-tag">AI XI ${esc(t.squadFormation || "4-3-3")} · Keyakinan ${esc(t.squadConfidence || "Rendah")}</div><ol>${(t.squadProjection || []).map(p => `<li><span>${esc(p.position || "POS")} · ${esc(p.name)}</span><b>#${esc(p.jersey || "—")}</b></li>`).join("")}</ol>${(t.squadBench || []).length ? `<details><summary>Kandidat cadangan (${t.squadBench.length})</summary><ol>${t.squadBench.map(p => `<li><span>${esc(p.position || "POS")} · ${esc(p.name)}</span><b>#${esc(p.jersey || "—")}</b></li>`).join("")}</ol></details>` : ""}<small>${esc(t.squadBasis || "Proyeksi AI dari database pemain klub")}. Bukan lineup resmi.</small>` : `<p class="muted">Pool pemain klub belum tersedia, sehingga AI tidak akan mengarang nama pemain.</p>`}</div>`).join("")}
          </div></section>
          <p class="muted prediction-note">Statistik peluang dan gol dihitung dari model OLS + distribusi Poisson. Statistik seperti penguasaan bola, tembakan, tendangan sudut, dan kartu tidak diprediksi karena tidak tersedia konsisten pada arsip pertandingan historis.</p>
        </div>`;
    } catch (err) {
      if (resultBox) resultBox.innerHTML = `<div class="empty-state">Prediksi belum selesai: ${esc(err.message || String(err))}</div>`;
    } finally {
      if (predictBtn) { predictBtn.disabled = false; predictBtn.textContent = "Simulasikan Pertandingan"; }
    }
  }

  async function refreshSelectedLiveSummary() {
    if (!pyReady || !UI.selectedEventId || UI.view !== "analysis" || liveSyncBusy || document.hidden) return;
    liveSyncBusy = true;
    try {
      const match = await getSelectedMatchRecord();
      if (!match) return;
      if (match.state === "pre") {
        await renderUpcomingLineupPrediction(activeAnalysisSummary);
        return;
      }
      if (match.state === "post") {
        if (matchClockState) { matchClockState.clockRunning = false; renderMatchClock(); }
        return;
      }
      if (match.state === "pre") return;
      // State "unknown" tidak boleh menghentikan polling; summary ESPN menjadi sumber status.

      const slug = slugForLeague(match.league);
      const raw = await fetchText(`${ESPN_BASE}/${slug}/summary?event=${encodeURIComponent(UI.selectedEventId)}`, 12000);
      const data = await callPy("py_ingest_espn_summary", raw, UI.selectedEventId, match.league);
      const clockMeta = extractClockMeta(raw);
      if (clockMeta && clockMeta.state === "post") {
        data.clockMeta = { ...(matchClockState || {}), ...clockMeta, clockRunning: false };
      } else if (clockMeta && clockMeta.clockSeconds !== null) {
        data.clockMeta = clockMeta;
      } else if (matchClockState) {
        data.clockMeta = { ...matchClockState };
        if (clockMeta && (clockMeta.state === "break" || clockMeta.clockRunning === false)) data.clockMeta.clockRunning = false;
        else if (clockMeta && clockMeta.state === "in") {
          data.clockMeta.clockRunning = true;
          data.clockMeta.clockUpdatedAt = Date.now();
        }
      } else if (clockMeta) data.clockMeta = clockMeta;
      if (data && data.ok) {
        activeAnalysisSummary = data;
        renderAnalysisHeader(data);
        if (UI.analysisSub === "timeline" || UI.analysisSub === "lineup" || UI.analysisSub === "stats") await renderAnalysisSub(data);
        else if (UI.analysisSub === "tracking") {
          UI.trackMinute = Math.min(data.maxMinute || 90, Math.max(1, UI.trackMinute));
          await updateTrackingFrame();
        }
        // Ticker tidak perlu dirender ulang setiap 3 detik; ini menghindari
        // antrean Pyodide dan pembangunan ulang DOM yang tidak terlihat.
        setSyncState("ok", "Live Sync aktif");
      }
    } catch (err) { console.warn("Live summary sync:", err); }
    finally { liveSyncBusy = false; }
  }

  async function refreshScoreboardsLive() {
    if (!pyReady || syncing || document.hidden || scoreboardSyncBusy) return;
    scoreboardSyncBusy = true;
    try {
      // Batasi koneksi paralel agar ponsel tidak dibebani 14 respons JSON sekaligus.
      // Worker pool tetap mengambil semua liga dalam satu siklus, tetapi maksimal 3 request aktif.
      const list = UI.leagues.slice();
      let cursor = 0;
      const worker = async () => {
        while (cursor < list.length) {
          const index = cursor++;
          const lg = list[index];
          try {
            const raw = await fetchText(`${ESPN_BASE}/${lg.slug}/scoreboard?limit=100`, 10000);
            await callPy("py_ingest_espn_scoreboard", raw, lg.code);
          } catch (err) {
            console.warn(`Scoreboard ${lg.code} gagal diperbarui:`, err);
          }
        }
      };
      await Promise.all(Array.from({ length: Math.min(3, list.length) }, () => worker()));
      // Simpan hasil selesai terbaru agar pertandingan mendatang masuk ke arsip lokal.
      if (list.length) scheduleHistoryCacheSave();
      await renderTicker();
      if (UI.view === "matches") await renderMatches();
    } catch (err) { console.warn("Live scoreboard sync:", err); }
    finally { scoreboardSyncBusy = false; }
  }

  function startLiveSync() {
    if (liveSyncTimer) clearInterval(liveSyncTimer);
    if (scoreboardSyncTimer) clearInterval(scoreboardSyncTimer);
    // Summary pertandingan yang sedang dibuka tetap 3 detik. Polling seluruh
    // liga dibuat 30 detik agar ponsel tidak terus-menerus sibuk memproses JSON.
    liveSyncTimer = setInterval(() => {
      if (!document.hidden && !syncing) refreshSelectedLiveSummary();
    }, 3000);
    scoreboardSyncTimer = setInterval(() => {
      if (!document.hidden && !syncing) refreshScoreboardsLive();
    }, 30000);
    // Jalankan segera, tidak menunggu interval pertama.
    refreshScoreboardsLive();
    refreshSelectedLiveSummary();
  }

  function bindEvents() {
    document.querySelectorAll(".nav-btn").forEach((b) => b.addEventListener("click", () => switchView(b.dataset.view)));
    $("btnMobileMenu")?.addEventListener("click", () => {
      const nav = $("mainDashboardNav");
      const btn = $("btnMobileMenu");
      const opened = nav.classList.toggle("mobile-open");
      btn.classList.toggle("is-open", opened);
      btn.setAttribute("aria-expanded", String(opened));
      btn.setAttribute("aria-label", opened ? "Tutup menu dashboard" : "Buka menu dashboard");
    });
    // Delegasi event: satu listener untuk seluruh kartu, bukan ratusan listener
    // baru setiap kali daftar pertandingan/klub/klasemen dirender ulang.
    $("matchesContainer")?.addEventListener("click", (e) => {
      const toggle = e.target.closest("#btnTogglePinned");
      if (toggle) { UI.showAllPinned = !UI.showAllPinned; renderMatches(); return; }
      const card = e.target.closest(".match-card");
      if (card) openMatchAnalysis(card.dataset.eid, card.dataset.lg);
    });
    $("standingsContainer")?.addEventListener("click", (e) => {
      const btn = e.target.closest(".club-link-btn");
      if (btn) openClubModal(btn.dataset.tid);
    });
    $("clubsGrid")?.addEventListener("click", (e) => {
      const btn = e.target.closest(".club-card");
      if (btn) openClubModal(btn.dataset.tid);
    });
    $("statusChips").querySelectorAll(".chip").forEach((b) => {
      b.addEventListener("click", () => {
        UI.status = b.dataset.status;
        $("statusChips").querySelectorAll(".chip").forEach((x) => x.classList.toggle("active", x === b));
        renderMatches();
      });
    });
    document.querySelectorAll(".sub-tab").forEach((b) => {
      b.addEventListener("click", () => { UI.analysisSub = b.dataset.sub; renderAnalysisSub(); });
    });
    const runGlobalSearch = () => {
      UI.search = $("globalSearch").value.trim();
      clearTimeout(searchRenderTimer);
      if (UI.view === "matches") renderMatches();
    };
    $("globalSearch").addEventListener("input", (e) => {
      UI.search = e.target.value;
      if (UI.view !== "matches") return;
      clearTimeout(searchRenderTimer);
      searchRenderTimer = setTimeout(() => renderMatches(), 180);
    });
    $("globalSearch").addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); runGlobalSearch(); }
    });
    $("btnGlobalSearch").addEventListener("click", runGlobalSearch);
    $("clubsLeagueFilter").addEventListener("change", (e) => { UI.clubsLeague = e.target.value; viewRenderCache.delete("clubs"); renderClubs(); });
    $("btnLoadLeagueSquads").addEventListener("click", loadAllSquadsForCurrentLeague);
    $("btnLoadClubCoaches").addEventListener("click", loadAllClubCoaches);
    $("predLeague").addEventListener("change", populatePredictTeams);
    $("btnPredict").addEventListener("click", runPrediction);
    $("btnLoadHistory").addEventListener("click", loadEspnHistoricalData);
    $("btnSync").addEventListener("click", () => { viewRenderCache.clear(); syncAll(); });
    $("btnRefreshStandings").addEventListener("click", refreshStandingsOnly);
    $("btnTheme").addEventListener("click", () => {
      const root = document.documentElement;
      root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
      try { localStorage.setItem("nexsport-theme", root.dataset.theme); } catch (_) {}
      $("btnTheme").textContent = root.dataset.theme === "light" ? "Mode Gelap" : "Mode Terang";
    });
    try {
      const savedTheme = localStorage.getItem("nexsport-theme");
      if (savedTheme === "light" || savedTheme === "dark") document.documentElement.dataset.theme = savedTheme;
      $("btnTheme").textContent = document.documentElement.dataset.theme === "light" ? "Mode Gelap" : "Mode Terang";
    } catch (_) {}
    $("btnExport").addEventListener("click", async () => {
      if (!pyReady) {
        toast("Python engine belum siap.");
        return;
      }
      try {
        const data = await callPy("py_export_state");
        const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = "nexsport-export.json";
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      } catch (err) {
        toast(`Gagal ekspor JSON: ${err.message}`);
      }
    });
    $("clubModalBackdrop").addEventListener("click", () => $("clubModal").classList.add("hidden"));
    $("clubModalClose").addEventListener("click", () => $("clubModal").classList.add("hidden"));
    window.addEventListener("resize", () => {
      if (UI.view === "analysis" && UI.analysisSub === "tracking" && UI.lastFrame) drawPitch(UI.lastFrame);
    });
  }

  async function boot() {
    const attemptId = ++bootAttemptId;

    if (!eventsBound) {
      bindEvents();
      if ($("btnBootRetry")) {
        $("btnBootRetry").addEventListener("click", () => {
          if (!pyReady) {
            pyodide = null;
            loadedScriptIndex = null;
          }
          boot();
        });
      }
      window.addEventListener("error", (ev) => {
        if (ev.target && ev.target !== window) return;
        const msg = ev.message || (ev.error && ev.error.message) || "Runtime error tidak diketahui";
        const overlayOpen = $("bootOverlay") && !$("bootOverlay").classList.contains("hidden");
        if (overlayOpen && !pyReady) {
          bootLog(`WINDOW ERROR: ${msg}`);
        }
      });
      window.addEventListener("unhandledrejection", (ev) => {
        const reason = ev.reason;
        const msg = (reason && reason.message) ? reason.message : String(reason || "Promise rejection");
        const overlayOpen = $("bootOverlay") && !$("bootOverlay").classList.contains("hidden");
        if (overlayOpen && !pyReady) {
          bootLog(`UNHANDLED: ${msg}`);
        }
      });
      eventsBound = true;
    }

    try {
      const ok = await initPyodideEngine(attemptId);
      if (!ok || attemptId !== bootAttemptId) return;

      const cachedHistoryCount = await restoreHistoryCache();
      await syncAll();
      startLiveSync();
      document.addEventListener("visibilitychange", () => {
        if (!document.hidden && pyReady) {
          if (historyPersistTimer) clearTimeout(historyPersistTimer);
          scheduleHistoryCacheSave();
        }
      });
      // Pengambilan pertama otomatis untuk seluruh liga; hasil pertandingan baru
      // dari polling ESPN juga disimpan ke IndexedDB secara berkala.
      let refreshHistory = cachedHistoryCount === 0;
      if (!refreshHistory) {
        try {
          const cached = await readHistoryCache();
          const savedAt = cached ? Date.parse(JSON.parse(cached).exportedAt || "") : 0;
          refreshHistory = !savedAt || (Date.now() - savedAt) > 7 * 24 * 60 * 60 * 1000;
        } catch (_) { refreshHistory = true; }
      }
      if (refreshHistory) loadEspnHistoricalData(true).catch((e) => console.warn("Auto-load historis ESPN:", e));
      if (standingsTimer) clearInterval(standingsTimer);
      standingsTimer = setInterval(() => {
        if (!document.hidden && !syncing) refreshStandingsOnly();
      }, 60 * 1000);
    } catch (e) {
      if (attemptId !== bootAttemptId) return;
      console.error("[NEXSPORT boot error]", e);
      showBootError(e && e.message ? e.message : String(e));
    }
  }

  boot();
})();
