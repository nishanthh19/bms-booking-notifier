// BMS Radar — Modern Frontend Application

let currentNotifications = [];
let catalogTheatres = [];
let catalogMoviesGrouped = { now_showing_at_theatre: [], upcoming_in_city: [] };
let currentMovieOptions = null;
let selectedMovieObj = null;
let appSettings = {};
let activeDates = [];
let activeMovieRequestId = 0;
let isAuthenticated = false;
let pollTimer = null;
let serverSyncRemoteUrl = "";

// Helpers
function showToast(message, type = "info") {
  const container = document.getElementById("toast-container");
  const toast = document.createElement("div");
  toast.className = `toast ${type}`;
  toast.textContent = message;
  container.appendChild(toast);
  setTimeout(() => toast.remove(), 4000);
}

function escapeHtml(str) {
  if (!str) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function formatAsiaCalcuttaTime(dateString, istString) {
  if (istString) return istString;
  if (!dateString) return "Never";
  let s = String(dateString).trim();
  if (!s.endsWith("Z") && !s.includes("+") && !s.includes("-", 10)) {
    s += "Z";
  }
  const date = new Date(s);
  if (isNaN(date.getTime())) return "Never";
  return date.toLocaleTimeString("en-GB", {
    timeZone: "Asia/Kolkata",
    hour12: false,
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit"
  });
}

function timeAgo(dateString) {
  if (!dateString) return "";
  let s = String(dateString).trim();
  if (!s.endsWith("Z") && !s.includes("+") && !s.includes("-", 10)) s += "Z";
  const date = new Date(s);
  if (isNaN(date.getTime())) return "";
  const seconds = Math.max(0, Math.floor((Date.now() - date.getTime()) / 1000));
  if (seconds < 3) return "just now";
  if (seconds < 60) return `${seconds}s ago`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  return `${Math.floor(minutes / 60)}h ago`;
}

function setInlineError(elemId, text) {
  const el = document.getElementById(elemId);
  if (el) {
    el.textContent = text || "";
    el.style.display = text ? "block" : "none";
  }
}

function formatMetaTime(isoStr) {
  if (!isoStr) return "";
  try {
    return new Date(isoStr).toLocaleTimeString("en-GB", {
      timeZone: "Asia/Kolkata",
      hour12: false,
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit"
    });
  } catch {
    return "";
  }
}

function updateDropdownMeta(metaId, metadata, countText) {
  const el = document.getElementById(metaId);
  if (!el) return;
  if (!metadata) {
    el.textContent = countText || "";
    return;
  }
  const timeStr = formatMetaTime(metadata.fetched_at);
  if (metadata.source === "mock_provider") {
    el.innerHTML = `<span style="color:#e11d48">Mock (${countText || ""})</span>`;
    const mb = document.getElementById("mock-banner");
    if (mb) mb.style.display = "flex";
  } else if (metadata.source === "synced_cache") {
    el.innerHTML = `<span title="Synced from local BMS Radar (${escapeHtml(metadata.upstream_warning || "cloud cache")})">Synced Cache (${escapeHtml(countText || "")})${timeStr ? " • " + timeStr : ""}</span>`;
  } else if (metadata.source === "cached_fallback") {
    el.innerHTML = `<span title="Built-in BookMyShow city directory (${escapeHtml(metadata.upstream_warning || "fallback")})">Cities List (${escapeHtml(countText || "")})</span>`;
  } else {
    el.innerHTML = `<span title="Live from BookMyShow (${escapeHtml(metadata.request_url || "")})">Live BMS (${escapeHtml(countText || "")})${timeStr ? " • " + timeStr : ""}</span>`;
  }
}

function showInlineErrorWithRetry(errorElemId, message, retryFnName, arg1, arg2) {
  const el = document.getElementById(errorElemId);
  if (!el) return;
  const args = arg2 !== undefined ? `'${escapeHtml(arg1 || "")}', '${escapeHtml(arg2 || "")}'` : `'${escapeHtml(arg1 || "")}'`;
  el.innerHTML = `Could not load from BookMyShow: ${escapeHtml(message)}. <button type="button" class="btn-retry" onclick="${retryFnName}(${args})">Retry</button>`;
  el.style.display = "block";
}

window.loadMoviesRetry = function(citySlug, theatreId) {
  loadMovies(citySlug, theatreId, true);
};
window.loadTheatresRetry = function(citySlug) {
  loadTheatres(citySlug, true);
};
window.loadCitiesRetry = function() {
  loadCities(true);
};

// Live IST Clock in Header
function startIstClock() {
  const clockEl = document.getElementById("live-ist-clock");
  const update = () => {
    if (!clockEl) return;
    clockEl.textContent = new Date().toLocaleTimeString("en-GB", {
      timeZone: "Asia/Kolkata",
      hour12: false,
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit"
    });
  };
  update();
  setInterval(update, 1000);
}

// Stepper Progress & Live Watch Summary
function updateBuilderProgress() {
  const city = document.getElementById("city-select")?.value;
  const theatreSel = document.getElementById("theatre-select");
  const theatre = theatreSel?.value;
  const movieSel = document.getElementById("movie-select");
  const movie = movieSel?.value;
  const lang = document.getElementById("language-select")?.value;
  const fmt = document.getElementById("format-select")?.value;
  const dateVal = document.getElementById("date-select")?.value;
  const interval = document.getElementById("interval-input")?.value || "15";
  const email = document.getElementById("email-input")?.value?.trim();

  const step1Done = Boolean(city && theatre);
  const step2Done = Boolean(step1Done && movie);
  const step3Done = Boolean(step2Done && lang && fmt && dateVal);
  const step4Done = Boolean(step3Done && email);

  const steps = document.querySelectorAll("#builder-stepper .step-item");
  steps.forEach((el, idx) => {
    el.classList.remove("active", "done");
    const stepNum = idx + 1;
    if (stepNum === 1) el.classList.add(step1Done ? "done" : "active");
    if (stepNum === 2) el.classList.add(step2Done ? "done" : (step1Done ? "active" : "idle"));
    if (stepNum === 3) el.classList.add(step3Done ? "done" : (step2Done ? "active" : "idle"));
    if (stepNum === 4) el.classList.add(step4Done ? "done" : (step3Done ? "active" : "idle"));
  });

  const summaryEl = document.getElementById("watch-summary-text");
  if (!summaryEl) return;

  if (!movie || !theatre) {
    summaryEl.textContent = "Select a venue, movie, format, and show date to preview your ticket radar.";
    return;
  }

  const theatreText = theatreSel.options[theatreSel.selectedIndex]?.text || theatre;
  const movieText = selectedMovieObj?.name || (movieSel.options[movieSel.selectedIndex]?.text || "").replace(/\s*\[.*?\]\s*/, "").trim();
  const targetEmail = email || "your email";

  summaryEl.innerHTML = `Watching <strong>${escapeHtml(movieText)}</strong> (${escapeHtml(lang || "Any Language")} • ${escapeHtml(fmt || "Any Format")}) at <strong>${escapeHtml(theatreText)}</strong> on <strong>${escapeHtml(dateVal || "...")}</strong> — polling every <strong>${escapeHtml(interval)}s</strong> → <code>${escapeHtml(targetEmail)}</code>`;
}

// 1. Initial Load & Settings
async function loadSystemStatus() {
  try {
    const res = await fetch(`/api/settings?_t=${Date.now()}`, { cache: "no-store" });
    if (res.ok) {
      appSettings = await res.json();
      document.getElementById("interval-input").value = appSettings.default_interval_seconds;
      document.getElementById("default-interval-input").value = appSettings.default_interval_seconds;
      syncIntervalPresetButtons(appSettings.default_interval_seconds);

      document.getElementById("smtp-banner").style.display = appSettings.is_smtp_configured ? "none" : "flex";
      document.getElementById("mock-banner").style.display = appSettings.mock_bms ? "flex" : "none";

      const pill = document.getElementById("live-connection-pill");
      if (pill) {
        if (appSettings.mock_bms) {
          pill.className = "conn-pill conn-mock";
          pill.innerHTML = '<span class="pulse-dot"></span> Mock Mode';
        } else {
          pill.className = "conn-pill conn-live";
          pill.innerHTML = '<span class="pulse-dot"></span> Live BMS';
        }
      }
    }

    const scrRes = await fetch(`/api/system/scraper-status?_t=${Date.now()}`, { cache: "no-store" });
    if (scrRes.ok) {
      const scr = await scrRes.json();
      document.getElementById("scraper-banner").style.display = scr.is_healthy ? "none" : "flex";
    }
  } catch (err) {
    console.error("Error loading system status:", err);
  }
}

// 2. Load Cities
async function loadCities(forceRefresh = true) {
  const citySelect = document.getElementById("city-select");
  setInlineError("city-error", "");
  const metaEl = document.getElementById("city-meta");
  if (metaEl) metaEl.textContent = "Loading...";

  try {
    const url = `/api/catalog/cities?refresh=${forceRefresh ? "true" : "false"}&_t=${Date.now()}`;
    const res = await fetch(url, { cache: "no-store" });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || `Server returned HTTP ${res.status}`);
    }
    const json = await res.json();
    const cities = json.data || [];
    const metadata = json.metadata;

    citySelect.innerHTML = '<option value="">Select City</option>';
    const topGroup = document.createElement("optgroup");
    topGroup.label = "Popular Cities";
    const otherGroup = document.createElement("optgroup");
    otherGroup.label = "Other Cities";

    cities.forEach(c => {
      const opt = document.createElement("option");
      opt.value = c.slug;
      opt.textContent = c.name;
      if (c.is_top) topGroup.appendChild(opt);
      else otherGroup.appendChild(opt);
    });

    citySelect.appendChild(topGroup);
    citySelect.appendChild(otherGroup);

    updateDropdownMeta("city-meta", metadata, `${cities.length} cities`);
    setInlineError("city-error", "");

    const savedCity = localStorage.getItem("bms_last_city");
    const defCity = savedCity || appSettings.default_city || "coimbatore";
    citySelect.value = defCity;
    if (!citySelect.value && cities.length > 0) citySelect.selectedIndex = 1;
    await onCityChanged(citySelect.value);
  } catch (err) {
    console.error("Cities error:", err);
    updateDropdownMeta("city-meta", null, "");
    showInlineErrorWithRetry("city-error", err.message || "Failed to load cities", "loadCitiesRetry");
  }
}

