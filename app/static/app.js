// BMS Notifier Frontend Application

let currentNotifications = [];
let catalogTheatres = [];
let catalogMoviesGrouped = { now_showing_at_theatre: [], upcoming_in_city: [] };
let appSettings = {};

// Helpers
function showToast(message, type = "info") {
  const container = document.getElementById("toast-container");
  const toast = document.createElement("div");
  toast.className = `toast ${type}`;
  toast.textContent = message;
  container.appendChild(toast);
  setTimeout(() => {
    toast.remove();
  }, 4000);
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
  if (!dateString) return "Never";
  const date = new Date(dateString);
  const now = new Date();
  const seconds = Math.floor((now - date) / 1000);

  if (seconds < 2) return "Just now";
  if (seconds < 60) return `${seconds}s ago`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.floor(hours / 24)}d ago`;
}

function setInlineStatus(elemId, text) {
  const el = document.getElementById(elemId);
  if (el) el.textContent = text || "";
}

function setInlineError(elemId, text) {
  const el = document.getElementById(elemId);
  if (el) {
    el.textContent = text || "";
    el.style.display = text ? "block" : "none";
  }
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

function formatMetaTime(isoStr) {
  if (!isoStr) return "";
  try {
    const d = new Date(isoStr);
    return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
  } catch (e) {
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
  const isMock = metadata.source === "mock_provider";
  if (isMock) {
    el.innerHTML = `<span style="color:#e11d48">Mock Data (${countText || ''})</span>`;
    const mb = document.getElementById("mock-banner");
    if (mb) mb.style.display = "block";
  } else {
    el.innerHTML = `<span title="Live from BookMyShow (${metadata.request_url || ''})">Live BMS (${countText || ''})${timeStr ? ', ' + timeStr : ''}</span>`;
  }
}

function showInlineErrorWithRetry(errorElemId, message, retryFnName, arg1, arg2) {
  const el = document.getElementById(errorElemId);
  if (!el) return;
  const args = arg2 !== undefined ? `'${arg1 || ''}', '${arg2 || ''}'` : `'${arg1 || ''}'`;
  el.innerHTML = `Could not load from BookMyShow: ${escapeHtml(message)}. <button type="button" class="btn-retry" onclick="${retryFnName}(${args})">Retry</button>`;
  el.style.display = "block";
}

// Global retry helper for movies
window.loadMoviesRetry = function(citySlug, theatreId) {
  loadMovies(citySlug, theatreId, true);
};
window.loadTheatresRetry = function(citySlug) {
  loadTheatres(citySlug, true);
};
window.loadCitiesRetry = function() {
  loadCities(true);
};

// 1. Initial Load & Settings
async function loadSystemStatus() {
  try {
    const res = await fetch("/api/settings");
    if (res.ok) {
      appSettings = await res.json();
      document.getElementById("interval-input").value = appSettings.default_interval_seconds;
      document.getElementById("default-interval-input").value = appSettings.default_interval_seconds;

      if (!appSettings.is_smtp_configured) {
        document.getElementById("smtp-banner").style.display = "flex";
      } else {
        document.getElementById("smtp-banner").style.display = "none";
      }

      if (appSettings.mock_bms) {
        document.getElementById("mock-banner").style.display = "block";
      }
    }

    const scrRes = await fetch("/api/system/scraper-status");
    if (scrRes.ok) {
      const scr = await scrRes.json();
      if (!scr.is_healthy) {
        document.getElementById("scraper-banner").style.display = "flex";
      } else {
        document.getElementById("scraper-banner").style.display = "none";
      }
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
    const url = `/api/catalog/cities?refresh=${forceRefresh ? 'true' : 'false'}&_t=${Date.now()}`;
    const res = await fetch(url, {
      cache: "no-store",
      headers: { "Pragma": "no-cache", "Cache-Control": "no-cache" }
    });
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
      if (c.is_top) {
        topGroup.appendChild(opt);
      } else {
        otherGroup.appendChild(opt);
      }
    });

    citySelect.appendChild(topGroup);
    citySelect.appendChild(otherGroup);

    updateDropdownMeta("city-meta", metadata, `${cities.length} cities`);
    setInlineError("city-error", "");

    // Pre-select default city
    const defCity = appSettings.default_city || "coimbatore";
    citySelect.value = defCity;
    if (!citySelect.value && cities.length > 0) {
      citySelect.selectedIndex = 1;
    }
    onCityChanged(citySelect.value);
  } catch (err) {
    console.error("Cities error:", err);
    updateDropdownMeta("city-meta", null, "");
    showInlineErrorWithRetry("city-error", err.message || "Failed to load cities", "loadCitiesRetry");
  }
}

// 3. City Changed Handler: Resets Theatre, Movie, Language, Format, Date
async function onCityChanged(citySlug) {
  if (!citySlug) {
    resetTheatreSelect();
    resetMovieSelect();
    resetLanguageSelect();
    resetFormatSelect();
    resetDateSelect();
    return;
  }

  // Reset all downstream dropdowns
  resetTheatreSelect();
  resetMovieSelect();
  resetLanguageSelect();
  resetFormatSelect();
  resetDateSelect();

  await loadTheatres(citySlug, true);
}

// 4. Load Theatres for City (Must never be empty for valid city)
async function loadTheatres(citySlug, forceRefresh = true) {
  const theatreSelect = document.getElementById("theatre-select");
  theatreSelect.disabled = true;
  theatreSelect.innerHTML = '<option value="">Loading theatres from BookMyShow...</option>';
  setInlineError("theatre-error", "");
  const metaEl = document.getElementById("theatre-meta");
  if (metaEl) metaEl.textContent = "Loading...";

  try {
    const url = `/api/catalog/theatres?city=${encodeURIComponent(citySlug)}&refresh=${forceRefresh ? 'true' : 'false'}&_t=${Date.now()}`;
    const res = await fetch(url, {
      cache: "no-store",
      headers: { "Pragma": "no-cache", "Cache-Control": "no-cache" }
    });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || `Server returned HTTP ${res.status}`);
    }
    const json = await res.json();
    catalogTheatres = json.data || [];
    const metadata = json.metadata;

    if (!catalogTheatres || catalogTheatres.length === 0) {
      throw new Error(`No theatres returned by BookMyShow for ${citySlug}`);
    }

    theatreSelect.innerHTML = '<option value="">Select Theatre</option>';
    catalogTheatres.forEach(t => {
      const opt = document.createElement("option");
      opt.value = t.id;
      opt.textContent = t.area ? `${t.name} (${t.area})` : t.name;
      theatreSelect.appendChild(opt);
    });

    theatreSelect.disabled = false;
    updateDropdownMeta("theatre-meta", metadata, `${catalogTheatres.length} venues`);
    setInlineError("theatre-error", "");

    // Auto-select first theatre for convenience
    if (catalogTheatres.length > 0) {
      theatreSelect.selectedIndex = 1;
      onTheatreChanged(theatreSelect.value);
    }
  } catch (err) {
    console.error("Theatres error:", err);
    updateDropdownMeta("theatre-meta", null, "");
    showInlineErrorWithRetry("theatre-error", err.message || "Failed to load theatres", "loadTheatresRetry", citySlug);
    theatreSelect.innerHTML = '<option value="">Failed to load theatres</option>';
  }
}

let currentMovieOptions = null;

// 5. Theatre Changed Handler: Resets Movie, Language, Format, Date
async function onTheatreChanged(theatreId) {
  const citySlug = document.getElementById("city-select").value;

  resetMovieSelect();
  resetLanguageSelect();
  resetFormatSelect();
  resetDateSelect();

  if (!theatreId) return;

  await loadMovies(citySlug, theatreId, true);
}

// 6. Load Movies for City & Theatre (Grouped: Now Showing at Theatre vs Upcoming in City)
// Each distinct movie title is displayed ONLY ONCE in the dropdown.
async function loadMovies(citySlug, theatreId, forceRefresh = true) {
  const movieSelect = document.getElementById("movie-select");
  movieSelect.disabled = true;
  movieSelect.innerHTML = '<option value="">Loading movies from BookMyShow...</option>';
  setInlineError("movie-error", "");
  const metaEl = document.getElementById("movie-meta");
  if (metaEl) metaEl.textContent = "Loading...";

  try {
    const url = `/api/catalog/movies?city=${encodeURIComponent(citySlug)}&theatre_id=${encodeURIComponent(theatreId)}&refresh=${forceRefresh ? 'true' : 'false'}&_t=${Date.now()}`;
    const res = await fetch(url, {
      cache: "no-store",
      headers: { "Pragma": "no-cache", "Cache-Control": "no-cache" }
    });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || `Server returned HTTP ${res.status}`);
    }
    const json = await res.json();
    catalogMoviesGrouped = json.data || { now_showing_at_theatre: [], upcoming_in_city: [] };
    const metadata = json.metadata;

    const nowShowing = catalogMoviesGrouped.now_showing_at_theatre || [];
    const upcoming = catalogMoviesGrouped.upcoming_in_city || [];

    if (nowShowing.length === 0 && upcoming.length === 0) {
      throw new Error("No movies found on BookMyShow for this theatre");
    }

    movieSelect.innerHTML = '<option value="">Select Movie</option>';

    // Group (a): Now showing at this theatre (each movie title listed only ONCE)
    if (nowShowing.length > 0) {
      const nowGroup = document.createElement("optgroup");
      nowGroup.label = "🎬 Now showing at this theatre";
      nowShowing.forEach(m => {
        const opt = document.createElement("option");
        opt.value = m.id;
        opt.textContent = m.name;
        opt.setAttribute("data-group", "now_showing");
        nowGroup.appendChild(opt);
      });
      movieSelect.appendChild(nowGroup);
    }

    // Group (b): Upcoming in this city (Booking not open yet)
    if (upcoming.length > 0) {
      const upGroup = document.createElement("optgroup");
      upGroup.label = "⏳ Upcoming in this city (Booking not open yet)";
      upcoming.forEach(m => {
        const opt = document.createElement("option");
        opt.value = m.id;
        opt.textContent = `${m.name} [Booking not open yet]`;
        opt.setAttribute("data-group", "upcoming");
        upGroup.appendChild(opt);
      });
      movieSelect.appendChild(upGroup);
    }

    movieSelect.disabled = false;
    const totalCount = nowShowing.length + upcoming.length;
    updateDropdownMeta("movie-meta", metadata, `${totalCount} movies`);
    setInlineError("movie-error", "");

    // Auto-select first movie if available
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
}

// 7. Movie Changed Handler: Finds Languages NEXT for this Movie
async function onMovieChanged(movieId) {
  const langSelect = document.getElementById("language-select");
  const city = document.getElementById("city-select").value;
  const theatreId = document.getElementById("theatre-select").value;

  resetLanguageSelect();
  resetFormatSelect();
  resetDateSelect();

  if (!movieId) return;

  langSelect.disabled = true;
  langSelect.innerHTML = '<option value="">Loading languages...</option>';
  const langMeta = document.getElementById("language-meta");
  if (langMeta) langMeta.textContent = "Loading...";

  try {
    const res = await fetch(`/api/catalog/movies/${encodeURIComponent(movieId)}/options?city=${encodeURIComponent(city)}&theatre_id=${encodeURIComponent(theatreId)}&_t=${Date.now()}`, {
      cache: "no-store",
      headers: { "Pragma": "no-cache", "Cache-Control": "no-cache" }
    });
    if (!res.ok) throw new Error("Failed to load movie options");
    const data = await res.json();
    currentMovieOptions = data;

    // Populate Languages dropdown
    langSelect.innerHTML = '<option value="">Select Language</option>';
    let languages = data.languages || [];
    if (languages.length === 0) {
      languages = ["Any Language"];
    }

    languages.forEach(l => {
      const opt = document.createElement("option");
      opt.value = l;
      opt.textContent = l;
      langSelect.appendChild(opt);
    });

    if (!languages.includes("Any Language")) {
      const optAny = document.createElement("option");
      optAny.value = "Any Language";
      optAny.textContent = "Any Language";
      langSelect.appendChild(optAny);
    }

    langSelect.disabled = false;
    if (langMeta) langMeta.textContent = `${languages.length} available`;

    // Cascade: Auto-select first language and load its formats NEXT
    if (langSelect.options.length > 1) {
      langSelect.selectedIndex = 1;
      await onLanguageChanged(langSelect.value);
    }
  } catch (err) {
    console.error("Movie options error:", err);
    if (langMeta) langMeta.textContent = "";
    setInlineError("language-error", "Failed loading languages: " + (err.message || ""));
  }
}

// 8. Language Changed Handler: Finds Formats NEXT for this Language
async function onLanguageChanged(selectedLanguage) {
  const formatSelect = document.getElementById("format-select");
  resetFormatSelect();
  resetDateSelect();

  if (!selectedLanguage || !currentMovieOptions) return;

  formatSelect.disabled = true;
  formatSelect.innerHTML = '<option value="">Loading formats...</option>';
  const fmtMeta = document.getElementById("format-meta");
  if (fmtMeta) fmtMeta.textContent = "Loading...";

  try {
    let formats = [];
    const fmtByLang = currentMovieOptions.formats_by_language || {};
    if (fmtByLang[selectedLanguage] && fmtByLang[selectedLanguage].length > 0) {
      formats = fmtByLang[selectedLanguage];
    } else {
      formats = currentMovieOptions.formats || [];
    }

    if (formats.length === 0) {
      formats = ["Any Format"];
    }

    formatSelect.innerHTML = '<option value="">Select Format</option>';
    formats.forEach(f => {
      const opt = document.createElement("option");
      opt.value = f;
      opt.textContent = f;
      formatSelect.appendChild(opt);
    });

    if (!formats.includes("Any Format")) {
      const optAny = document.createElement("option");
      optAny.value = "Any Format";
      optAny.textContent = "Any Format";
      formatSelect.appendChild(optAny);
    }

    formatSelect.disabled = false;
    if (fmtMeta) fmtMeta.textContent = `${formats.length} available`;

    // Cascade: Auto-select first format and load dates NEXT
    if (formatSelect.options.length > 1) {
      formatSelect.selectedIndex = 1;
      await onFormatChanged(formatSelect.value);
    }
  } catch (err) {
    console.error("Language change error:", err);
    if (fmtMeta) fmtMeta.textContent = "";
    setInlineError("format-error", "Failed loading formats");
  }
}

// 9. Format Changed Handler: Finds Dates NEXT
async function onFormatChanged(selectedFormat) {
  resetDateSelect();

  const citySlug = document.getElementById("city-select").value;
  const theatreId = document.getElementById("theatre-select").value;
  const movieId = document.getElementById("movie-select").value;

  if (!selectedFormat) return;

  await loadDates(citySlug, theatreId, movieId);
}

// 10. Load Dates (Guaranteed to succeed, up to 14 days)
async function loadDates(citySlug, theatreId, movieId) {
  const dateSelect = document.getElementById("date-select");
  dateSelect.disabled = true;
  dateSelect.innerHTML = '<option value="">Loading dates...</option>';
  setInlineError("date-error", "");
  const dateMeta = document.getElementById("date-meta");
  if (dateMeta) dateMeta.textContent = "Loading...";

  try {
    let url = `/api/catalog/dates?city=${encodeURIComponent(citySlug || '')}&_t=${Date.now()}`;
    if (theatreId) url += `&theatre_id=${encodeURIComponent(theatreId)}`;
    if (movieId) url += `&movie_id=${encodeURIComponent(movieId)}`;

    const res = await fetch(url, {
      cache: "no-store",
      headers: { "Pragma": "no-cache", "Cache-Control": "no-cache" }
    });
    if (!res.ok) throw new Error("Server returned HTTP " + res.status);
    const dates = await res.json();

    if (!dates || dates.length === 0) {
      throw new Error("No dates available");
    }

    dateSelect.innerHTML = '<option value="">Select Date</option>';
    dates.forEach(d => {
      const opt = document.createElement("option");
      opt.value = d.date;
      opt.textContent = d.label;
      dateSelect.appendChild(opt);
    });

    dateSelect.disabled = false;
    if (dateMeta) dateMeta.textContent = `${dates.length} days`;
    setInlineError("date-error", "");

    if (dateSelect.options.length > 1) {
      dateSelect.selectedIndex = 1;
    }
  } catch (err) {
    console.error("Dates error:", err);
    if (dateMeta) dateMeta.textContent = "";
    setInlineError("date-error", "Failed to load dates: " + (err.message || ""));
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
}

function resetLanguageSelect() {
  const s = document.getElementById("language-select");
  s.disabled = true;
  s.innerHTML = '<option value="">Select a movie first...</option>';
  const m = document.getElementById("language-meta");
  if (m) m.textContent = "";
  setInlineError("language-error", "");
}

function resetFormatSelect() {
  const s = document.getElementById("format-select");
  s.disabled = true;
  s.innerHTML = '<option value="">Select a movie first...</option>';
  const m = document.getElementById("format-meta");
  if (m) m.textContent = "";
  setInlineError("format-error", "");
}

function resetDateSelect() {
  const s = document.getElementById("date-select");
  s.disabled = true;
  s.innerHTML = '<option value="">Select date...</option>';
  const m = document.getElementById("date-meta");
  if (m) m.textContent = "";
  setInlineError("date-error", "");
}

// 9. Create Notification Submission
document.getElementById("create-form").addEventListener("submit", async (e) => {
  e.preventDefault();

  const city = document.getElementById("city-select").value;

  const theatreSelect = document.getElementById("theatre-select");
  const theatreId = theatreSelect.value;
  const theatreName = theatreSelect.options[theatreSelect.selectedIndex].text;

  const movieSelect = document.getElementById("movie-select");
  const movieId = movieSelect.value;
  const movieName = movieSelect.options[movieSelect.selectedIndex].text.replace(/\s*\[Booking not open yet\]\s*/, "").trim();

  const language = document.getElementById("language-select").value;
  const format = document.getElementById("format-select").value;
  const date = document.getElementById("date-select").value;
  const interval = parseInt(document.getElementById("interval-input").value, 10);
  const email = document.getElementById("email-input").value.trim();

  // Resolve specific format-matched event ID if available
  let targetMovieId = movieId;
  if (currentMovieOptions && currentMovieOptions.event_ids_by_option) {
    const optKey = `${language}:${format}`;
    if (currentMovieOptions.event_ids_by_option[optKey]) {
      targetMovieId = currentMovieOptions.event_ids_by_option[optKey];
    }
  }

  const submitBtn = document.getElementById("btn-submit-notif");
  submitBtn.disabled = true;
  submitBtn.textContent = "Creating watcher...";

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
      const errData = await res.json();
      throw new Error(errData.detail || "Failed to create notification");
    }

    showToast(`Watching for ${movieName} at ${theatreName}! Alert email sent when booking opens.`, "success");
    loadNotifications();
  } catch (err) {
    showToast(err.message, "error");
  } finally {
    submitBtn.disabled = false;
    submitBtn.textContent = "🔔 Start Watching This Movie";
  }
});

// 10. Load Notifications Table
async function loadNotifications() {
  const statusFilter = document.getElementById("status-filter").value;
  const tbody = document.getElementById("notifs-tbody");

  let url = `/api/notifications?_t=${Date.now()}`;
  if (statusFilter) url += `&status=${encodeURIComponent(statusFilter)}`;

  try {
    const res = await fetch(url, {
      cache: "no-store",
      headers: { "Pragma": "no-cache", "Cache-Control": "no-cache" }
    });
    if (!res.ok) throw new Error("Failed to load notifications");
    currentNotifications = await res.json();

    const activeCount = currentNotifications.filter(n => n.status === "active").length;
    document.getElementById("active-count-badge").textContent = `${activeCount} Active`;

    if (currentNotifications.length === 0) {
      tbody.innerHTML = `<tr><td colspan="10" class="empty-state">No notifications matching criteria. Create one above!</td></tr>`;
      return;
    }

    tbody.innerHTML = currentNotifications.map(n => {
      const badgeClass = `badge-${n.status.toLowerCase()}`;
      const checkedTimeStr = formatAsiaCalcuttaTime(n.last_checked_at, n.last_checked_ist);

      let resultHtml = "";
      if (n.is_checking) {
        resultHtml = `
          <div class="checking-container">
            <span class="loading-spinner"></span> Checking now...
          </div>
          ${n.last_result_text ? `<div style="font-size: 11px; color: var(--text-muted); margin-top: 3px;">${escapeHtml(n.last_result_text)}</div>` : ''}
        `;
      } else {
        resultHtml = `
          <div style="font-size: 12px; color: var(--text-main); font-weight: 500; max-width: 250px;">
            ${escapeHtml(n.last_result_text || 'Waiting for check...')}
          </div>
        `;
      }

      return `
        <tr data-id="${n.id}">
          <td><strong>${n.movie_name}</strong></td>
          <td><span style="font-weight: 500;">${n.language}</span> • <span style="color: var(--text-muted);">${n.format}</span></td>
          <td>${n.theatre_name}</td>
          <td><code>${n.date}</code></td>
          <td>${n.email}</td>
          <td>${n.interval_seconds}s</td>
          <td><span class="badge ${badgeClass}">${n.status}</span></td>
          <td class="check-time" title="Asia/Calcutta time (HH:mm:ss)">${checkedTimeStr}</td>
          <td>${resultHtml}</td>
          <td>
            <div style="display: flex; gap: 4px;">
              ${n.status === 'active' 
                ? `<button class="btn btn-secondary btn-sm" onclick="pauseNotif('${n.id}')" title="Pause">⏸️</button>` 
                : `<button class="btn btn-secondary btn-sm" onclick="resumeNotif('${n.id}')" title="Resume">▶️</button>`
              }
              <button class="btn btn-secondary btn-sm" onclick="openEditModal('${n.id}')" title="Edit">✏️</button>
              <button class="btn btn-secondary btn-sm" onclick="openEventsModal('${n.id}')" title="Logs">📜</button>
              <button class="btn btn-secondary btn-sm" onclick="deleteNotif('${n.id}')" title="Delete">🗑️</button>
            </div>
          </td>
        </tr>
      `;
    }).join("");
  } catch (err) {
    console.error("Notifications table error:", err);
  }
}

// 11. Actions: Pause, Resume, Delete
async function pauseNotif(id) {
  try {
    const res = await fetch(`/api/notifications/${id}/pause`, { method: "POST" });
    if (res.ok) {
      showToast("Notification paused", "info");
      loadNotifications();
    }
  } catch (err) {
    showToast("Error pausing notification", "error");
  }
}

async function resumeNotif(id) {
  try {
    const res = await fetch(`/api/notifications/${id}/resume`, { method: "POST" });
    if (res.ok) {
      showToast("Watching resumed", "success");
      loadNotifications();
    }
  } catch (err) {
    showToast("Error resuming notification", "error");
  }
}

async function deleteNotif(id) {
  if (!confirm("Are you sure you want to delete this notification?")) return;
  try {
    const res = await fetch(`/api/notifications/${id}`, { method: "DELETE" });
    if (res.ok) {
      showToast("Notification deleted", "info");
      loadNotifications();
    }
  } catch (err) {
    showToast("Error deleting notification", "error");
  }
}

// 12. Edit Modal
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
      body: JSON.stringify({
        email,
        interval_seconds: interval,
        reset_to_active: resetToActive
      })
    });
    if (!res.ok) throw new Error("Failed to update notification");

    showToast("Notification updated successfully", "success");
    document.getElementById("edit-modal").style.display = "none";
    loadNotifications();
  } catch (err) {
    showToast(err.message, "error");
  }
});

// 13. Events History Modal
async function openEventsModal(id) {
  const modal = document.getElementById("events-modal");
  const content = document.getElementById("events-content");
  modal.style.display = "flex";
  content.innerHTML = "Loading logs...";

  try {
    const res = await fetch(`/api/notifications/${id}/events`);
    if (!res.ok) throw new Error("Failed to load events");
    const events = await res.json();

    if (events.length === 0) {
      content.innerHTML = "No events logged yet.";
      return;
    }

    content.innerHTML = events.map(ev => `
      <div style="padding: 8px 0; border-bottom: 1px solid var(--border);">
        <div style="display: flex; justify-content: space-between; font-size: 11px; color: var(--text-muted);">
          <span style="font-weight: 700; text-transform: uppercase;">${ev.event_type}</span>
          <span>${new Date(ev.created_at).toLocaleTimeString()}</span>
        </div>
        <div style="margin-top: 2px;">${ev.message}</div>
      </div>
    `).join("");
  } catch (err) {
    content.innerHTML = "Error loading history logs.";
  }
}

document.getElementById("btn-close-events").addEventListener("click", () => {
  document.getElementById("events-modal").style.display = "none";
});

// 14. Settings Modal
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
      showToast("Global default interval updated!", "success");
      document.getElementById("settings-modal").style.display = "none";
      loadSystemStatus();
    }
  } catch (err) {
    showToast("Error updating settings", "error");
  }
});

document.getElementById("btn-send-test-email").addEventListener("click", async () => {
  const btn = document.getElementById("btn-send-test-email");
  const email = document.getElementById("test-email-input").value.trim();
  if (!email) {
    showToast("Please enter a recipient email address", "error");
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
    if (res.ok) {
      showToast(data.message, "success");
    } else {
      showToast(data.detail || "Failed to send test email", "error");
    }
  } catch (err) {
    showToast("Network error testing email", "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Send Test Email";
  }
});

// 15. Bulk actions: Pause All, Clear Triggered
document.getElementById("btn-pause-all").addEventListener("click", async () => {
  const activeNotifs = currentNotifications.filter(n => n.status === "active");
  for (const n of activeNotifs) {
    await fetch(`/api/notifications/${n.id}/pause`, { method: "POST" });
  }
  showToast("Paused all active notifications", "info");
  loadNotifications();
});

document.getElementById("btn-clear-triggered").addEventListener("click", async () => {
  const triggeredNotifs = currentNotifications.filter(n => n.status === "triggered");
  for (const n of triggeredNotifs) {
    await fetch(`/api/notifications/${n.id}`, { method: "DELETE" });
  }
  showToast("Cleared triggered notifications", "info");
  loadNotifications();
});

// Refresh Buttons
document.getElementById("btn-refresh-city")?.addEventListener("click", () => {
  loadCities(true);
});

document.getElementById("btn-refresh-theatre")?.addEventListener("click", () => {
  const city = document.getElementById("city-select").value;
  if (city) loadTheatres(city, true);
});

document.getElementById("btn-refresh-movie")?.addEventListener("click", () => {
  const city = document.getElementById("city-select").value;
  const theatreId = document.getElementById("theatre-select").value;
  if (city && theatreId) loadMovies(city, theatreId, true);
});

// Debug Modal
async function refreshDebugModalView() {
  const content = document.getElementById("debug-content");
  if (!content) return;
  content.textContent = "Fetching live BookMyShow source telemetry...";
  try {
    const res = await fetch("/api/debug/source");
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

document.getElementById("btn-refresh-debug-view")?.addEventListener("click", () => {
  refreshDebugModalView();
});

// Event Listeners for Dropdowns
document.getElementById("city-select").addEventListener("change", (e) => onCityChanged(e.target.value));
document.getElementById("theatre-select").addEventListener("change", (e) => onTheatreChanged(e.target.value));
document.getElementById("movie-select").addEventListener("change", (e) => onMovieChanged(e.target.value));
document.getElementById("language-select").addEventListener("change", (e) => onLanguageChanged(e.target.value));
document.getElementById("format-select").addEventListener("change", (e) => onFormatChanged(e.target.value));
document.getElementById("status-filter").addEventListener("change", () => loadNotifications());

// Live Relative Timestamps Update
setInterval(() => {
  document.querySelectorAll(".rel-time").forEach(el => {
    const ts = el.getAttribute("data-ts");
    el.textContent = timeAgo(ts);
  });
}, 1000);

// Polling for Notifications Table & Scraper Status (fast updates for checking state)
setInterval(() => {
  loadNotifications();
}, 1500);

// App Bootstrap
window.addEventListener("DOMContentLoaded", async () => {
  await loadSystemStatus();
  await loadCities();
  await loadNotifications();
});