// 3. City Changed Handler
async function onCityChanged(citySlug) {
  resetTheatreSelect();
  resetMovieSelect();
  resetLanguageSelect();
  resetFormatSelect();
  resetDateSelect();
  updateBuilderProgress();

  if (!citySlug) return;
  localStorage.setItem("bms_last_city", citySlug);
  await loadTheatres(citySlug, false);
}

// 4. Load Theatres for City
function renderTheatreOptions(filterText = "") {
  const theatreSelect = document.getElementById("theatre-select");
  const prevValue = theatreSelect.value;
  const q = filterText.trim().toLowerCase();

  const filtered = q
    ? catalogTheatres.filter(t => `${t.name} ${t.area || ""}`.toLowerCase().includes(q))
    : catalogTheatres;

  theatreSelect.innerHTML = '<option value="">Select Theatre</option>';
  filtered.forEach(t => {
    const opt = document.createElement("option");
    opt.value = t.id;
    opt.textContent = t.area ? `${t.name} (${t.area})` : t.name;
    theatreSelect.appendChild(opt);
  });

  if (filtered.length === 0) {
    theatreSelect.innerHTML = '<option value="">No matching theatres</option>';
    return false;
  }

  if (prevValue && filtered.some(t => t.id === prevValue)) {
    theatreSelect.value = prevValue;
    return false;
  }

  theatreSelect.selectedIndex = 1;
  return true;
}

async function loadTheatres(citySlug, forceRefresh = true) {
  const theatreSelect = document.getElementById("theatre-select");
  const filterInput = document.getElementById("theatre-filter-input");
  if (filterInput) filterInput.value = "";
  theatreSelect.disabled = true;
  theatreSelect.innerHTML = '<option value="">Loading live venues from BookMyShow...</option>';
  setInlineError("theatre-error", "");
  const metaEl = document.getElementById("theatre-meta");
  if (metaEl) metaEl.textContent = "Loading...";

  try {
    const url = `/api/catalog/theatres?city=${encodeURIComponent(citySlug)}&refresh=${forceRefresh ? "true" : "false"}&_t=${Date.now()}`;
    const res = await fetch(url, { cache: "no-store" });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || `Server returned HTTP ${res.status}`);
    }
    const json = await res.json();
    catalogTheatres = json.data || [];
    const metadata = json.metadata;

    if (!catalogTheatres.length) {
      throw new Error(`No theatres returned by BookMyShow for ${citySlug}`);
    }

    renderTheatreOptions("");
    theatreSelect.disabled = false;
    updateDropdownMeta("theatre-meta", metadata, `${catalogTheatres.length} venues`);
    setInlineError("theatre-error", "");

    if (theatreSelect.options.length > 1) {
      theatreSelect.selectedIndex = 1;
      await onTheatreChanged(theatreSelect.value);
    }
  } catch (err) {
    console.error("Theatres error:", err);
    updateDropdownMeta("theatre-meta", null, "");
    showInlineErrorWithRetry("theatre-error", err.message || "Failed to load theatres", "loadTheatresRetry", citySlug);
    theatreSelect.innerHTML = '<option value="">Failed to load theatres</option>';
  }
  updateBuilderProgress();
}

// 5. Theatre Changed Handler
async function onTheatreChanged(theatreId) {
  const citySlug = document.getElementById("city-select").value;
  resetMovieSelect();
  resetLanguageSelect();
  resetFormatSelect();
  resetDateSelect();
  updateBuilderProgress();

  if (!theatreId) return;
  await loadMovies(citySlug, theatreId, true);
}

// 6. Load Movies for City & Theatre
function renderMovieOptions(filterText = "") {
  const movieSelect = document.getElementById("movie-select");
  const prevValue = movieSelect.value;
  const q = filterText.trim().toLowerCase();

  const nowShowing = (catalogMoviesGrouped.now_showing_at_theatre || []).filter(m =>
    !q || m.name.toLowerCase().includes(q) || (m.genres || "").toLowerCase().includes(q)
  );
  const upcoming = (catalogMoviesGrouped.upcoming_in_city || []).filter(m =>
    !q || m.name.toLowerCase().includes(q) || (m.genres || "").toLowerCase().includes(q)
  );

  movieSelect.innerHTML = '<option value="">Select Movie</option>';

  if (nowShowing.length > 0) {
    const nowGroup = document.createElement("optgroup");
    nowGroup.label = `🎬 Now Showing at This Theatre (${nowShowing.length})`;
    nowShowing.forEach(m => {
      const opt = document.createElement("option");
      opt.value = m.id;
      opt.textContent = m.name;
      opt.setAttribute("data-group", "now_showing");
      nowGroup.appendChild(opt);
    });
    movieSelect.appendChild(nowGroup);
  }

  if (upcoming.length > 0) {
    const upGroup = document.createElement("optgroup");
    upGroup.label = `⏳ Upcoming / Advance in City (${upcoming.length})`;
    upcoming.forEach(m => {
      const opt = document.createElement("option");
      opt.value = m.id;
      const tagLabel = m.tag && m.tag.includes("theatre") ? "Not yet at theatre" : "Booking not open yet";
      opt.textContent = `${m.name} [${tagLabel}]`;
      opt.setAttribute("data-group", "upcoming");
      upGroup.appendChild(opt);
    });
    movieSelect.appendChild(upGroup);
  }

  if (nowShowing.length === 0 && upcoming.length === 0) {
    movieSelect.innerHTML = '<option value="">No matching movies</option>';
    return false;
  }

  if (prevValue && [...nowShowing, ...upcoming].some(m => m.id === prevValue)) {
    movieSelect.value = prevValue;
    return false;
  }

  movieSelect.selectedIndex = 1;
  return true;
}

function findMovieInCatalog(movieId) {
  if (!movieId) return null;
  const idUp = movieId.toUpperCase();
  for (const m of catalogMoviesGrouped.now_showing_at_theatre || []) {
    if (m.id.toUpperCase() === idUp || (m.event_ids || []).some(e => e.toUpperCase() === idUp)) {
      return { ...m, _group: "now_showing" };
    }
  }
  for (const m of catalogMoviesGrouped.upcoming_in_city || []) {
    if (m.id.toUpperCase() === idUp || (m.event_ids || []).some(e => e.toUpperCase() === idUp)) {
      return { ...m, _group: "upcoming" };
    }
  }
  return selectedMovieObj && selectedMovieObj.id.toUpperCase() === idUp ? selectedMovieObj : null;
}

async function loadMovies(citySlug, theatreId, forceRefresh = true) {
  const movieSelect = document.getElementById("movie-select");
  const filterInput = document.getElementById("movie-filter-input");
  if (filterInput) filterInput.value = "";
  movieSelect.disabled = true;
  movieSelect.innerHTML = '<option value="">Loading theatre &amp; upcoming movies...</option>';
  setInlineError("movie-error", "");
  const metaEl = document.getElementById("movie-meta");
  if (metaEl) metaEl.textContent = "Loading...";

  try {
    const url = `/api/catalog/movies?city=${encodeURIComponent(citySlug)}&theatre_id=${encodeURIComponent(theatreId)}&refresh=${forceRefresh ? "true" : "false"}&_t=${Date.now()}`;
    const res = await fetch(url, { cache: "no-store" });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || `Server returned HTTP ${res.status}`);
    }
    const json = await res.json();
    catalogMoviesGrouped = json.data || { now_showing_at_theatre: [], upcoming_in_city: [] };
    const metadata = json.metadata;

    const nowCount = (catalogMoviesGrouped.now_showing_at_theatre || []).length;
    const upCount = (catalogMoviesGrouped.upcoming_in_city || []).length;

    if (nowCount === 0 && upCount === 0) {
      throw new Error("No movies found on BookMyShow for this theatre");
    }

    renderMovieOptions("");
    movieSelect.disabled = false;
    updateDropdownMeta("movie-meta", metadata, `${nowCount} now • ${upCount} upcoming`);
    setInlineError("movie-error", "");

    if (movieSelect.options.length > 1) {
      movieSelect.selectedIndex = 1;
      await onMovieChanged(movieSelect.value);
    }
  } catch (err) {
    console.error("Movies error:", err);
    updateDropdownMeta("movie-meta", null, "");
    showInlineErrorWithRetry("movie-error", err.message || "Failed to load movies", "loadMoviesRetry", citySlug, theatreId);
    movieSelect.innerHTML = '<option value="">Failed to load movies</option>';
  }
  updateBuilderProgress();
}

// Spotlight Updater
function renderMovieSpotlight(movieObj, optionsData) {
  const card = document.getElementById("movie-spotlight");
  if (!card || !movieObj) {
    if (card) card.style.display = "none";
    return;
  }

  card.style.display = "flex";
  document.getElementById("spotlight-title").textContent = movieObj.name;

  const badge = document.getElementById("spotlight-status-pill");
  if (movieObj._group === "now_showing" || movieObj.status === "now_showing") {
    badge.className = "spotlight-badge now";
    badge.textContent = "Now Showing at Theatre";
  } else {
    badge.className = "spotlight-badge upcoming";
    badge.textContent = movieObj.tag || "Upcoming / Booking Not Open";
  }

  const poster = (optionsData && optionsData.poster) || movieObj.poster || "";
  const posterImg = document.getElementById("spotlight-poster");
  const posterFallback = document.getElementById("spotlight-poster-fallback");
  if (poster) {
    posterImg.src = poster;
    posterImg.style.display = "block";
    posterFallback.style.display = "none";
  } else {
    posterImg.style.display = "none";
    posterFallback.style.display = "flex";
  }

  const genres = (optionsData && optionsData.genres) || movieObj.genres || "";
  document.getElementById("spotlight-genres").textContent = genres;

  const releasePill = document.getElementById("spotlight-release-pill");
  const rd = optionsData && optionsData.release_date;
  if (rd) {
    releasePill.style.display = "inline-block";
    releasePill.textContent = `🗓️ Release Date: ${rd}`;
  } else {
    releasePill.style.display = "none";
  }

  const unpubPill = document.getElementById("spotlight-unpublished-pill");
  if (optionsData && optionsData.metadata_unpublished) {
    unpubPill.style.display = "inline-block";
  } else {
    unpubPill.style.display = "none";
  }
}

// Skeleton Render Helper
function renderChipSkeleton(containerId) {
  const container = document.getElementById(containerId);
  if (!container) return;
  container.innerHTML = `
    <div class="skeleton-row">
      <div class="skeleton-pill"></div>
      <div class="skeleton-pill"></div>
      <div class="skeleton-pill"></div>
    </div>
  `;
}

// 7. Movie Changed Handler -> Fetch Languages & Enriched Metadata
async function onMovieChanged(movieId) {
  const reqId = ++activeMovieRequestId;
  const langSelect = document.getElementById("language-select");
  const city = document.getElementById("city-select").value;
  const theatreId = document.getElementById("theatre-select").value;

  resetLanguageSelect();
  resetFormatSelect();
  resetDateSelect();
  updateBuilderProgress();

  if (!movieId) {
    renderMovieSpotlight(null, null);
    return;
  }

  selectedMovieObj = findMovieInCatalog(movieId) || { id: movieId, name: movieId, status: "upcoming" };
  renderMovieSpotlight(selectedMovieObj, null);

  langSelect.disabled = true;
  renderChipSkeleton("language-chips");
  renderChipSkeleton("format-chips");
  const langMeta = document.getElementById("language-meta");
  if (langMeta) langMeta.textContent = "Checking BMS metadata...";

  try {
    const res = await fetch(
      `/api/catalog/movies/${encodeURIComponent(movieId)}/options?city=${encodeURIComponent(city)}&theatre_id=${encodeURIComponent(theatreId)}&_t=${Date.now()}`,
      { cache: "no-store" }
    );
    if (reqId !== activeMovieRequestId) return; // Stale request guard
    if (!res.ok) throw new Error("Failed to load movie options");

    const data = await res.json();
    currentMovieOptions = data;
    renderMovieSpotlight(selectedMovieObj, data);

    let languages = (data.languages || []).filter(l => l && l !== "Not published yet");
    if (!languages.length) languages = ["Any Language"];
    if (!languages.includes("Any Language")) languages.push("Any Language");

    langSelect.innerHTML = '<option value="">Select Language</option>';
    languages.forEach(l => {
      const opt = document.createElement("option");
      opt.value = l;
      opt.textContent = l;
      langSelect.appendChild(opt);
    });
    langSelect.disabled = false;

    const realLangCount = languages.filter(l => l !== "Any Language").length;
    if (langMeta) {
      langMeta.textContent = realLangCount > 0 ? `${realLangCount} language(s)` : "All languages (Any)";
    }

    renderLanguageChips(languages);

    // Auto-select first option cleanly
    if (langSelect.options.length > 1) {
      langSelect.selectedIndex = 1;
      syncChipActive("language-chips", langSelect.value);
      await onLanguageChanged(langSelect.value);
    }
  } catch (err) {
    if (reqId !== activeMovieRequestId) return;
    console.error("Movie options error:", err);
    if (langMeta) langMeta.textContent = "";
    document.getElementById("language-chips").innerHTML = '<span class="chip-placeholder">Failed loading languages</span>';
    setInlineError("language-error", "Failed loading languages: " + (err.message || ""));
  }
  updateBuilderProgress();
}

function renderLanguageChips(languages) {
  const container = document.getElementById("language-chips");
  const langSelect = document.getElementById("language-select");
  if (!container) return;
  container.innerHTML = "";

  languages.forEach(l => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "choice-chip" + (l === "Any Language" ? " wildcard" : "");
    btn.dataset.value = l;
    btn.textContent = l === "Any Language" ? "✨ Any Language" : l;
    btn.addEventListener("click", async () => {
      langSelect.value = l;
      syncChipActive("language-chips", l);
      await onLanguageChanged(l);
    });
    container.appendChild(btn);
  });
}

function syncChipActive(containerId, activeValue) {
  const container = document.getElementById(containerId);
  if (!container) return;
  container.querySelectorAll(".choice-chip").forEach(btn => {
    btn.classList.toggle("active", btn.dataset.value === activeValue);
  });
}

// 8. Language Changed -> Formats Chips
async function onLanguageChanged(selectedLanguage) {
  const formatSelect = document.getElementById("format-select");
  resetFormatSelect();
  resetDateSelect();
  updateBuilderProgress();

  if (!selectedLanguage || !currentMovieOptions) return;

  const fmtMeta = document.getElementById("format-meta");
  if (fmtMeta) fmtMeta.textContent = "Loading...";

  let formats = [];
  const fmtByLang = currentMovieOptions.formats_by_language || {};
  if (fmtByLang[selectedLanguage] && fmtByLang[selectedLanguage].length > 0) {
    formats = fmtByLang[selectedLanguage];
  } else {
    formats = currentMovieOptions.formats || [];
  }

  formats = formats.filter(f => f && f !== "Not published yet");
  if (!formats.length) formats = ["Any Format"];
  if (!formats.includes("Any Format")) formats.push("Any Format");

  formatSelect.innerHTML = '<option value="">Select Format</option>';
  formats.forEach(f => {
    const opt = document.createElement("option");
    opt.value = f;
    opt.textContent = f;
    formatSelect.appendChild(opt);
  });
  formatSelect.disabled = false;

  const realFmtCount = formats.filter(f => f !== "Any Format").length;
  if (fmtMeta) {
    fmtMeta.textContent = realFmtCount > 0 ? `${realFmtCount} format(s)` : "All formats (Any)";
  }

  renderFormatChips(formats);

  if (formatSelect.options.length > 1) {
    formatSelect.selectedIndex = 1;
    syncChipActive("format-chips", formatSelect.value);
    await onFormatChanged(formatSelect.value);
  }
  updateBuilderProgress();
}

function renderFormatChips(formats) {
  const container = document.getElementById("format-chips");
  const formatSelect = document.getElementById("format-select");
  if (!container) return;
  container.innerHTML = "";

  formats.forEach(f => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "choice-chip" + (f === "Any Format" ? " wildcard" : "");
    btn.dataset.value = f;
    btn.textContent = f === "Any Format" ? "✨ Any Format" : f;
    btn.addEventListener("click", async () => {
      formatSelect.value = f;
      syncChipActive("format-chips", f);
      await onFormatChanged(f);
    });
    container.appendChild(btn);
  });
}

// 9. Format Changed -> Load Dates Strip
async function onFormatChanged(selectedFormat) {
  resetDateSelect();
  updateBuilderProgress();
  if (!selectedFormat) return;

  const citySlug = document.getElementById("city-select").value;
  const theatreId = document.getElementById("theatre-select").value;
  const movieId = document.getElementById("movie-select").value;
  await loadDates(citySlug, theatreId, movieId);
}

async function loadDates(citySlug, theatreId, movieId) {
  const dateSelect = document.getElementById("date-select");
  const dateStrip = document.getElementById("date-strip");
  const dateMeta = document.getElementById("date-meta");
  const jumpBtn = document.getElementById("btn-jump-release-date");
  const customDateInput = document.getElementById("custom-date-input");

  dateSelect.disabled = true;
  dateStrip.innerHTML = '<div class="skeleton-row"><div class="skeleton-pill"></div><div class="skeleton-pill"></div><div class="skeleton-pill"></div></div>';
  setInlineError("date-error", "");
  if (dateMeta) dateMeta.textContent = "Loading...";

  try {
    let url = `/api/catalog/dates?city=${encodeURIComponent(citySlug || "")}&_t=${Date.now()}`;
    if (theatreId) url += `&theatre_id=${encodeURIComponent(theatreId)}`;
    if (movieId) url += `&movie_id=${encodeURIComponent(movieId)}`;

    const res = await fetch(url, { cache: "no-store" });
    if (!res.ok) throw new Error("Server returned HTTP " + res.status);
    const dates = await res.json();
    if (!dates || !dates.length) throw new Error("No dates available");

    activeDates = dates;
    const releaseDate = currentMovieOptions?.release_date || null;

    dateSelect.innerHTML = '<option value="">Select Date</option>';
    dates.forEach(d => {
      const opt = document.createElement("option");
      opt.value = d.date;
      opt.textContent = d.label;
      dateSelect.appendChild(opt);
    });
    dateSelect.disabled = false;

    if (customDateInput) {
      customDateInput.min = dates[0].date;
    }

    renderDateStrip(dates, releaseDate);

    // Smart default date: if upcoming movie's release date is inside the 14-day window and >= today, preselect it!
    const releaseMatch = releaseDate ? dates.find(d => d.date === releaseDate) : null;
    if (releaseMatch && selectedMovieObj && selectedMovieObj.status === "upcoming") {
      selectDateValue(releaseMatch.date);
    } else if (dates.length > 0) {
      selectDateValue(dates[0].date);
    }

    // Show "Jump to Release Date" pill if releaseDate is in future beyond the 14 days
    if (jumpBtn) {
      if (releaseDate && releaseDate > dates[dates.length - 1].date) {
        jumpBtn.style.display = "inline-block";
        jumpBtn.textContent = `📅 Watch Release Date (${releaseDate})`;
        jumpBtn.onclick = () => selectDateValue(releaseDate);
      } else {
        jumpBtn.style.display = "none";
      }
    }

    if (dateMeta) dateMeta.textContent = `${dates.length} days + custom`;
    setInlineError("date-error", "");
  } catch (err) {
    console.error("Dates error:", err);
    if (dateMeta) dateMeta.textContent = "";
    dateStrip.innerHTML = '<span class="chip-placeholder">Failed loading dates</span>';
    setInlineError("date-error", "Failed to load dates: " + (err.message || ""));
  }
  updateBuilderProgress();
}

function renderDateStrip(dates, releaseDate) {
  const strip = document.getElementById("date-strip");
  if (!strip) return;
  strip.innerHTML = "";

  dates.forEach(d => {
    const parts = d.label.replace(",", "").split(/\s+/); // ["Wed", "02", "Dec"]
    const dow = parts[0] || "";
    const num = parts[1] || d.date.slice(8);
    const mon = parts[2] || "";
    const isRelease = releaseDate && d.date === releaseDate;

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "date-card" + (isRelease ? " release-day" : "");
    btn.dataset.date = d.date;
    btn.innerHTML = `
      <span class="d-dow">${escapeHtml(dow)}</span>
      <span class="d-num">${escapeHtml(num)}</span>
      <span class="d-mon">${escapeHtml(mon)}</span>
      ${isRelease ? '<span class="date-release-tag">Release</span>' : ""}
    `;
    btn.addEventListener("click", () => selectDateValue(d.date));
    strip.appendChild(btn);
  });
}

function selectDateValue(isoDate) {
  const dateSelect = document.getElementById("date-select");
  const customInput = document.getElementById("custom-date-input");
  if (!isoDate || !dateSelect) return;

  let hasOpt = Array.from(dateSelect.options).some(o => o.value === isoDate);
  if (!hasOpt) {
    const opt = document.createElement("option");
    opt.value = isoDate;
    opt.textContent = isoDate;
    dateSelect.appendChild(opt);
  }
  dateSelect.value = isoDate;
  if (customInput) customInput.value = isoDate;

  document.querySelectorAll("#date-strip .date-card").forEach(card => {
    card.classList.toggle("active", card.dataset.date === isoDate);
  });
  updateBuilderProgress();
}

// Global Movie Search Mode
function switchMovieMode(mode) {
  const browseTab = document.getElementById("tab-browse-movies");
  const searchTab = document.getElementById("tab-search-movies");
  const browsePane = document.getElementById("movie-browse-pane");
  const searchPane = document.getElementById("movie-search-pane");

  if (mode === "search") {
    browseTab.classList.remove("active");
    searchTab.classList.add("active");
    browsePane.style.display = "none";
    searchPane.style.display = "block";
    document.getElementById("bms-global-search-input")?.focus();
  } else {
    searchTab.classList.remove("active");
    browseTab.classList.add("active");
    searchPane.style.display = "none";
    browsePane.style.display = "block";
  }
}

async function runGlobalBmsSearch() {
  const city = document.getElementById("city-select").value;
  const query = document.getElementById("bms-global-search-input").value.trim();
  const grid = document.getElementById("bms-search-results");
  if (!query) {
    grid.innerHTML = '<div class="search-hint">Enter a movie title to search BookMyShow.</div>';
    return;
  }

  grid.innerHTML = '<div class="search-hint">🔎 Searching BookMyShow live catalog...</div>';
  try {
    const res = await fetch(`/api/catalog/search?city=${encodeURIComponent(city)}&q=${encodeURIComponent(query)}&_t=${Date.now()}`, { cache: "no-store" });
    if (!res.ok) throw new Error("Search failed");
    const json = await res.json();
    const hits = json.data || [];

    if (!hits.length) {
      grid.innerHTML = `<div class="search-hint">No movies found matching "${escapeHtml(query)}". Try a shorter keyword.</div>`;
      return;
    }

    grid.innerHTML = "";
    hits.forEach(hit => {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "search-card";
      card.innerHTML = `
        ${hit.poster ? `<img class="search-card-thumb" src="${escapeHtml(hit.poster)}" alt="">` : '<div class="search-card-thumb" style="display:flex;align-items:center;justify-content:center;">🎬</div>'}
        <div>
          <div class="search-card-title">${escapeHtml(hit.name)}</div>
          <div class="search-card-tag">${escapeHtml(hit.tag || hit.id)}</div>
        </div>
      `;
      card.addEventListener("click", async () => {
        grid.querySelectorAll(".search-card").forEach(c => c.classList.remove("selected"));
        card.classList.add("selected");

        // Sync hidden/browse select with chosen search movie so form submission uses it seamlessly
        const movieSelect = document.getElementById("movie-select");
        let existing = Array.from(movieSelect.options).find(o => o.value === hit.id);
        if (!existing) {
          existing = document.createElement("option");
          existing.value = hit.id;
          existing.textContent = hit.name;
          movieSelect.appendChild(existing);
        }
        movieSelect.disabled = false;
        movieSelect.value = hit.id;
        selectedMovieObj = { ...hit, _group: hit.status === "now_showing" ? "now_showing" : "upcoming" };
        await onMovieChanged(hit.id);
      });
      grid.appendChild(card);
    });
  } catch (err) {
    grid.innerHTML = `<div class="search-hint">Search failed: ${escapeHtml(err.message)}</div>`;
  }
}

// Helper Resets
function resetTheatreSelect() {
  const s = document.getElementById("theatre-select");
  s.disabled = true;
  s.innerHTML = '<option value="">Select a city first...</option>';
  const m = document.getElementById("theatre-meta");
  if (m) m.textContent = "";
  setInlineError("theatre-error", "");
}

function resetMovieSelect() {
  const s = document.getElementById("movie-select");
  s.disabled = true;
  s.innerHTML = '<option value="">Select a theatre first...</option>';
  const m = document.getElementById("movie-meta");
  if (m) m.textContent = "";
  setInlineError("movie-error", "");
  selectedMovieObj = null;
  currentMovieOptions = null;
  renderMovieSpotlight(null, null);
}

function resetLanguageSelect() {
  const s = document.getElementById("language-select");
  s.disabled = true;
  s.innerHTML = '<option value="">Select a movie first...</option>';
  const chips = document.getElementById("language-chips");
  if (chips) chips.innerHTML = '<span class="chip-placeholder">Select a movie first</span>';
  const m = document.getElementById("language-meta");
  if (m) m.textContent = "";
  setInlineError("language-error", "");
}

function resetFormatSelect() {
  const s = document.getElementById("format-select");
  s.disabled = true;
  s.innerHTML = '<option value="">Select a movie first...</option>';
  const chips = document.getElementById("format-chips");
  if (chips) chips.innerHTML = '<span class="chip-placeholder">Select a language first</span>';
  const m = document.getElementById("format-meta");
  if (m) m.textContent = "";
  setInlineError("format-error", "");
}

function resetDateSelect() {
  const s = document.getElementById("date-select");
  s.disabled = true;
  s.innerHTML = '<option value="">Select date...</option>';
  const strip = document.getElementById("date-strip");
  if (strip) strip.innerHTML = '<span class="chip-placeholder">Select format to load dates</span>';
  const jumpBtn = document.getElementById("btn-jump-release-date");
  if (jumpBtn) jumpBtn.style.display = "none";
  const m = document.getElementById("date-meta");
  if (m) m.textContent = "";
  setInlineError("date-error", "");
}

// Interval Presets
function syncIntervalPresetButtons(sec) {
  document.querySelectorAll("#interval-presets .preset-btn").forEach(btn => {
    btn.classList.toggle("active", String(btn.dataset.sec) === String(sec));
  });
}

// Create Notification Submission
document.getElementById("create-form").addEventListener("submit", async (e) => {
  e.preventDefault();

  const city = document.getElementById("city-select").value;
  const theatreSelect = document.getElementById("theatre-select");
  const theatreId = theatreSelect.value;
  const theatreName = theatreSelect.options[theatreSelect.selectedIndex]?.text || theatreId;

  const movieSelect = document.getElementById("movie-select");
  const movieId = movieSelect.value;
  const movieName = selectedMovieObj?.name || (movieSelect.options[movieSelect.selectedIndex]?.text || "").replace(/\s*\[.*?\]\s*/, "").trim();

  const language = document.getElementById("language-select").value || "Any Language";
  const format = document.getElementById("format-select").value || "Any Format";
  const date = document.getElementById("date-select").value;
  const interval = parseInt(document.getElementById("interval-input").value, 10);
  const email = document.getElementById("email-input").value.trim();

  if (!city || !theatreId || !movieId || !date || !email) {
    showToast("Please complete all selections before starting a watcher.", "error");
    return;
  }

  localStorage.setItem("bms_last_email", email);

  // Resolve exact format-matched event ID if available
  let targetMovieId = movieId;
  if (currentMovieOptions?.event_ids_by_option) {
    const optKey = `${language}:${format}`;
    if (currentMovieOptions.event_ids_by_option[optKey]) {
      targetMovieId = currentMovieOptions.event_ids_by_option[optKey];
    }
  }

  const submitBtn = document.getElementById("btn-submit-notif");
  submitBtn.disabled = true;
  submitBtn.textContent = "Activating Ticket Radar...";

  try {
    const res = await fetch("/api/notifications", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        city,
        theatre_id: theatreId,
        theatre_name: theatreName,
        movie_id: targetMovieId,
        movie_name: movieName,
        language,
        format,
        date,
        interval_seconds: interval,
        email
      })
    });

    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || "Failed to create notification");
    }

    showToast(`Ticket Radar active for ${movieName} at ${theatreName}!`, "success");
    await loadNotifications();
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    submitBtn.disabled = false;
    submitBtn.textContent = "🔔 Start Watching This Movie";
  }
});

// Load Notifications & Update KPI Strip
async function loadNotifications() {
  if (!isAuthenticated) return;
  const statusFilter = document.getElementById("status-filter").value;
  const searchQuery = (document.getElementById("notif-search-input")?.value || "").trim().toLowerCase();
  const tbody = document.getElementById("notifs-tbody");

  let url = `/api/notifications?_t=${Date.now()}`;
  try {
    const res = await fetch(url, { cache: "no-store" });
    if (res.status === 401) {
      showAuthScreen("Session expired. Please sign in again.");
      return;
    }
    if (!res.ok) throw new Error("Failed to load notifications");
    const allNotifs = await res.json();
    currentNotifications = allNotifs;

    // Update KPI cards across ALL notifications
    const activeCount = allNotifs.filter(n => n.status === "active").length;
    const triggeredCount = allNotifs.filter(n => n.status === "triggered").length;
    const pausedCount = allNotifs.filter(n => n.status === "paused").length;
    const totalChecks = allNotifs.reduce((acc, n) => acc + (n.check_count || 0), 0);

    document.getElementById("kpi-active").textContent = activeCount;
    document.getElementById("kpi-triggered").textContent = triggeredCount;
    document.getElementById("kpi-paused").textContent = pausedCount;
    document.getElementById("kpi-checks").textContent = totalChecks;
    document.getElementById("active-count-badge").textContent = `${activeCount} Active`;

    // Filter rows by status & search text
    const visible = allNotifs.filter(n => {
      if (statusFilter && n.status !== statusFilter) return false;
      if (searchQuery) {
        const hay = `${n.movie_name} ${n.theatre_name} ${n.city} ${n.email} ${n.language} ${n.format}`.toLowerCase();
        if (!hay.includes(searchQuery)) return false;
      }
      return true;
    });

    if (visible.length === 0) {
      tbody.innerHTML = `<tr><td colspan="10" class="empty-state">No watchers match this view. Create a Ticket Radar above!</td></tr>`;
      return;
    }

    tbody.innerHTML = visible.map(n => {
      const badgeClass = `badge-${n.status.toLowerCase()}`;
      const checkedTimeStr = formatAsiaCalcuttaTime(n.last_checked_at, n.last_checked_ist);
      const agoStr = n.last_checked_at ? timeAgo(n.last_checked_at) : "";

      let resultHtml = "";
      if (n.is_checking) {
        resultHtml = `
          <div class="checking-container">
            <span class="loading-spinner"></span> Checking BMS...
          </div>
          ${n.last_result_text ? `<div style="font-size: 11px; color: var(--text-muted); margin-top: 4px;">${escapeHtml(n.last_result_text)}</div>` : ""}
        `;
      } else {
        resultHtml = `
          <div style="font-size: 12px; color: var(--text-secondary); font-weight: 500; max-width: 260px;">
            ${escapeHtml(n.last_result_text || "Waiting for check...")}
          </div>
        `;
      }

      return `
        <tr data-id="${n.id}">
          <td>
            <div style="font-weight: 700; color: var(--text-main);">${escapeHtml(n.movie_name)}</div>
            <div style="font-size: 11px; color: var(--text-muted); text-transform: capitalize;">${escapeHtml(n.city)}</div>
          </td>
          <td>
            <span class="tag-chip">${escapeHtml(n.language)}</span>
            <span class="tag-chip">${escapeHtml(n.format)}</span>
          </td>
          <td style="max-width: 210px;">${escapeHtml(n.theatre_name)}</td>
          <td><code>${escapeHtml(n.date)}</code></td>
          <td style="font-size: 12px;">${escapeHtml(n.email)}</td>
          <td><span class="tag-chip">${n.interval_seconds}s</span></td>
          <td>
            <span class="badge ${badgeClass}">
              ${n.status === "active" ? '<span class="pulse-dot"></span>' : ""}${escapeHtml(n.status)}
            </span>
          </td>
          <td>
            <span class="check-time" title="Asia/Kolkata time (HH:mm:ss)">${escapeHtml(checkedTimeStr)}</span>
            ${agoStr ? `<span class="check-time-sub">${escapeHtml(agoStr)}</span>` : ""}
          </td>
          <td>${resultHtml}</td>
          <td>
            <div style="display: flex; gap: 4px;">
              <button class="btn btn-secondary btn-icon" onclick="checkNowNotif('${n.id}')" title="Check Now">⚡</button>
              ${n.status === "active"
                ? `<button class="btn btn-secondary btn-icon" onclick="pauseNotif('${n.id}')" title="Pause">⏸️</button>`
                : `<button class="btn btn-secondary btn-icon" onclick="resumeNotif('${n.id}')" title="Resume">▶️</button>`
              }
              <button class="btn btn-secondary btn-icon" onclick="openEditModal('${n.id}')" title="Edit">✏️</button>
              <button class="btn btn-secondary btn-icon" onclick="openEventsModal('${n.id}')" title="Activity Log">📜</button>
              <button class="btn btn-secondary btn-icon" onclick="deleteNotif('${n.id}')" title="Delete">🗑️</button>
            </div>
          </td>
        </tr>
      `;
    }).join("");
  } catch (err) {
    console.error("Notifications table error:", err);
  }
}

// Notification Actions
async function checkNowNotif(id) {
  showToast("Running live BookMyShow check...", "info");
  try {
    const res = await fetch(`/api/notifications/${id}/check-now`, { method: "POST" });
    if (!res.ok) throw new Error("Check failed");
    const updated = await res.json();
    showToast(updated.last_result_text || "Check complete", updated.status === "triggered" ? "success" : "info");
    await loadNotifications();
  } catch (err) {
    showToast("Error triggering immediate check", "error");
  }
}

async function pauseNotif(id) {
  try {
    const res = await fetch(`/api/notifications/${id}/pause`, { method: "POST" });
    if (res.ok) {
      showToast("Watcher paused", "info");
      loadNotifications();
    }
  } catch {
    showToast("Error pausing watcher", "error");
  }
}

async function resumeNotif(id) {
  try {
    const res = await fetch(`/api/notifications/${id}/resume`, { method: "POST" });
    if (res.ok) {
      showToast("Watcher resumed", "success");
      loadNotifications();
    }
  } catch {
    showToast("Error resuming watcher", "error");
  }
}

async function deleteNotif(id) {
  if (!confirm("Delete this ticket watcher?")) return;
  try {
    const res = await fetch(`/api/notifications/${id}`, { method: "DELETE" });
    if (res.ok) {
      showToast("Watcher deleted", "info");
      loadNotifications();
    }
  } catch {
    showToast("Error deleting watcher", "error");
  }
}

// Edit Modal
function openEditModal(id) {
  const notif = currentNotifications.find(n => n.id === id);
  if (!notif) return;
  document.getElementById("edit-notif-id").value = notif.id;
  document.getElementById("edit-email").value = notif.email;
  document.getElementById("edit-interval").value = notif.interval_seconds;
  document.getElementById("edit-reset-active").checked = notif.status !== "active";
  document.getElementById("edit-modal").style.display = "flex";
}

document.getElementById("btn-close-edit").addEventListener("click", () => {
  document.getElementById("edit-modal").style.display = "none";
});
document.getElementById("btn-cancel-edit").addEventListener("click", () => {
  document.getElementById("edit-modal").style.display = "none";
});

document.getElementById("edit-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const id = document.getElementById("edit-notif-id").value;
  const email = document.getElementById("edit-email").value.trim();
  const interval = parseInt(document.getElementById("edit-interval").value, 10);
  const resetToActive = document.getElementById("edit-reset-active").checked;

  try {
    const res = await fetch(`/api/notifications/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, interval_seconds: interval, reset_to_active: resetToActive })
    });
    if (!res.ok) throw new Error("Failed to update watcher");
    showToast("Watcher updated", "success");
    document.getElementById("edit-modal").style.display = "none";
    loadNotifications();
  } catch (err) {
    showToast(err.message, "error");
  }
});

// Events History Modal
async function openEventsModal(id) {
  const modal = document.getElementById("events-modal");
  const content = document.getElementById("events-content");
  modal.style.display = "flex";
  content.innerHTML = "Loading activity log...";

  try {
    const res = await fetch(`/api/notifications/${id}/events?_t=${Date.now()}`, { cache: "no-store" });
    if (!res.ok) throw new Error("Failed to load events");
    const events = await res.json();

    if (!events.length) {
      content.innerHTML = "No events logged yet.";
      return;
    }

    content.innerHTML = events.map(ev => `
      <div style="padding: 9px 0; border-bottom: 1px solid var(--border);">
        <div style="display: flex; justify-content: space-between; font-size: 11px; color: var(--text-muted);">
          <span style="font-weight: 700; text-transform: uppercase;">${escapeHtml(ev.event_type)}</span>
          <span>${escapeHtml(formatAsiaCalcuttaTime(ev.created_at))} IST</span>
        </div>
        <div style="margin-top: 3px;">${escapeHtml(ev.message)}</div>
      </div>
    `).join("");
  } catch {
    content.innerHTML = "Error loading activity logs.";
  }
}

document.getElementById("btn-close-events").addEventListener("click", () => {
  document.getElementById("events-modal").style.display = "none";
});

// Settings Modal
document.getElementById("btn-open-settings").addEventListener("click", () => {
  document.getElementById("settings-modal").style.display = "flex";
});
document.getElementById("btn-close-settings").addEventListener("click", () => {
  document.getElementById("settings-modal").style.display = "none";
});

document.getElementById("btn-save-settings").addEventListener("click", async () => {
  const interval = parseInt(document.getElementById("default-interval-input").value, 10);
  try {
    const res = await fetch("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ default_interval_seconds: interval })
    });
    if (res.ok) {
      showToast("Global default interval updated", "success");
      document.getElementById("settings-modal").style.display = "none";
      loadSystemStatus();
    }
  } catch {
    showToast("Error updating settings", "error");
  }
});

document.getElementById("btn-send-test-email").addEventListener("click", async () => {
  const btn = document.getElementById("btn-send-test-email");
  const email = document.getElementById("test-email-input").value.trim();
  if (!email) {
    showToast("Enter a recipient email address", "error");
    return;
  }
  btn.disabled = true;
  btn.textContent = "Sending...";
  try {
    const res = await fetch("/api/system/test-email", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ to: email })
    });
    const data = await res.json();
    showToast(res.ok ? data.message : (data.detail || "Failed to send test email"), res.ok ? "success" : "error");
  } catch {
    showToast("Network error testing email", "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Send Test Email";
  }
});

// Bulk Actions
document.getElementById("btn-pause-all").addEventListener("click", async () => {
  const activeNotifs = currentNotifications.filter(n => n.status === "active");
  for (const n of activeNotifs) {
    await fetch(`/api/notifications/${n.id}/pause`, { method: "POST" });
  }
  showToast("Paused all active watchers", "info");
  loadNotifications();
});

document.getElementById("btn-clear-triggered").addEventListener("click", async () => {
  const triggeredNotifs = currentNotifications.filter(n => n.status === "triggered");
  for (const n of triggeredNotifs) {
    await fetch(`/api/notifications/${n.id}`, { method: "DELETE" });
  }
  showToast("Cleared triggered watchers", "info");
  loadNotifications();
});

// Debug Telemetry Modal
async function refreshDebugModalView() {
  const content = document.getElementById("debug-content");
  if (!content) return;
  content.textContent = "Fetching live BookMyShow source telemetry...";
  try {
    const res = await fetch(`/api/debug/source?_t=${Date.now()}`, { cache: "no-store" });
    const data = await res.json();
    content.textContent = JSON.stringify(data, null, 2);
  } catch (err) {
    content.textContent = "Failed to load telemetry: " + err.message;
  }
}

document.getElementById("btn-open-debug")?.addEventListener("click", () => {
  document.getElementById("debug-modal").style.display = "flex";
  refreshDebugModalView();
});
document.getElementById("btn-close-debug")?.addEventListener("click", () => {
  document.getElementById("debug-modal").style.display = "none";
});
document.getElementById("btn-close-debug-footer")?.addEventListener("click", () => {
  document.getElementById("debug-modal").style.display = "none";
});
document.getElementById("btn-refresh-debug-view")?.addEventListener("click", refreshDebugModalView);

// Refresh Buttons
document.getElementById("btn-refresh-city")?.addEventListener("click", () => loadCities(true));
document.getElementById("btn-refresh-theatre")?.addEventListener("click", () => {
  const city = document.getElementById("city-select").value;
  if (city) loadTheatres(city, true);
});
document.getElementById("btn-refresh-movie")?.addEventListener("click", () => {
  const city = document.getElementById("city-select").value;
  const theatreId = document.getElementById("theatre-select").value;
  if (city && theatreId) loadMovies(city, theatreId, true);
});

// Filter & Interactive Bindings
document.getElementById("theatre-filter-input")?.addEventListener("input", async (e) => {
  const changed = renderTheatreOptions(e.target.value);
  if (changed) {
    const tid = document.getElementById("theatre-select").value;
    if (tid) await onTheatreChanged(tid);
  }
});

document.getElementById("movie-filter-input")?.addEventListener("input", async (e) => {
  const changed = renderMovieOptions(e.target.value);
  if (changed) {
    const mid = document.getElementById("movie-select").value;
    if (mid) await onMovieChanged(mid);
  }
});

document.getElementById("tab-browse-movies")?.addEventListener("click", () => switchMovieMode("browse"));
document.getElementById("tab-search-movies")?.addEventListener("click", () => switchMovieMode("search"));
document.getElementById("btn-bms-search")?.addEventListener("click", runGlobalBmsSearch);
document.getElementById("bms-global-search-input")?.addEventListener("keydown", (e) => {
  if (e.key === "Enter") {
    e.preventDefault();
    runGlobalBmsSearch();
  }
});

document.getElementById("custom-date-input")?.addEventListener("change", (e) => {
  if (e.target.value) selectDateValue(e.target.value);
});

document.querySelectorAll("#interval-presets .preset-btn").forEach(btn => {
  btn.addEventListener("click", () => {
    document.getElementById("interval-input").value = btn.dataset.sec;
    syncIntervalPresetButtons(btn.dataset.sec);
    updateBuilderProgress();
  });
});

document.getElementById("interval-input")?.addEventListener("input", (e) => {
  syncIntervalPresetButtons(e.target.value);
  updateBuilderProgress();
});

document.getElementById("email-input")?.addEventListener("input", updateBuilderProgress);

document.querySelectorAll("#status-tabs .status-tab").forEach(tab => {
  tab.addEventListener("click", () => {
    document.querySelectorAll("#status-tabs .status-tab").forEach(t => t.classList.remove("active"));
    tab.classList.add("active");
    document.getElementById("status-filter").value = tab.dataset.status;
    loadNotifications();
  });
});

document.getElementById("notif-search-input")?.addEventListener("input", loadNotifications);

// Dropdown Change Listeners
document.getElementById("city-select").addEventListener("change", (e) => onCityChanged(e.target.value));
document.getElementById("theatre-select").addEventListener("change", (e) => onTheatreChanged(e.target.value));
document.getElementById("movie-select").addEventListener("change", (e) => onMovieChanged(e.target.value));
document.getElementById("language-select").addEventListener("change", (e) => {
  syncChipActive("language-chips", e.target.value);
  onLanguageChanged(e.target.value);
});
document.getElementById("format-select").addEventListener("change", (e) => {
  syncChipActive("format-chips", e.target.value);
  onFormatChanged(e.target.value);
});
document.getElementById("date-select").addEventListener("change", (e) => selectDateValue(e.target.value));
document.getElementById("status-filter").addEventListener("change", loadNotifications);

// Close modals when clicking backdrop
document.querySelectorAll(".modal-overlay").forEach(overlay => {
  overlay.addEventListener("click", (e) => {
    if (e.target === overlay) overlay.style.display = "none";
  });
});

// Auth, Sync & Polling Helpers
function getDefaultSyncRemoteUrl() {
  const stored = (localStorage.getItem("bms_sync_remote_url") || "").trim();
  if (stored) return stored;
  if (serverSyncRemoteUrl) return serverSyncRemoteUrl;
  const host = window.location.hostname;
  if (host === "127.0.0.1" || host === "localhost") {
    return "https://bms-booking-notifier.onrender.com";
  }
  return "";
}

function startPolling() {
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = setInterval(loadNotifications, 1500);
}

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

function showAuthError(msg) {
  const errEl = document.getElementById("login-error");
  if (!errEl) return;
  errEl.textContent = msg || "";
  errEl.classList.toggle("hidden", !msg);
  errEl.style.display = msg ? "block" : "none";
}

function showAuthScreen(errorMsg = "") {
  isAuthenticated = false;
  stopPolling();
  const authEl = document.getElementById("auth-screen");
  const shellEl = document.getElementById("app-shell");
  if (authEl) {
    authEl.classList.remove("hidden");
    authEl.style.display = "flex";
  }
  if (shellEl) {
    shellEl.classList.add("hidden");
    shellEl.style.display = "none";
  }
  showAuthError(errorMsg);
}

function showAppShell(username, syncRemoteUrl = "") {
  isAuthenticated = true;
  if (syncRemoteUrl) {
    serverSyncRemoteUrl = syncRemoteUrl;
  }
  const authEl = document.getElementById("auth-screen");
  const shellEl = document.getElementById("app-shell");
  if (authEl) {
    authEl.classList.add("hidden");
    authEl.style.display = "none";
  }
  if (shellEl) {
    shellEl.classList.remove("hidden");
    shellEl.style.display = "";
  }
  const userLabel = document.getElementById("auth-user-label");
  if (userLabel) {
    userLabel.textContent = username || "nishanthh19";
  }
  const syncInput = document.getElementById("sync-remote-url-input");
  if (syncInput && !syncInput.value.trim()) {
    syncInput.value = getDefaultSyncRemoteUrl();
  }
  showAuthError("");
  startPolling();
}

async function bootAuthenticatedDashboard() {
  const savedEmail = localStorage.getItem("bms_last_email");
  const emailInput = document.getElementById("email-input");
  if (savedEmail && emailInput && !emailInput.value) {
    emailInput.value = savedEmail;
  }
  await loadSystemStatus();
  await loadCities();
  await loadNotifications();
  updateBuilderProgress();
}

async function checkAuthAndBoot() {
  try {
    const res = await fetch(`/api/auth/me?_t=${Date.now()}`, { cache: "no-store" });
    if (!res.ok) {
      showAuthScreen();
      return;
    }
    const data = await res.json();
    if (data.authenticated) {
      showAppShell(data.username, data.sync_remote_url || "");
      await bootAuthenticatedDashboard();
    } else {
      showAuthScreen();
    }
  } catch (err) {
    console.error("Auth check failed:", err);
    showAuthScreen();
  }
}

async function syncWithPeer() {
  const syncInput = document.getElementById("sync-remote-url-input");
  const remoteUrl = ((syncInput ? syncInput.value : "") || getDefaultSyncRemoteUrl()).trim();
  if (!remoteUrl) {
    await loadNotifications();
    showToast("Refreshed cloud database. Run your local BMS Radar app on PC to sync live BookMyShow catalog & local checks automatically.", "info");
    return;
  }
  localStorage.setItem("bms_sync_remote_url", remoteUrl);

  const quickBtn = document.getElementById("btn-quick-sync");
  const modalBtn = document.getElementById("btn-sync-now");
  [quickBtn, modalBtn].forEach(btn => {
    if (btn) btn.disabled = true;
  });

  try {
    const res = await fetch("/api/sync/now", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ remote_url: remoteUrl })
    });
    if (res.status === 401) {
      showAuthScreen("Session expired. Please sign in again.");
      return;
    }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || "Sync failed");
    }
    await loadNotifications();
    const rStats = data.remote_stats || {};
    const lStats = data.local_stats || {};
    const pushed = (rStats.inserted || 0) + (rStats.updated || 0);
    const pulled = (lStats.inserted || 0) + (lStats.updated || 0);
    showToast(`Synced with ${data.remote_url} (pushed ${pushed}, pulled ${pulled})`, "success");
  } catch (err) {
    showToast(err.message || "Sync failed", "error");
  } finally {
    [quickBtn, modalBtn].forEach(btn => {
      if (btn) btn.disabled = false;
    });
  }
}

document.getElementById("login-form")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const usernameEl = document.getElementById("login-username");
  const passwordEl = document.getElementById("login-password");
  const submitBtn = e.target.querySelector('button[type="submit"]');
  const username = (usernameEl?.value || "").trim();
  const password = passwordEl?.value || "";

  showAuthError("");
  if (submitBtn) submitBtn.disabled = true;

  try {
    const res = await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password })
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showAuthError(data.detail || "Invalid username or password");
      return;
    }
    if (passwordEl) passwordEl.value = "";
    showAppShell(data.username, data.sync_remote_url || "");
    showToast(`Signed in as ${data.username}`, "success");
    await bootAuthenticatedDashboard();
  } catch (err) {
    showAuthError("Unable to reach server. Please try again.");
  } finally {
    if (submitBtn) submitBtn.disabled = false;
  }
});

document.getElementById("btn-logout")?.addEventListener("click", async () => {
  try {
    await fetch("/api/auth/logout", { method: "POST" });
  } catch {
    // ignore network errors on logout
  }
  showAuthScreen();
  showToast("Signed out", "info");
});

document.getElementById("btn-quick-sync")?.addEventListener("click", syncWithPeer);
document.getElementById("btn-sync-now")?.addEventListener("click", syncWithPeer);
document.getElementById("sync-remote-url-input")?.addEventListener("change", (e) => {
  const val = (e.target.value || "").trim();
  if (val) {
    localStorage.setItem("bms_sync_remote_url", val);
  } else {
    localStorage.removeItem("bms_sync_remote_url");
  }
});

// App Bootstrap
window.addEventListener("DOMContentLoaded", async () => {
  startIstClock();
  await checkAuthAndBoot();
});
