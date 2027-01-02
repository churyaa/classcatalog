const state = {
  selectedTerm: "",
  options: null,
  controller: null,
  debounceTimer: null,
  courseLoadRevision: 0,
  page: 1,
  pageSize: 50,
  totalPages: 1,
  catalogStatus: null,
  profileController: null,
  profileDebounceTimer: null,
  completedCourseSuggestions: [],
  completedCourseSuggestionIndex: -1,
  adminSeatCourseSuggestions: [],
  adminSeatCourseSuggestionIndex: -1,
  adminProfessorSuggestions: [],
  adminProfessorSuggestionIndex: -1,
  adminProfessorRefreshPollTimer: null,
  adminHealth: null,
  adminEnabled: false,
  adminAuthenticated: false,
  seatPollTimer: null,
  seatPollInFlight: false,
  seatPollSeconds: 30,
  seatStaleAfterSeconds: 1800,
  seatRefreshStatus: null,
  seatTermFreshness: null,
  seatTermFreshnessNextAt: 0,
  serviceMessages: {},
  scheduleDrawerOpen: false,
  scheduleDetailKey: null,
  scheduleSelectedTerm: "",
  inboxDrawerOpen: false,
  announcements: [],
};

const themeCookieName = "classcatalog_theme";
const themeCookieMaxAgeSeconds = 60 * 60 * 24 * 365;
const legacyThemeStorageKey = "classcatalog_theme_v1";
const themeNames = {
  sdsu: "SDSU Light",
  "sdsu-dark": "SDSU Dark",
  "after-dark": "After Dark",
  "80s-after-dark": "80s after dark",
  aether: "aether",
  aurora: "aurora",
  "blue-dolphin": "blue dolphin",
  "blueberry-dark": "blueberry dark",
  bushido: "bushido",
  catppuccin: "catppuccin",
  "chaos-theory": "chaos theory",
  cyberspace: "cyberspace",
  dark: "dark",
  "dark-magic-girl": "dark magic girl",
  dots: "dots",
  dracula: "dracula",
  drowning: "drowning",
  "ez-mode": "ez mode",
  fire: "fire",
  fledgling: "fledgling",
  "future-funk": "future funk",
  hammerhead: "hammerhead",
  husqy: "husqy",
  "iceberg-dark": "iceberg dark",
  ishtar: "ishtar",
  joker: "joker",
  laser: "laser",
  luna: "luna",
  mashu: "mashu",
  "matcha-moccha": "matcha moccha",
  matrix: "matrix",
  metaverse: "metaverse",
  "miami-nights": "miami nights",
  mint: "mint",
  monokai: "monokai",
  mountain: "mountain",
  nautilus: "nautilus",
  nebula: "nebula",
  "night-runner": "night runner",
  "our-theme": "our theme",
  "passion-fruit": "passion fruit",
  "red-dragon": "red dragon",
  "red-samurai": "red samurai",
  "rgb": "rgb",
  "rose-pine": "rose pine",
  "rose-pine-moon": "rose pine moon",
  "ryujinscales": "ryujinscales",
  "sewing-tin": "sewing tin",
  "shadow": "shadow",
  "solarized-dark": "solarized dark",
  "sonokai": "sonokai",
  "superuser": "superuser",
  "trance": "trance",
  "tron-orange": "tron orange",
  "voc": "voc",
  "watermelon": "watermelon",
  "wavez": "wavez",
  "8008": "8008",
  "9009": "9009",
  "alduin": "alduin",
  "neon-sunset": "Neon Sunset",
};

function savedTheme() {
  const cookieTheme = readCookie(themeCookieName);
  if (cookieTheme) return cookieTheme;

  // One-time migration for browsers that saved a theme before cookie persistence.
  try {
    const legacyTheme = window.localStorage.getItem(legacyThemeStorageKey) || "";
    if (legacyTheme) {
      persistTheme(legacyTheme);
      window.localStorage.removeItem(legacyThemeStorageKey);
      return legacyTheme;
    }
  } catch {
    // Ignore unavailable legacy storage and fall back to the default theme.
  }
  return "sdsu";
}

function persistTheme(themeId) {
  writeCookie(themeCookieName, normalizeTheme(themeId), themeCookieMaxAgeSeconds);
  try {
    window.localStorage.removeItem(legacyThemeStorageKey);
  } catch {
    // Legacy storage cleanup is optional.
  }
}

let selectedThemeId = "sdsu";

function normalizeTheme(themeId) {
  return Object.hasOwn(themeNames, themeId) ? themeId : "sdsu";
}

function applyTheme(themeId) {
  document.documentElement.dataset.theme = normalizeTheme(themeId);
  window.ClassCatalogThemeFavicon?.sync();
  if (window.ClassCatalogBrand) window.ClassCatalogBrand.syncThemeAssets();
}

function syncThemePicker(themeId) {
  const selectedTheme = normalizeTheme(themeId);

  document.querySelectorAll("[data-theme-option]").forEach((button) => {
    button.setAttribute("aria-checked", String(button.dataset.themeOption === selectedTheme));
  });

  const toggle = document.querySelector("#theme-picker-toggle");
  if (toggle) {
    const name = themeNames[selectedTheme];
    toggle.setAttribute("aria-label", `Choose theme. Current theme: ${name}`);
    toggle.title = `Theme: ${name}`;
  }
}

function setTheme(themeId, { persist = true } = {}) {
  selectedThemeId = normalizeTheme(themeId);
  applyTheme(selectedThemeId);
  syncThemePicker(selectedThemeId);
  if (persist) persistTheme(selectedThemeId);
}

function previewTheme(themeId) {
  applyTheme(themeId);
}

function restoreSelectedTheme() {
  applyTheme(selectedThemeId);
}

function setupThemePicker() {
  const picker = document.querySelector("#theme-picker");
  const toggle = document.querySelector("#theme-picker-toggle");
  const panel = document.querySelector("#theme-picker-panel");
  if (!picker || !toggle || !panel) return;

  const closePicker = ({ focusToggle = false } = {}) => {
    restoreSelectedTheme();
    panel.hidden = true;
    toggle.setAttribute("aria-expanded", "false");
    if (focusToggle) toggle.focus();
  };

  const openPicker = () => {
    panel.hidden = false;
    toggle.setAttribute("aria-expanded", "true");
  };

  setTheme(savedTheme(), { persist: false });

  toggle.addEventListener("click", () => {
    if (panel.hidden) openPicker();
    else closePicker();
  });

  const themeOptions = panel.querySelector(".theme-options");
  panel.querySelectorAll("[data-theme-option]").forEach((button) => {
    button.addEventListener("pointerenter", () => {
      previewTheme(button.dataset.themeOption);
    });

    button.addEventListener("focus", () => {
      previewTheme(button.dataset.themeOption);
    });

    button.addEventListener("blur", restoreSelectedTheme);

    button.addEventListener("click", () => {
      setTheme(button.dataset.themeOption);
      closePicker({ focusToggle: true });
    });
  });

  if (themeOptions) {
    themeOptions.addEventListener("pointerleave", restoreSelectedTheme);
  }

  document.addEventListener("pointerdown", (event) => {
    if (panel.hidden || picker.contains(event.target)) return;
    closePicker();
  });

  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || panel.hidden) return;
    closePicker({ focusToggle: true });
  });
}

class ApiError extends Error {
  constructor(message, { status = 0, code = "request_failed", requestId = "" } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

function fallbackApiMessage(url) {
  const path = String(url || "").toLowerCase();
  if (path.includes("/api/seats") || path.includes("/api/admin/seats")) {
    return "Seat data is temporarily unavailable.";
  }
  if (path.includes("ratings") || path.includes("professor")) {
    return "Professor ratings could not be loaded.";
  }
  if (path.includes("/api/catalog") || path.includes("/api/profile")) {
    return "Catalog information is temporarily unavailable.";
  }
  if (path.includes("/api/classes")) {
    return "Class results are temporarily unavailable. Please try again.";
  }
  if (path.includes("/api/options")) {
    return "Class filters are temporarily unavailable. Please try again.";
  }
  if (path.includes("/api/admin")) {
    return "Admin data is temporarily unavailable.";
  }
  return "Something went wrong. Please try again.";
}

function safeErrorMessage(error, fallbackMessage = "Something went wrong. Please try again.") {
  return error instanceof ApiError ? error.message : fallbackMessage;
}

async function fetchJson(url, options = {}, { fallbackMessage = "", allowDetail = false } = {}) {
  const cleanFallback = fallbackMessage || fallbackApiMessage(url);
  let response;
  try {
    response = await fetch(url, options);
  } catch (error) {
    if (error?.name === "AbortError") throw error;
    throw new ApiError(cleanFallback);
  }

  let payload = null;
  try {
    payload = await response.json();
  } catch (_error) {
    if (response.ok) {
      throw new ApiError(cleanFallback, { status: response.status });
    }
  }

  if (!response.ok) {
    const apiError = payload?.error || {};
    const detailedMessage = allowDetail && typeof payload?.detail === "string" ? payload.detail : "";
    throw new ApiError(apiError.message || detailedMessage || cleanFallback, {
      status: response.status,
      code: apiError.code,
      requestId: apiError.request_id,
    });
  }
  return payload;
}

function renderServiceMessages() {
  const container = document.querySelector("#service-alerts");
  if (!container) return;
  const messages = [...new Set(Object.values(state.serviceMessages).filter(Boolean))];
  container.hidden = messages.length === 0;
  container.replaceChildren(...messages.map((message) => {
    const item = document.createElement("div");
    item.className = "service-alert";
    item.textContent = message;
    return item;
  }));
}

function setServiceMessage(key, message = "") {
  if (message) state.serviceMessages[key] = message;
  else delete state.serviceMessages[key];
  renderServiceMessages();
}

const labels = {
  major_prep: "Major preparation",
  major_course: "Major course",
  elective: "Major elective",
  letter: "Letter grade",
  credit_no_credit: "Credit / No Credit",
  letter_or_credit_no_credit: "Letter or Cr/NC",
  other: "Other",
  in_person: "In person",
  hybrid: "Hybrid",
  online_asynchronous: "Online (Asynchronous)",
  online_synchronous: "Online (Synchronous)",
  online_with_in_person_exams: "Online with in-person exams",
  open: "Open",
  waitlist: "Waitlist",
  closed: "Closed",
  unknown: "Unknown",
};

const dayLabels = { mon: "Mon", tue: "Tue", wed: "Wed", thu: "Thu", fri: "Fri", sat: "Sat", sun: "Sun" };

const fallbackClassifications = ["major_prep", "major_course", "elective"];
const majorProgramCookieName = "classcatalog_major_program";
const majorProgramCookieMaxAgeSeconds = 60 * 60 * 24 * 365;
const completedCoursesCookieName = "classcatalog_completed_courses";
const completedCoursesCookieMaxAgeSeconds = 60 * 60 * 24 * 365;
const hideCompletedCoursesCookieName = "classcatalog_hide_completed_courses";
const hideCompletedCoursesCookieMaxAgeSeconds = 60 * 60 * 24 * 365;
const favoritesStorageKey = "classcatalog_favorites_v1";
// CLASSCATALOG_VISIBILITY_OVERLAY_V1: fail closed for cached favorites until checked.
let hiddenFavoriteKeys = null;
async function refreshHiddenFavoriteVisibility() {
  try {
    const response = await fetchJson("/api/hidden-classes", { cache: "no-store" },
      { fallbackMessage: "Class visibility could not be verified.", allowDetail: false });
    const records = Array.isArray(response.hidden) ? response.hidden : [];
    hiddenFavoriteKeys = new Set(records.flatMap((record) => [
      String(record.key || ""),
      `${String(record.term || "")}::${String(record.class_number || "")}`,
    ]));
    updateFavoritesCount();
    if (window.location.hash === "#favorites") renderFavoritesPage();
  } catch (_error) {
    hiddenFavoriteKeys = null; // Do not display potentially removed cached records.
    updateFavoritesCount();
    if (window.location.hash === "#favorites") renderFavoritesPage();
  }
}

function isHiddenFavoriteSection(section) {
  if (!hiddenFavoriteKeys) return true;
  const schedules = [section.schedule_number,
    ...(section.linked_components || []).map((component) => component.schedule_number)];
  return schedules.some((number) =>
    hiddenFavoriteKeys.has(`${String(section.term_code || section.term || "")}::${number}`) ||
    hiddenFavoriteKeys.has(`${String(section.term || "")}::${number}`));
}

function readFavorites() {
  try {
    const parsed = JSON.parse(window.localStorage.getItem(favoritesStorageKey) || "{}");
    return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : {};
  } catch {
    return {};
  }
}

function writeFavorites(favorites) {
  try {
    window.localStorage.setItem(favoritesStorageKey, JSON.stringify(favorites));
  } catch {
    // Favorites are a convenience feature; browsing should keep working if storage is unavailable.
  }
  queueSavedSeatInterest();
}

function sectionFavoriteKey(section) {
  const schedules = [...new Set(
    ((section.linked_components || []).length > 1
      ? section.linked_components.map((component) => component.schedule_number)
      : [section.schedule_number])
      .map((value) => String(value || "").trim())
      .filter(Boolean),
  )].sort();
  return [String(section.term || "").trim(), normalizeCourseCode(section.course_code), schedules.join("+")].join("::");
}

function favoriteSections() {
  return Object.values(readFavorites()).filter((section) => section && section.course_code && section.schedule_number && isActiveCatalogTerm(section.term) && !isHiddenFavoriteSection(section));
}

function isFavorite(section) {
  return Boolean(readFavorites()[sectionFavoriteKey(section)]);
}

function updateFavoritesCount() {
  const count = favoriteSections().length;
  const badge = document.querySelector("#favorites-count");
  if (badge) badge.textContent = count.toLocaleString();
}

function setFavoriteButtonState(button, section) {
  if (!button) return;
  const active = isFavorite(section);
  button.classList.toggle("is-favorite", active);
  button.setAttribute("aria-pressed", String(active));
  button.setAttribute("aria-label", `${active ? "Remove" : "Add"} ${section.course_code} ${section.title} ${active ? "from" : "to"} favorites`);
}

function syncFavoriteButtons(section) {
  const key = sectionFavoriteKey(section);
  document.querySelectorAll(".course-favorite").forEach((button) => {
    if (button.dataset.favoriteKey === key) setFavoriteButtonState(button, section);
  });
}

function toggleFavorite(section) {
  const favorites = readFavorites();
  const key = sectionFavoriteKey(section);
  if (favorites[key]) delete favorites[key];
  else favorites[key] = section;
  writeFavorites(favorites);
  updateFavoritesCount();
  syncFavoriteButtons(section);
  if (window.location.hash === "#favorites") renderFavoritesPage();
}

function favoriteScheduleNumbers() {
  return [...new Set(favoriteSections().flatMap((section) => [
    section.schedule_number,
    ...(section.linked_components || []).map((component) => component.schedule_number),
  ]).map((value) => String(value || "").trim()).filter(Boolean))];
}

// Send term-qualified public seat requests. Class numbers recur each semester.
// Never ship favorites/schedule contents; only the requested physical keys.
function seatSectionKeysFor(sections) {
  const keys = sections.flatMap((section) => {
    const term = String(section?.term || "").trim();
    if (!term || term.includes("::")) return [];
    return [
      section.schedule_number,
      ...(Array.isArray(section.linked_components) ? section.linked_components : [])
        .map((component) => component.schedule_number),
    ].map((number) => String(number || "").trim())
      .filter((number) => /^\d{1,12}$/.test(number))
      .map((number) => `${term}::${number}`);
  });
  return [...new Set(keys)].slice(0, 250);
}

// CLASSCATALOG_SEAT_FRESHNESS_ARCH_V1: only known class numbers leave
// this browser; favorite/schedule contents remain localStorage-only.
let savedSeatInterestTimer = null;
let savedSeatInterestLastAt = 0;
let savedSeatInterestLastKey = "";
let savedSeatInterestPending = false;

function savedSeatSectionKeys() {
  const preferred = String(state.seatRefreshStatus?.preferred_term || state.selectedTerm || "");
  const sections = [...favoriteSections(), ...Object.values(readSchedule()).filter((section) => section && isActiveCatalogTerm(section.term))];
  sections.sort((left, right) =>
    Number(String(right.term) === preferred) - Number(String(left.term) === preferred));
  const keys = sections.flatMap((section) => [
    section.schedule_number,
    ...(section.linked_components || []).map((item) => item.schedule_number),
  ].map((value) => `${String(section.term || "").trim()}::${String(value || "").trim()}`));
  return [...new Set(keys.filter((value) => /^.+::\d{1,12}$/.test(value)))].slice(0, 250);
}
function queueSavedSeatInterest() {
  window.clearTimeout(savedSeatInterestTimer);
  savedSeatInterestTimer = window.setTimeout(() => { void sendSavedSeatInterest(); }, 800);
}

async function sendSavedSeatInterest() {
  if (document.visibilityState === "hidden" || savedSeatInterestPending) return;
  const sectionKeys = savedSeatSectionKeys();
  if (!sectionKeys.length) return;
  const fingerprint = sectionKeys.slice().sort().join(",");
  const now = Date.now();
  if (fingerprint === savedSeatInterestLastKey && now - savedSeatInterestLastAt < 60000) return;
  savedSeatInterestLastKey = fingerprint;
  savedSeatInterestLastAt = now;
  savedSeatInterestPending = true;
  try {
    await fetchJson("/api/seats/interest", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kind: "saved", schedule_numbers: [], section_keys: sectionKeys }),
    });
  } catch (_error) {
    // Seat-refresh interest is best-effort; favorites and schedules remain usable.
  } finally {
    savedSeatInterestPending = false;
  }
}

function seatRecordKey(section) {
  return `${String(section?.term || "").trim()}::${String(section?.schedule_number || "").trim()}`;
}

function applySeatRecord(target, record) {
  if (!target || !record) return target;
  return {
    ...target,
    seat_status: record.seat_status ?? target.seat_status,
    seats_available: record.seats_available ?? target.seats_available,
    seat_capacity: record.seat_capacity ?? target.seat_capacity,
    seats_enrolled: record.seats_enrolled ?? target.seats_enrolled,
    waitlist_available: record.waitlist_available ?? target.waitlist_available,
    waitlist_capacity: record.waitlist_capacity ?? target.waitlist_capacity,
    waitlist_total: record.waitlist_total ?? target.waitlist_total,
    instructor: record.instructor ?? target.instructor,
    seat_updated_at: record.updated_at ?? target.seat_updated_at,
  };
}

function applySeatRecordsToFavorite(section, records) {
  const primary = applySeatRecord(section, records[seatRecordKey(section)]);
  const linked = (section.linked_components || []).map((component) =>
    applySeatRecord(component, records[seatRecordKey({ ...component, term: section.term })])
  );
  return { ...primary, linked_components: linked };
}

const inboxReadStorageKey = "classcatalog_inbox_read_v1";

function readInboxReadIds() {
  try {
    const parsed = JSON.parse(window.localStorage.getItem(inboxReadStorageKey) || "[]");
    return new Set(Array.isArray(parsed) ? parsed.map(String) : []);
  } catch {
    return new Set();
  }
}

function writeInboxReadIds(ids) {
  try {
    window.localStorage.setItem(inboxReadStorageKey, JSON.stringify([...ids]));
  } catch {
    // Inbox read state is only a browser convenience.
  }
}

function announcementAge(value) {
  const timestamp = Date.parse(value || "");
  if (!Number.isFinite(timestamp)) return "";
  const seconds = Math.max(0, Math.round((Date.now() - timestamp) / 1000));
  if (seconds < 60) return "just now";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} hr ago`;
  const days = Math.floor(hours / 24);
  if (days < 30) return `${days} day${days === 1 ? "" : "s"} ago`;
  const months = Math.floor(days / 30);
  return `${months} month${months === 1 ? "" : "s"} ago`;
}

function unreadAnnouncementCount() {
  const read = readInboxReadIds();
  return state.announcements.filter((item) => item?.id && !read.has(String(item.id))).length;
}

function updateInboxCount() {
  const count = document.querySelector("#inbox-count");
  if (!count) return;
  count.textContent = String(unreadAnnouncementCount());
}

function renderInboxDrawer() {
  const list = document.querySelector("#inbox-message-list");
  const empty = document.querySelector("#inbox-empty");
  const subtitle = document.querySelector("#inbox-subtitle");
  if (!list || !empty) return;

  list.replaceChildren();
  const messages = Array.isArray(state.announcements) ? state.announcements : [];
  empty.hidden = messages.length > 0;
  if (subtitle) subtitle.textContent = `${messages.length} message${messages.length === 1 ? "" : "s"}`;

  messages.forEach((item) => {
    const article = document.createElement("article");
    article.className = "inbox-message";

    const meta = document.createElement("p");
    meta.className = "inbox-message-age";
    meta.textContent = announcementAge(item.created_at);

    const title = document.createElement("h3");
    title.textContent = item.title || "Announcement";

    const body = document.createElement("p");
    body.className = "inbox-message-body";
    body.textContent = item.message || "";

    article.append(meta, title, body);
    list.appendChild(article);
  });
}

function markCurrentAnnouncementsRead() {
  const read = readInboxReadIds();
  state.announcements.forEach((item) => {
    if (item?.id) read.add(String(item.id));
  });
  writeInboxReadIds(read);
  updateInboxCount();
}

async function loadAnnouncements() {
  try {
    const payload = await fetchJson("/api/announcements", { cache: "no-store" });
    state.announcements = Array.isArray(payload.messages) ? payload.messages : [];
    updateInboxCount();
    renderAdminAnnouncementHistory();
    if (state.inboxDrawerOpen) renderInboxDrawer();
  } catch {
    // Announcements should never interfere with class browsing.
  }
}

function openInboxDrawer() {
  const drawer = document.querySelector("#inbox-drawer");
  const nav = document.querySelector("#inbox-nav");
  if (!drawer) return;
  if (state.scheduleDrawerOpen) closeScheduleDrawer();
  state.inboxDrawerOpen = true;
  drawer.inert = false;
  drawer.classList.add("is-open");
  drawer.setAttribute("aria-hidden", "false");
  nav?.setAttribute("aria-expanded", "true");
  renderInboxDrawer();
  markCurrentAnnouncementsRead();
}

function closeInboxDrawer({ focusToggle = false } = {}) {
  const drawer = document.querySelector("#inbox-drawer");
  const nav = document.querySelector("#inbox-nav");
  state.inboxDrawerOpen = false;
  if (drawer) drawer.inert = true;
  drawer?.classList.remove("is-open");
  drawer?.setAttribute("aria-hidden", "true");
  nav?.setAttribute("aria-expanded", "false");
  if (focusToggle) nav?.focus({ preventScroll: true });
}

function setupInboxDrawer() {
  const nav = document.querySelector("#inbox-nav");
  const close = document.querySelector("#inbox-close");
  if (!nav) return;
  nav.addEventListener("click", () => {
    if (state.inboxDrawerOpen) closeInboxDrawer({ focusToggle: true });
    else openInboxDrawer();
  });
  close?.addEventListener("click", () => closeInboxDrawer({ focusToggle: true }));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && state.inboxDrawerOpen) {
      closeInboxDrawer({ focusToggle: true });
    }
  });
  updateInboxCount();
}

function renderAdminAnnouncementHistory() {
  const list = document.querySelector("#admin-announcement-history");
  if (!list) return;
  list.replaceChildren();
  const messages = Array.isArray(state.announcements) ? state.announcements : [];
  if (!messages.length) {
    const empty = document.createElement("p");
    empty.className = "admin-note";
    empty.textContent = "No announcements have been sent yet.";
    list.appendChild(empty);
    return;
  }
  messages.forEach((item) => {
    const row = document.createElement("div");
    row.className = "admin-announcement-history-item";
    const copy = document.createElement("div");
    const title = document.createElement("strong");
    title.textContent = item.title || "Announcement";
    const meta = document.createElement("span");
    meta.textContent = adminDate(item.created_at);
    const body = document.createElement("p");
    body.textContent = item.message || "";
    copy.append(title, meta, body);
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "admin-refresh";
    remove.textContent = "Delete";
    remove.addEventListener("click", () => deleteAdminAnnouncement(item.id, remove));
    row.append(copy, remove);
    list.appendChild(row);
  });
}

async function sendAdminAnnouncement(event) {
  event.preventDefault();
  const title = document.querySelector("#admin-announcement-title");
  const message = document.querySelector("#admin-announcement-message");
  const button = document.querySelector("#admin-announcement-send");
  const result = document.querySelector("#admin-announcement-result");
  if (!title || !message || !button) return;
  button.disabled = true;
  if (result) {
    result.textContent = "Sending announcement…";
    result.className = "admin-seat-refresh-result";
  }
  try {
    await fetchJson("/api/admin/announcements", {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title: title.value.trim(), message: message.value.trim() }),
    }, { fallbackMessage: "Announcement could not be sent.", allowDetail: true });
    title.value = "";
    message.value = "";
    await loadAnnouncements();
    if (result) {
      result.textContent = "Announcement sent to the Inbox.";
      result.className = "admin-seat-refresh-result is-success";
    }
  } catch (error) {
    if (result) {
      result.textContent = safeErrorMessage(error, "Announcement could not be sent.");
      result.className = "admin-seat-refresh-result is-error";
    }
  } finally {
    button.disabled = false;
  }
}

async function deleteAdminAnnouncement(messageId, button) {
  if (!messageId || !button) return;
  button.disabled = true;
  try {
    await fetchJson(`/api/admin/announcements/${encodeURIComponent(messageId)}`, {
      method: "DELETE",
      cache: "no-store",
    }, { fallbackMessage: "Announcement could not be deleted.", allowDetail: true });
    await loadAnnouncements();
  } catch (error) {
    button.disabled = false;
    const result = document.querySelector("#admin-announcement-result");
    if (result) {
      result.textContent = safeErrorMessage(error, "Announcement could not be deleted.");
      result.className = "admin-seat-refresh-result is-error";
    }
  }
}

const scheduleStorageKey = "classcatalog_schedule_v1";
const scheduleWeekdayOrder = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];

function readSchedule() {
  try {
    const parsed = JSON.parse(window.localStorage.getItem(scheduleStorageKey) || "{}");
    return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : {};
  } catch {
    return {};
  }
}

function writeSchedule(schedule) {
  try {
    window.localStorage.setItem(scheduleStorageKey, JSON.stringify(schedule));
  } catch {
    // The schedule is a local convenience feature; browsing should still work if storage is unavailable.
  }
  queueSavedSeatInterest();
}

function scheduleSectionKey(section) {
  return sectionFavoriteKey(section);
}

function scheduleTerms() {
  return Array.isArray(state.options?.terms)
    ? state.options.terms.map((term) => String(term || "").trim()).filter(Boolean)
    : [];
}

function selectedScheduleTerm() {
  const terms = scheduleTerms();
  if (state.scheduleSelectedTerm && terms.includes(state.scheduleSelectedTerm)) {
    return state.scheduleSelectedTerm;
  }
  if (state.selectedTerm && terms.includes(state.selectedTerm)) return state.selectedTerm;
  return currentAcademicTerm(terms) || terms[0] || state.selectedTerm || "";
}

function syncScheduleTermSelect() {
  const select = document.querySelector("#schedule-term-select");
  if (!select) return;
  const terms = scheduleTerms();
  const selectedTerm = selectedScheduleTerm();
  select.replaceChildren();
  terms.forEach((term) => {
    const option = document.createElement("option");
    option.value = term;
    option.textContent = term;
    select.appendChild(option);
  });
  select.value = selectedTerm;
  select.disabled = terms.length <= 1;
}

function scheduledSections(term = selectedScheduleTerm()) {
  return Object.values(readSchedule())
    .filter((section) => section && section.course_code && section.schedule_number && isActiveCatalogTerm(section.term))
    .filter((section) => !term || String(section.term || "").trim() === term);
}

function isSectionScheduled(section) {
  return Boolean(readSchedule()[scheduleSectionKey(section)]);
}

function schedulePhysicalComponents(section) {
  const linked = Array.isArray(section.linked_components) ? section.linked_components : [];
  if (linked.length > 1) {
    return linked.map((component) => ({
      ...section,
      ...component,
      term: section.term,
      course_code: section.course_code,
      title: section.title,
      linked_components: [],
    }));
  }
  return [{ ...section, linked_components: [] }];
}

function timeToMinutes(value) {
  if (!value) return null;
  const parts = String(value).split(":");
  if (parts.length < 2) return null;
  const hour = Number(parts[0]);
  const minute = Number(parts[1]);
  if (!Number.isFinite(hour) || !Number.isFinite(minute)) return null;
  return hour * 60 + minute;
}

function parseMeetingDateRange(value) {
  const matches = String(value || "").match(/\b\d{1,2}\/\d{1,2}\/\d{4}\b/g) || [];
  if (matches.length < 2) return null;
  const parseDate = (raw) => {
    const [month, day, year] = raw.split("/").map(Number);
    const timestamp = Date.UTC(year, month - 1, day);
    return Number.isFinite(timestamp) ? timestamp : null;
  };
  const start = parseDate(matches[0]);
  const end = parseDate(matches[1]);
  return start == null || end == null ? null : { start, end };
}

function meetingDateRangesOverlap(left, right) {
  const leftRange = parseMeetingDateRange(left.meeting_dates);
  const rightRange = parseMeetingDateRange(right.meeting_dates);
  if (!leftRange || !rightRange) return true;
  return leftRange.start <= rightRange.end && rightRange.start <= leftRange.end;
}

function meetingsOverlap(left, right) {
  const leftStart = timeToMinutes(left.start_time);
  const leftEnd = timeToMinutes(left.end_time);
  const rightStart = timeToMinutes(right.start_time);
  const rightEnd = timeToMinutes(right.end_time);
  if ([leftStart, leftEnd, rightStart, rightEnd].some((value) => value == null)) return false;
  if (!(leftStart < rightEnd && rightStart < leftEnd)) return false;

  const rightDays = new Set((right.days || []).map(String));
  const sharesDay = (left.days || []).some((day) => rightDays.has(String(day)));
  return sharesDay && meetingDateRangesOverlap(left, right);
}

function sectionHasOverlap(candidate, scheduled) {
  const candidateMeetings = schedulePhysicalComponents(candidate)
    .flatMap((component) => component.meetings || []);
  const scheduledMeetings = schedulePhysicalComponents(scheduled)
    .flatMap((component) => component.meetings || []);
  return candidateMeetings.some((left) => scheduledMeetings.some((right) => meetingsOverlap(left, right)));
}

function findScheduleConflict(section) {
  const key = scheduleSectionKey(section);
  return scheduledSections(String(section.term || "").trim())
    .find((scheduled) => scheduleSectionKey(scheduled) !== key && sectionHasOverlap(section, scheduled)) || null;
}

function updateScheduleCount() {
  const count = scheduledSections().length;
  const badge = document.querySelector("#schedule-count");
  if (badge) badge.textContent = count.toLocaleString();
  const nav = document.querySelector("#schedule-nav");
  if (nav) {
    nav.setAttribute("aria-label", `Schedule${count ? `, ${count} class${count === 1 ? "" : "es"}` : ""}`);
    nav.title = count ? `Schedule (${count})` : "Schedule";
  }
}

function syncScheduleButton(button, section) {
  if (!button || !section) return;
  button._classCatalogSection = section;
  button.classList.remove("is-scheduled", "has-overlap");
  button.removeAttribute("title");

  if (isSectionScheduled(section)) {
    button.textContent = "In Schedule";
    button.setAttribute("aria-label", `${section.course_code} is already in Schedule`);
    button.disabled = true;
    button.classList.add("is-scheduled");
    return;
  }

  const conflict = findScheduleConflict(section);
  if (conflict) {
    button.textContent = `Overlaps with ${conflict.course_code}`;
    button.setAttribute("aria-label", `${section.course_code} overlaps with ${conflict.course_code} and cannot be added`);
    button.disabled = true;
    button.classList.add("has-overlap");
    button.title = `${section.course_code} overlaps with ${conflict.course_code}`;
    return;
  }

  button.textContent = "Add to Schedule";
  button.setAttribute("aria-label", `Add ${section.course_code} to Schedule`);
  button.disabled = false;
}

function syncScheduleButtons() {
  document.querySelectorAll(".schedule-add-button").forEach((button) => {
    syncScheduleButton(button, button._classCatalogSection);
  });
}

function scheduleChanged() {
  updateScheduleCount();
  syncScheduleButtons();
  if (state.scheduleDrawerOpen) renderScheduleDrawer();
}

function addScheduleSection(section) {
  if (!section || isSectionScheduled(section) || findScheduleConflict(section)) return;
  const schedule = readSchedule();
  schedule[scheduleSectionKey(section)] = section;
  writeSchedule(schedule);
  scheduleChanged();
}

function removeScheduleSection(key) {
  const schedule = readSchedule();
  if (!schedule[key]) return;
  delete schedule[key];
  writeSchedule(schedule);
  if (state.scheduleDetailKey === key) state.scheduleDetailKey = null;
  scheduleChanged();
}

function scheduleActionButtonMarkup() {
  return '<button class="schedule-add-button" type="button">Add to Schedule</button>';
}

function wireScheduleButtons(root, section) {
  root.querySelectorAll(".schedule-add-button").forEach((button) => {
    button._classCatalogSection = section;
    button.addEventListener("click", () => addScheduleSection(section));
    syncScheduleButton(button, section);
  });
}

function scheduleScheduleNumbers() {
  return [...new Set(scheduledSections().flatMap((section) => [
    section.schedule_number,
    ...(section.linked_components || []).map((component) => component.schedule_number),
  ]).map((value) => String(value || "").trim()).filter(Boolean))];
}

async function refreshScheduleSeats() {
  const sectionKeys = seatSectionKeysFor(scheduledSections());
  if (!sectionKeys.length) return;
  const params = new URLSearchParams();
  sectionKeys.forEach((key) => params.append("section_key", key));
  try {
    const payload = await fetchJson(`/api/seats?${params.toString()}`, { cache: "no-store" });
    const records = payload.records || {};
    const term = selectedScheduleTerm();
    const schedule = readSchedule();
    Object.entries(schedule).forEach(([key, section]) => {
      if (String(section?.term || "").trim() !== term) return;
      schedule[key] = applySeatRecordsToFavorite(section, records);
    });
    writeSchedule(schedule);
    setServiceMessage("schedule-seats");
    if (state.scheduleDrawerOpen) renderScheduleDrawer();
  } catch (error) {
    setServiceMessage("schedule-seats", safeErrorMessage(error, "Scheduled class seat data is temporarily unavailable."));
  }
}


function escapeIcsText(value) {
  return String(value ?? "")
    .replace(/\\/g, "\\\\")
    .replace(/\r?\n/g, "\\n")
    .replace(/,/g, "\\,")
    .replace(/;/g, "\\;");
}

function scheduleIcsDate(timestamp) {
  const date = new Date(timestamp);
  return `${date.getUTCFullYear()}${String(date.getUTCMonth() + 1).padStart(2, "0")}${String(date.getUTCDate()).padStart(2, "0")}`;
}

function scheduleIcsTime(value) {
  const parts = String(value || "").split(":");
  if (parts.length < 2) return "";
  const hour = Number(parts[0]);
  const minute = Number(parts[1]);
  const second = Number(parts[2] || 0);
  if (![hour, minute, second].every(Number.isFinite)) return "";
  return `${String(hour).padStart(2, "0")}${String(minute).padStart(2, "0")}${String(second).padStart(2, "0")}`;
}

function scheduleIcsOccurrences(meeting) {
  const range = parseMeetingDateRange(meeting?.meeting_dates);
  const wantedDays = new Set((meeting?.days || []).map((day) => String(day).trim().toLowerCase()));
  if (!range || !wantedDays.size) return [];
  const jsDayNames = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"];
  const dates = [];
  for (let timestamp = range.start; timestamp <= range.end; timestamp += 24 * 60 * 60 * 1000) {
    const day = jsDayNames[new Date(timestamp).getUTCDay()];
    if (wantedDays.has(day)) dates.push(scheduleIcsDate(timestamp));
  }
  return dates;
}

function scheduleIcsRecurrence(meeting) {
  const dates = scheduleIcsOccurrences(meeting);
  if (!dates.length) return null;
  const dayCodes = {
    sun: "SU",
    mon: "MO",
    tue: "TU",
    wed: "WE",
    thu: "TH",
    fri: "FR",
    sat: "SA",
  };
  const byDays = [...new Set(
    (meeting?.days || [])
      .map((day) => dayCodes[String(day).trim().toLowerCase()])
      .filter(Boolean),
  )];
  if (!byDays.length) return null;
  return {
    startDate: dates[0],
    byDays,
    count: dates.length,
  };
}

function scheduleIcsTermSlug(term) {
  return String(term || "schedule").trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "schedule";
}

function buildScheduleIcs(term, sections) {
  const timestamp = new Date().toISOString().replace(/[-:]/g, "").replace(/\.\d{3}Z$/, "Z");
  const lines = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//ClassCatalog//Schedule Export//EN",
    "CALSCALE:GREGORIAN",
    "METHOD:PUBLISH",
    `X-WR-CALNAME:${escapeIcsText(`ClassCatalog ${term}`)}`,
    "X-WR-TIMEZONE:America/Los_Angeles",
    "BEGIN:VTIMEZONE",
    "TZID:America/Los_Angeles",
    "X-LIC-LOCATION:America/Los_Angeles",
    "BEGIN:DAYLIGHT",
    "TZOFFSETFROM:-0800",
    "TZOFFSETTO:-0700",
    "TZNAME:PDT",
    "DTSTART:19700308T020000",
    "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU",
    "END:DAYLIGHT",
    "BEGIN:STANDARD",
    "TZOFFSETFROM:-0700",
    "TZOFFSETTO:-0800",
    "TZNAME:PST",
    "DTSTART:19701101T020000",
    "RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU",
    "END:STANDARD",
    "END:VTIMEZONE",
  ];
  const seen = new Set();
  let eventCount = 0;
  let skippedMeetingCount = 0;

  sections.forEach((section) => {
    schedulePhysicalComponents(section).forEach((component) => {
      const meetings = Array.isArray(component.meetings) ? component.meetings : [];
      meetings.forEach((meeting) => {
        const startTime = scheduleIcsTime(meeting.start_time);
        const endTime = scheduleIcsTime(meeting.end_time);
        const recurrence = scheduleIcsRecurrence(meeting);
        if (!startTime || !endTime || !recurrence) {
          skippedMeetingCount += 1;
          return;
        }
        const scheduleNumber = String(component.schedule_number || section.schedule_number || "").trim();
        const componentName = String(component.component || "").trim();
        const summary = componentName ? `${section.course_code} - ${componentName}` : section.course_code;
        const instructor = String(meeting.instructor || component.instructor || section.instructor || "").trim();
        const location = String(meeting.location || component.location || section.location || "").trim();
        const descriptionParts = [
          section.title,
          scheduleNumber ? `Class #${scheduleNumber}` : "",
          instructor ? `Instructor: ${instructor}` : "",
          `Term: ${term}`,
        ].filter(Boolean);

        const recurrenceKey = `${recurrence.startDate}:${recurrence.byDays.join(",")}:${recurrence.count}`;
        const dedupeKey = [term, section.course_code, scheduleNumber, componentName, recurrenceKey, startTime, endTime, location].join("|");
        if (seen.has(dedupeKey)) return;
        seen.add(dedupeKey);
        const uidBase = `${scheduleIcsTermSlug(term)}-${scheduleIcsTermSlug(section.course_code)}-${scheduleNumber || "class"}-${recurrence.startDate}-${startTime}`;
        lines.push(
          "BEGIN:VEVENT",
          `UID:${uidBase}@classcatalog`,
          `DTSTAMP:${timestamp}`,
          `DTSTART;TZID=America/Los_Angeles:${recurrence.startDate}T${startTime}`,
          `DTEND;TZID=America/Los_Angeles:${recurrence.startDate}T${endTime}`,
          `RRULE:FREQ=WEEKLY;BYDAY=${recurrence.byDays.join(",")};COUNT=${recurrence.count}`,
          `SUMMARY:${escapeIcsText(summary)}`,
        );
        if (location) lines.push(`LOCATION:${escapeIcsText(location)}`);
        if (descriptionParts.length) lines.push(`DESCRIPTION:${escapeIcsText(descriptionParts.join("\n"))}`);
        lines.push("STATUS:CONFIRMED", "TRANSP:OPAQUE", "END:VEVENT");
        eventCount += 1;
      });
    });
  });

  lines.push("END:VCALENDAR", "");
  return { ics: lines.join("\r\n"), eventCount, skippedMeetingCount };
}

function exportScheduleToGoogleCalendar(button) {
  const term = selectedScheduleTerm();
  const sections = scheduledSections(term);
  if (!sections.length) {
    window.alert(`Add at least one class to the ${term || "selected"} schedule before exporting.`);
    return;
  }

  const { ics, eventCount, skippedMeetingCount } = buildScheduleIcs(term, sections);
  if (!eventCount) {
    window.alert("This schedule does not have dated, timed meetings that can be exported to Google Calendar.");
    return;
  }

  const blob = new Blob([ics], { type: "text/calendar;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `classcatalog-${scheduleIcsTermSlug(term)}.ics`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 0);

  window.open("https://calendar.google.com/calendar/r/settings/export", "_blank", "noopener,noreferrer");
  if (button) {
    const originalText = button.textContent;
    const originalTitle = button.title;
    button.textContent = "Calendar file downloaded";
    button.title = skippedMeetingCount
      ? `${skippedMeetingCount} TBA/asynchronous meeting row${skippedMeetingCount === 1 ? " was" : "s were"} skipped.`
      : "Import the downloaded .ics file in the Google Calendar tab that just opened.";
    window.setTimeout(() => {
      button.textContent = originalText;
      button.title = originalTitle;
    }, 4500);
  }
}

function scheduleMeetingEntries(sections) {
  const timed = [];
  const unscheduled = [];

  sections.forEach((section) => {
    const key = scheduleSectionKey(section);
    schedulePhysicalComponents(section).forEach((component) => {
      const meetings = Array.isArray(component.meetings) ? component.meetings : [];
      const timedMeetings = meetings.filter((meeting) => (
        (meeting.days || []).length
        && timeToMinutes(meeting.start_time) != null
        && timeToMinutes(meeting.end_time) != null
      ));

      timedMeetings.forEach((meeting) => {
        (meeting.days || []).forEach((day) => {
          timed.push({ section, component, meeting, day: String(day), key });
        });
      });

      if (!timedMeetings.length) {
        unscheduled.push({ section, component, key });
      }
    });
  });

  return { timed, unscheduled };
}

function scheduleCourseTint(courseCode) {
  let hash = 0;
  String(courseCode || "").split("").forEach((character) => {
    hash = ((hash << 5) - hash + character.charCodeAt(0)) | 0;
  });
  return `${10 + Math.abs(hash % 13)}%`;
}

function renderScheduleCalendar(sections) {
  const calendar = document.querySelector("#schedule-calendar");
  const empty = document.querySelector("#schedule-empty");
  const unscheduledContainer = document.querySelector("#schedule-unscheduled");
  if (!calendar || !empty || !unscheduledContainer) return;

  calendar.replaceChildren();
  unscheduledContainer.replaceChildren();
  empty.hidden = sections.length > 0;
  calendar.hidden = sections.length === 0;

  if (!sections.length) {
    unscheduledContainer.hidden = true;
    return;
  }

  const { timed, unscheduled } = scheduleMeetingEntries(sections);
  unscheduledContainer.hidden = unscheduled.length === 0;
  if (unscheduled.length) {
    const heading = document.createElement("h3");
    heading.textContent = "Asynchronous / TBA";
    unscheduledContainer.appendChild(heading);
    const list = document.createElement("div");
    list.className = "schedule-unscheduled-list";
    unscheduled.forEach((entry) => {
      const item = document.createElement("button");
      item.type = "button";
      item.className = "schedule-unscheduled-item";
      const component = entry.component.component ? ` · ${entry.component.component}` : "";
      item.textContent = `${entry.section.course_code}${component}`;
      item.addEventListener("click", () => openScheduleDetail(entry.key));
      list.appendChild(item);
    });
    unscheduledContainer.appendChild(list);
  }

  // An all-asynchronous schedule does not need an empty hour grid.
  if (!timed.length) {
    calendar.hidden = true;
    return;
  }

  const usedDays = new Set(timed.map((entry) => entry.day));
  const visibleDays = scheduleWeekdayOrder.filter((day, index) => index < 5 || usedDays.has(day));
  const startValues = timed.map((entry) => timeToMinutes(entry.meeting.start_time)).filter((value) => value != null);
  const endValues = timed.map((entry) => timeToMinutes(entry.meeting.end_time)).filter((value) => value != null);
  // Fit the grid to actual class hours with a one-hour margin on each side.
  const startMinutes = Math.max(0, Math.floor(Math.min(...startValues) / 60) * 60 - 60);
  const endMinutes = Math.min(24 * 60, Math.ceil(Math.max(...endValues) / 60) * 60 + 60);
  const scheduleHourHeight = 50;
  const pixelsPerMinute = scheduleHourHeight / 60;
  const calendarHeight = Math.max(60, (endMinutes - startMinutes) * pixelsPerMinute);

  const week = document.createElement("div");
  week.className = "schedule-calendar-week";
  week.style.setProperty("--schedule-day-count", String(visibleDays.length));
  week.style.setProperty("--schedule-calendar-height", `${calendarHeight}px`);
  week.style.setProperty("--schedule-hour-height", `${scheduleHourHeight}px`);

  const corner = document.createElement("div");
  corner.className = "schedule-calendar-corner";
  week.appendChild(corner);

  visibleDays.forEach((day) => {
    const header = document.createElement("div");
    header.className = "schedule-day-header";
    header.textContent = dayLabels[day] || day;
    week.appendChild(header);
  });

  const axis = document.createElement("div");
  axis.className = "schedule-time-axis";
  axis.style.height = `${calendarHeight}px`;
  for (let minute = startMinutes; minute < endMinutes; minute += 60) {
    const label = document.createElement("span");
    label.className = "schedule-time-label";
    label.style.top = `${(minute - startMinutes) * pixelsPerMinute}px`;
    label.textContent = formatTime(`${String(Math.floor(minute / 60)).padStart(2, "0")}:00`);
    axis.appendChild(label);
  }
  week.appendChild(axis);

  visibleDays.forEach((day) => {
    const column = document.createElement("div");
    column.className = "schedule-day-column";
    column.style.height = `${calendarHeight}px`;
    timed.filter((entry) => entry.day === day).forEach((entry) => {
      const start = timeToMinutes(entry.meeting.start_time);
      const end = timeToMinutes(entry.meeting.end_time);
      const block = document.createElement("button");
      block.type = "button";
      block.className = "schedule-calendar-block";
      block.style.top = `${Math.max(0, start - startMinutes) * pixelsPerMinute}px`;
      block.style.height = `${Math.max(22, (end - start) * pixelsPerMinute)}px`;
      block.style.setProperty("--schedule-tint", scheduleCourseTint(entry.section.course_code));
      const componentLabel = entry.component.component || "";
      block.innerHTML = `<strong>${escapeHtml(entry.section.course_code)}</strong>${componentLabel ? `<span>${escapeHtml(componentLabel)}</span>` : ""}<small>${escapeHtml(formatTime(entry.meeting.start_time))}–${escapeHtml(formatTime(entry.meeting.end_time))}</small>`;
      block.setAttribute("aria-label", `Open ${entry.section.course_code} schedule details`);
      block.title = `${entry.section.course_code}${componentLabel ? ` · ${componentLabel}` : ""} · ${formatTime(entry.meeting.start_time)}–${formatTime(entry.meeting.end_time)}`;
      block.addEventListener("click", () => openScheduleDetail(entry.key));
      column.appendChild(block);
    });
    week.appendChild(column);
  });

  calendar.appendChild(week);

}

function renderScheduleDetail(section, key) {
  const calendarView = document.querySelector("#schedule-calendar-view");
  const detailView = document.querySelector("#schedule-detail-view");
  const content = document.querySelector("#schedule-detail-content");
  if (!calendarView || !detailView || !content) return;
  calendarView.hidden = true;
  detailView.hidden = false;
  content.replaceChildren();

  const card = courseCard(section, { tooltipPrefix: "schedule-description" });
  card.classList.add("schedule-detail-course-card");
  content.appendChild(card);

  const remove = document.createElement("button");
  remove.type = "button";
  remove.className = "schedule-remove-button";
  remove.textContent = "Remove from Schedule";
  remove.addEventListener("click", () => removeScheduleSection(key));
  content.appendChild(remove);
}

function openScheduleDetail(key) {
  const section = readSchedule()[key];
  if (!section || String(section.term || "").trim() !== selectedScheduleTerm()) return;
  state.scheduleDetailKey = key;
  renderScheduleDrawer();
}

function showScheduleCalendar() {
  state.scheduleDetailKey = null;
  renderScheduleDrawer();
}

function renderScheduleDrawer() {
  const term = selectedScheduleTerm();
  const termLabel = document.querySelector("#schedule-term-label");
  const countLabel = document.querySelector("#schedule-entry-count");
  const calendarView = document.querySelector("#schedule-calendar-view");
  const detailView = document.querySelector("#schedule-detail-view");
  if (termLabel) termLabel.textContent = term || "Current term";
  syncScheduleTermSelect();
  const sections = scheduledSections(term);
  if (countLabel) countLabel.textContent = `${sections.length} class${sections.length === 1 ? "" : "es"}`;

  const selected = state.scheduleDetailKey ? readSchedule()[state.scheduleDetailKey] : null;
  if (selected && String(selected.term || "").trim() === term) {
    renderScheduleDetail(selected, state.scheduleDetailKey);
    return;
  }

  state.scheduleDetailKey = null;
  if (calendarView) calendarView.hidden = false;
  if (detailView) detailView.hidden = true;
  renderScheduleCalendar(sections);
}

function openScheduleDrawer() {
  const drawer = document.querySelector("#schedule-drawer");
  const nav = document.querySelector("#schedule-nav");
  if (!drawer) return;
  if (state.inboxDrawerOpen) closeInboxDrawer();
  state.scheduleDrawerOpen = true;
  drawer.inert = false;
  drawer.classList.add("is-open");
  drawer.setAttribute("aria-hidden", "false");
  nav?.setAttribute("aria-expanded", "true");
  renderScheduleDrawer();
  void refreshScheduleSeats();
}

function closeScheduleDrawer({ focusToggle = false } = {}) {
  const drawer = document.querySelector("#schedule-drawer");
  const nav = document.querySelector("#schedule-nav");
  state.scheduleDrawerOpen = false;
  state.scheduleDetailKey = null;
  if (drawer) drawer.inert = true;
  drawer?.classList.remove("is-open");
  drawer?.setAttribute("aria-hidden", "true");
  nav?.setAttribute("aria-expanded", "false");
  if (focusToggle) nav?.focus({ preventScroll: true });
}

function setupScheduleDrawer() {
  const nav = document.querySelector("#schedule-nav");
  const close = document.querySelector("#schedule-close");
  const back = document.querySelector("#schedule-detail-back");
  const googleCalendar = document.querySelector("#schedule-google-calendar");
  const termSelect = document.querySelector("#schedule-term-select");
  if (!nav) return;

  nav.addEventListener("click", () => {
    if (state.scheduleDrawerOpen) closeScheduleDrawer({ focusToggle: true });
    else openScheduleDrawer();
  });
  close?.addEventListener("click", () => closeScheduleDrawer({ focusToggle: true }));
  back?.addEventListener("click", showScheduleCalendar);
  googleCalendar?.addEventListener("click", () => exportScheduleToGoogleCalendar(googleCalendar));
  termSelect?.addEventListener("change", () => {
    const nextTerm = String(termSelect.value || "").trim();
    if (!nextTerm || !scheduleTerms().includes(nextTerm)) return;
    state.scheduleSelectedTerm = nextTerm;
    state.scheduleDetailKey = null;
    updateScheduleCount();
    renderScheduleDrawer();
    void refreshScheduleSeats();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && state.scheduleDrawerOpen) {
      closeScheduleDrawer({ focusToggle: true });
    }
  });

  syncScheduleTermSelect();
  updateScheduleCount();
}

async function refreshFavoritesSeats() {
  const sectionKeys = seatSectionKeysFor(favoriteSections());
  if (!sectionKeys.length) return;
  const params = new URLSearchParams();
  sectionKeys.forEach((key) => params.append("section_key", key));
  try {
    const payload = await fetchJson(`/api/seats?${params.toString()}`, { cache: "no-store" });
    const records = payload.records || {};
    const favorites = readFavorites();
    Object.entries(favorites).forEach(([key, section]) => {
      favorites[key] = applySeatRecordsToFavorite(section, records);
    });
    writeFavorites(favorites);
    setServiceMessage("favorite-seats");
    if (window.location.hash === "#favorites") renderFavoritesPage();
  } catch (error) {
    // Keep the last known favorite seat counts when the lightweight poll fails.
    setServiceMessage("favorite-seats", safeErrorMessage(error, "Seat data is temporarily unavailable."));
  }
}

function renderSeatFreshness(status) {
  state.seatRefreshStatus = status || null;
  const element = document.querySelector("#seat-freshness");
  if (!element) return;
  element.classList.remove("is-fresh", "is-stale");
  if (!status?.enabled) {
    element.textContent = "Live seat refresh unavailable";
    element.title = "Seat counts may be historical. Verify important enrollment decisions with SDSU.";
    return;
  }
  const rows = state.seatTermFreshness?.terms || [];
  const preferred = rows.find((row) => row.term === status.preferred_term);
  if (preferred && preferred.refreshable_sections > 0) {
    const threshold = Math.round(state.seatStaleAfterSeconds / 60);
    element.textContent = `${preferred.term}: ${preferred.fresh_percent}% verified in ${threshold} min · ${status.running ? "refresh active" : "refresh paused"}`;
    element.title = `${preferred.fresh_cached_sections} of ${preferred.refreshable_sections} class sections verified recently. Other sections may show older seats. Check each class's timestamp.`;
    element.classList.add(preferred.fresh_percent >= 90 ? "is-fresh" : "is-stale");
    return;
  }
  element.textContent = status.running
    ? "Seat updater active · verify each class's timestamp"
    : "Seat updater paused · seat counts may be outdated";
  element.title = "A recent worker update does not mean every class has current seat data.";
  if (!status.running) element.classList.add("is-stale");
}

async function loadSeatTermFreshness() {
  const now = Date.now();
  // Separate, cached-by-interval API call; do not slow ordinary seat polling.
  if (now < state.seatTermFreshnessNextAt) return;
  state.seatTermFreshnessNextAt = now + 60000;
  try {
    const summary = await fetchJson("/api/seats/freshness", { cache: "no-store" });
    state.seatTermFreshness = summary;
    renderSeatFreshness(state.seatRefreshStatus);
  } catch (_error) {
    // Continue displaying the last known per-term summary if temporarily offline.
  }
}

async function loadSeatRefreshStatus() {
  try {
    const status = await fetchJson("/api/seats/status", { cache: "no-store" });
    const poll = Number(status.browser_poll_seconds);
    if (Number.isFinite(poll) && poll >= 15) state.seatPollSeconds = poll;
    const staleAfter = Number(status.stale_after_seconds);
    if (Number.isFinite(staleAfter) && staleAfter >= 60) state.seatStaleAfterSeconds = staleAfter;
    setServiceMessage("seat-status");
    renderSeatFreshness(status);
    void loadSeatTermFreshness();
    queueSavedSeatInterest();
  } catch (error) {
    const message = safeErrorMessage(error, "Seat data is temporarily unavailable.");
    const element = document.querySelector("#seat-freshness");
    if (element) {
      element.classList.remove("is-fresh");
      element.classList.add("is-stale");
      element.textContent = message;
    }
    setServiceMessage("seat-status", message);
  }
}

async function pollSeatData() {
  // One background cycle at a time; never queue overlapping periodic work.
  if (state.seatPollInFlight) return;
  state.seatPollInFlight = true;
  try {
    await loadSeatRefreshStatus();
    if (state.scheduleDrawerOpen) await refreshScheduleSeats();
    if (window.location.hash === "#favorites") {
      await refreshFavoritesSeats();
      return;
    }
    if (!window.location.hash || window.location.hash === "#") {
      await loadCourses({ page: state.page, quiet: true });
    }
  } finally {
    state.seatPollInFlight = false;
  }
}

function startSeatPolling() {
  window.clearInterval(state.seatPollTimer);
  state.seatPollTimer = window.setInterval(() => { void pollSeatData(); }, state.seatPollSeconds * 1000);
}

function readCookie(name) {
  const encodedName = `${encodeURIComponent(name)}=`;
  const match = document.cookie
    .split(";")
    .map((part) => part.trim())
    .find((part) => part.startsWith(encodedName));
  if (!match) return "";
  try {
    return decodeURIComponent(match.slice(encodedName.length));
  } catch {
    return "";
  }
}

function writeCookie(name, value, maxAgeSeconds) {
  let cookie = `${encodeURIComponent(name)}=${encodeURIComponent(value)}; Path=/; Max-Age=${maxAgeSeconds}; SameSite=Lax`;
  if (window.location.protocol === "https:") cookie += "; Secure";
  document.cookie = cookie;
}

function savedMajorProgram() {
  return readCookie(majorProgramCookieName);
}

function persistMajorProgram(program) {
  const selectedProgram = String(program ?? "").trim();
  if (selectedProgram) {
    writeCookie(majorProgramCookieName, selectedProgram, majorProgramCookieMaxAgeSeconds);
    return;
  }
  writeCookie(majorProgramCookieName, "", 0);
}

function savedCompletedCourses() {
  return readCookie(completedCoursesCookieName);
}

function persistCompletedCourses(value) {
  const completedCourses = String(value ?? "").trim();
  if (completedCourses) {
    writeCookie(completedCoursesCookieName, completedCourses, completedCoursesCookieMaxAgeSeconds);
    return;
  }
  writeCookie(completedCoursesCookieName, "", 0);
}

function savedHideCompletedCourses() {
  const saved = readCookie(hideCompletedCoursesCookieName);
  return saved ? saved !== "0" : true;
}

function persistHideCompletedCourses(hidden) {
  writeCookie(
    hideCompletedCoursesCookieName,
    hidden ? "1" : "0",
    hideCompletedCoursesCookieMaxAgeSeconds,
  );
}

function restoreHideCompletedCourses() {
  const checkbox = document.querySelector("#hide-completed-courses");
  if (!checkbox) return;
  checkbox.checked = savedHideCompletedCourses();
}

function normalizeCourseCode(value) {
  return String(value ?? "").trim().replace(/\s+/g, " ").toUpperCase();
}

function completedCourseValues() {
  return document.querySelector("#completed-courses").value
    .split(",")
    .map((item) => normalizeCourseCode(item))
    .filter(Boolean);
}

function courseLookupOptions() {
  return Array.isArray(state.options?.courses) ? state.options.courses : [];
}

function courseLookupByCode(code) {
  const normalized = normalizeCourseCode(code);
  return courseLookupOptions().find((course) => normalizeCourseCode(course.course_code) === normalized) || null;
}

// classcatalog multi-search picker v1
function searchCourseLookupOptions() {
  const scheduled = Array.isArray(state.options?.search_courses) ? state.options.search_courses : [];
  return scheduled.length ? scheduled : courseLookupOptions();
}


function quotedSearchTerm(value) {
  return `"${String(value || "").replaceAll('"', "").trim()}"`;
}








function clearSearchQuery({ refresh = true } = {}) {
  state.searchTokens = [];
  const input = document.querySelector("#query");
  if (input) input.value = "";
  if (refresh) scheduleLoad();
}




function closeCompletedCourseSuggestions() {
  const box = document.querySelector("#completed-course-suggestions");
  const input = document.querySelector("#completed-course-input");
  if (!box || !input) return;
  box.hidden = true;
  box.replaceChildren();
  input.setAttribute("aria-expanded", "false");
  input.removeAttribute("aria-activedescendant");
  state.completedCourseSuggestions = [];
  state.completedCourseSuggestionIndex = -1;
}

function renderCompletedCourseChips() {
  const container = document.querySelector("#completed-course-chips");
  if (!container) return;
  container.replaceChildren();
  completedCourseValues().forEach((courseCode) => {
    const chip = document.createElement("span");
    chip.className = "completed-course-chip";
    const text = document.createElement("span");
    text.textContent = courseCode;
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "completed-course-remove";
    remove.setAttribute("aria-label", `Remove ${courseCode} from completed courses`);
    remove.textContent = "×";
    remove.addEventListener("click", () => removeCompletedCourse(courseCode));
    chip.append(text, remove);
    container.appendChild(chip);
  });
}

function setCompletedCourseValues(values, { refresh = true } = {}) {
  const unique = [];
  const seen = new Set();
  values.forEach((value) => {
    const normalized = normalizeCourseCode(value);
    if (!normalized || seen.has(normalized)) return;
    seen.add(normalized);
    unique.push(normalized);
  });
  const hidden = document.querySelector("#completed-courses");
  hidden.value = unique.join(", ");
  persistCompletedCourses(hidden.value);
  renderCompletedCourseChips();
  if (refresh) {
    scheduleProgramSummary();
    scheduleLoad();
  }
}

function addCompletedCourse(courseCode) {
  const normalized = normalizeCourseCode(courseCode);
  if (!normalized) return;
  setCompletedCourseValues([...completedCourseValues(), normalized]);
  const input = document.querySelector("#completed-course-input");
  if (input) input.value = "";
  closeCompletedCourseSuggestions();
}

function removeCompletedCourse(courseCode) {
  const normalized = normalizeCourseCode(courseCode);
  setCompletedCourseValues(completedCourseValues().filter((value) => value !== normalized));
}

function matchingCourseOptions(query, excludedCodes = new Set(), allowedCodes = null) {
  const needle = String(query ?? "").trim().toLowerCase();
  if (!needle) return [];
  return courseLookupOptions()
    .filter((course) => !excludedCodes.has(normalizeCourseCode(course.course_code)))
    .filter((course) => allowedCodes === null || allowedCodes.has(normalizeCourseCode(course.course_code)))
    .map((course) => {
      const code = String(course.course_code ?? "");
      const title = String(course.title ?? "");
      const codeLower = code.toLowerCase();
      const titleLower = title.toLowerCase();
      let score = 99;
      if (codeLower.startsWith(needle)) score = 0;
      else if (titleLower.startsWith(needle)) score = 1;
      else if (codeLower.includes(needle)) score = 2;
      else if (titleLower.includes(needle)) score = 3;
      return { course, score };
    })
    .filter((item) => item.score < 99)
    .sort((left, right) => left.score - right.score || left.course.course_code.localeCompare(right.course.course_code))
    .slice(0, 8)
    .map((item) => item.course);
}

function matchingCompletedCourseOptions(query) {
  return matchingCourseOptions(query, new Set(completedCourseValues()));
}

function matchingAdminSeatCourseOptions(query) {
  const refreshableCodes = new Set(
    (state.adminHealth?.seat_refresh?.refreshable_course_codes || []).map(normalizeCourseCode),
  );
  return matchingCourseOptions(query, new Set(), refreshableCodes);
}

function normalizeProfessorName(value) {
  return String(value ?? "")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, " ")
    .trim()
    .replace(/\s+/g, " ");
}

function adminProfessorEditableOptions() {
  const professors = state.adminHealth?.professors || {};
  const unmatched = Array.isArray(professors.unmatched_instructors)
    ? professors.unmatched_instructors
    : [];
  const overrides = Array.isArray(professors.manual_overrides)
    ? professors.manual_overrides.map((record) => ({
        name: record.name,
        normalized_name: record.normalized_name,
        course_codes: record.course_codes || [],
        manual_override: true,
      }))
    : [];
  const unique = new Map();
  [...unmatched, ...overrides].forEach((item) => {
    const key = normalizeProfessorName(item.normalized_name || item.name);
    if (key) unique.set(key, item);
  });
  return [...unique.values()];
}

function matchingAdminProfessorOptions(query) {
  const needle = normalizeProfessorName(query);
  if (!needle) return [];
  return adminProfessorEditableOptions()
    .map((item) => {
      const name = normalizeProfessorName(item.name);
      const courses = (item.course_codes || []).join(" ").toLowerCase();
      let score = 99;
      if (name.startsWith(needle)) score = 0;
      else if (name.includes(needle)) score = 1;
      else if (courses.includes(needle)) score = 2;
      return { item, score };
    })
    .filter(({ score }) => score < 99)
    .sort((left, right) => left.score - right.score || String(left.item.name).localeCompare(String(right.item.name)))
    .slice(0, 8)
    .map(({ item }) => item);
}

function updateCompletedCourseSuggestionHighlight() {
  const box = document.querySelector("#completed-course-suggestions");
  const input = document.querySelector("#completed-course-input");
  if (!box || !input) return;
  [...box.querySelectorAll(".completed-course-suggestion")].forEach((button, index) => {
    const active = index === state.completedCourseSuggestionIndex;
    button.classList.toggle("is-active", active);
    button.setAttribute("aria-selected", String(active));
    if (active) input.setAttribute("aria-activedescendant", button.id);
  });
  if (state.completedCourseSuggestionIndex < 0) input.removeAttribute("aria-activedescendant");
}

function renderCompletedCourseSuggestions() {
  const input = document.querySelector("#completed-course-input");
  const box = document.querySelector("#completed-course-suggestions");
  if (!input || !box) return;
  const matches = matchingCompletedCourseOptions(input.value);
  state.completedCourseSuggestions = matches;
  state.completedCourseSuggestionIndex = matches.length ? 0 : -1;
  box.replaceChildren();
  if (!matches.length) {
    closeCompletedCourseSuggestions();
    return;
  }
  matches.forEach((course, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "completed-course-suggestion";
    button.id = `completed-course-option-${index}`;
    button.setAttribute("role", "option");
    const code = document.createElement("strong");
    code.textContent = course.course_code;
    const title = document.createElement("span");
    title.textContent = course.title || "Course title unavailable";
    button.append(code, title);
    button.addEventListener("mousedown", (event) => event.preventDefault());
    button.addEventListener("click", () => {
      addCompletedCourse(course.course_code);
      input.focus();
    });
    box.appendChild(button);
  });
  box.hidden = false;
  input.setAttribute("aria-expanded", "true");
  updateCompletedCourseSuggestionHighlight();
}

function handleCompletedCourseKeydown(event) {
  const input = event.currentTarget;
  const suggestions = state.completedCourseSuggestions;
  if (event.key === "ArrowDown" && suggestions.length) {
    event.preventDefault();
    state.completedCourseSuggestionIndex = (state.completedCourseSuggestionIndex + 1) % suggestions.length;
    updateCompletedCourseSuggestionHighlight();
    return;
  }
  if (event.key === "ArrowUp" && suggestions.length) {
    event.preventDefault();
    state.completedCourseSuggestionIndex = (state.completedCourseSuggestionIndex - 1 + suggestions.length) % suggestions.length;
    updateCompletedCourseSuggestionHighlight();
    return;
  }
  if (event.key === "Escape") {
    closeCompletedCourseSuggestions();
    return;
  }
  if (event.key === "Backspace" && !input.value && completedCourseValues().length) {
    const values = completedCourseValues();
    removeCompletedCourse(values[values.length - 1]);
    return;
  }
  if (event.key !== "Enter" && event.key !== ",") return;
  event.preventDefault();
  const selected = suggestions[state.completedCourseSuggestionIndex] || suggestions[0] || null;
  if (selected) {
    addCompletedCourse(selected.course_code);
    return;
  }
  const exact = courseLookupByCode(input.value);
  const fallbackCode = normalizeCourseCode(input.value);
  if (exact) addCompletedCourse(exact.course_code);
  else if (/^[A-Z][A-Z &-]*\s+\d+[A-Z]?$/.test(fallbackCode)) addCompletedCourse(fallbackCode);
}

function setupCompletedCoursePicker() {
  const input = document.querySelector("#completed-course-input");
  if (!input) return;
  input.addEventListener("input", renderCompletedCourseSuggestions);
  input.addEventListener("focus", renderCompletedCourseSuggestions);
  input.addEventListener("keydown", handleCompletedCourseKeydown);
  input.addEventListener("blur", () => window.setTimeout(closeCompletedCourseSuggestions, 120));
  renderCompletedCourseChips();
}

function restoreCompletedCourses() {
  const input = document.querySelector("#completed-courses");
  if (!input || input.value) return;
  input.value = savedCompletedCourses();
  renderCompletedCourseChips();
}

const fallbackRequirements = [
  "GWAR",
  "American Institutions",
  "Ethnic Studies",
  "Cultural Diversity",
  "1A English Composition",
  "1B Critical Thinking",
  "1C Oral Communication",
  "2 Mathematical/Quantitative Reasoning",
  "3A Arts",
  "3B Humanities",
  "4 Social and Behavioral Sciences",
  "5A Physical Science",
  "5B Biological Science",
  "5C Laboratory",
  "EXPLORATIONS - PHYS, BIO, MATH/QUANT",
  "EXPLORATIONS - ARTS & HUMANITIES",
  "EXPLORATIONS - SOCIAL & BEHAVIORAL SCIENCES",
];

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>'"]/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    "'": "&#39;",
    '"': "&quot;",
  })[character]);
}

function checkedValues(name) {
  return [...document.querySelectorAll(`input[name="${name}"]:checked`)].map((input) => input.value);
}

function dayValues(stateName) {
  return [...document.querySelectorAll(`#days .day-toggle[data-state="${stateName}"]`)]
    .map((button) => button.dataset.day)
    .filter(Boolean);
}

function addRepeated(params, key, values) {
  values.forEach((value) => params.append(key, value));
}

function addIfPresent(params, key, value) {
  if (value !== "" && value !== null && value !== undefined) params.set(key, value);
}

function buildParams(page = state.page) {
  const params = new URLSearchParams();
  if (state.selectedTerm) params.append("term", state.selectedTerm);
  addRepeated(params, "campus", checkedValues("campus"));
  addIfPresent(params, "q", document.querySelector("#query").value.trim());
  addRepeated(params, "requirement", checkedValues("requirement"));
  addIfPresent(params, "units_min", document.querySelector("#units-min").value);
  addIfPresent(params, "units_max", document.querySelector("#units-max").value);
  addRepeated(params, "grading", checkedValues("grading"));
  addIfPresent(params, "program", document.querySelector("#program").value);
  addIfPresent(params, "catalog_year", document.querySelector("#catalog-year").value);
  addRepeated(params, "classification", checkedValues("classification"));
  params.set("major_only", String(document.querySelector("#major-only").checked));

  const completed = document.querySelector("#completed-courses").value
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
  if (document.querySelector("#hide-completed-courses").checked) {
    addRepeated(params, "completed_course", completed);
  }

  addRepeated(params, "day", dayValues("include"));
  addRepeated(params, "exclude_day", dayValues("exclude"));
  addIfPresent(params, "time_from", document.querySelector("#time-from").value);
  addIfPresent(params, "time_to", document.querySelector("#time-to").value);
  addRepeated(params, "instruction_mode", checkedValues("instruction_mode"));
  addRepeated(params, "seat_status", checkedValues("seat_status"));
  addIfPresent(params, "rating_min", document.querySelector("#rating-min").value);
  addIfPresent(params, "difficulty_max", document.querySelector("#difficulty-max").value);
  addIfPresent(params, "would_take_again_min", document.querySelector("#would-take-again-min").value);
  addIfPresent(params, "reviews_min", document.querySelector("#reviews-min").value);
  params.set("sort_by", document.querySelector("#sort-by").value);
  params.set("page", String(page));
  params.set("page_size", String(state.pageSize));
  return params;
}

function checkbox(container, name, value, text, { disabled = false, checked = false } = {}) {
  const label = document.createElement("label");
  label.className = disabled ? "check-row unavailable-option" : "check-row";
  const input = document.createElement("input");
  input.type = "checkbox";
  input.name = name;
  input.value = value;
  input.disabled = disabled;
  input.checked = checked;
  const span = document.createElement("span");
  span.textContent = text;
  label.append(input, span);
  container.appendChild(label);
}

function renderUnavailableOptions(container, name, values, textForValue, message) {
  values.forEach((value) => checkbox(container, name, value, textForValue(value), { disabled: true }));
  const note = document.createElement("p");
  note.className = "microcopy filter-unavailable-note";
  note.textContent = message;
  container.appendChild(note);
}

function populateSelect(select, values, emptyLabel) {
  select.replaceChildren();
  const emptyOption = document.createElement("option");
  emptyOption.value = "";
  emptyOption.textContent = emptyLabel;
  select.appendChild(emptyOption);
  values.forEach((value) => {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = value;
    select.appendChild(option);
  });
}

function academicTermKey(term) {
  const match = /^(Winter|Spring|Summer|Fall)\s+(\d{4})$/.exec(String(term || "").trim());
  if (!match) return Number.NEGATIVE_INFINITY;
  const seasonOrder = { Winter: 0, Spring: 1, Summer: 2, Fall: 3 };
  return Number(match[2]) * 10 + seasonOrder[match[1]];
}

// CLASSCATALOG_SPRING_2027_ROLLOVER_V1: presentation order only.
function catalogDisplayTerms(terms) {
  const available = [...new Set(Array.isArray(terms) ? terms : [])];
  const preferred = ["Spring 2027", "Winter 2027", "Summer 2027"];
  return [...preferred.filter((term) => available.includes(term)),
    ...available.filter((term) => !preferred.includes(term))];
}

function isActiveCatalogTerm(term) {
  return Array.isArray(state.options?.terms) && state.options.terms.includes(String(term || "").trim());
}

function currentAcademicTerm(terms, now = new Date()) {
  if (terms.includes("Spring 2027")) return "Spring 2027";
  const year = now.getFullYear();
  const month = now.getMonth() + 1;
  const season = month <= 5 ? "Spring" : month <= 7 ? "Summer" : "Fall";
  const currentTerm = `${season} ${year}`;

  if (terms.includes(currentTerm)) return currentTerm;

  // If the exact current term is not installed, prefer the newest installed term
  // that is not later than the current academic term. If every installed term is
  // in the future, use the earliest installed term instead.
  const currentKey = academicTermKey(currentTerm);
  const previousOrCurrent = terms
    .filter((term) => academicTermKey(term) <= currentKey)
    .sort((left, right) => academicTermKey(left) - academicTermKey(right));

  if (previousOrCurrent.length) {
    return previousOrCurrent[previousOrCurrent.length - 1];
  }
  return terms[0] || "";
}

function preferredCampusForTerm(term, campusValues) {
  const values = Array.isArray(campusValues) ? campusValues : [];
  const preferred = /^Winter\s+\d{4}$/.test(String(term || "").trim())
    ? "Global Campus"
    : "San Diego Campus";
  if (values.includes(preferred)) return preferred;
  return values[0] || "";
}

function selectCampusForTerm(term) {
  const inputs = [...document.querySelectorAll('input[name="campus"]')];
  if (!inputs.length) return;
  const preferred = preferredCampusForTerm(term, inputs.map((input) => input.value));
  if (!preferred) return;
  inputs.forEach((input) => {
    input.checked = input.value === preferred;
  });
}

function populateOptions(options) {
  const terms = catalogDisplayTerms(options.terms);
  state.options = { ...options, terms };
  if (!terms.includes(state.selectedTerm)) {
    state.selectedTerm = currentAcademicTerm(terms);
  }

  const termContainer = document.querySelector("#term-buttons");
  termContainer.replaceChildren();
  terms.forEach((term) => {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = term;
    button.dataset.term = term;
    button.setAttribute("aria-pressed", String(term === state.selectedTerm));
    button.addEventListener("click", () => {
      state.selectedTerm = term;
      [...termContainer.children].forEach((item) => item.setAttribute("aria-pressed", String(item.dataset.term === term)));
      selectCampusForTerm(term);
      state.scheduleDetailKey = null;
      updateScheduleCount();
      syncScheduleButtons();
      if (state.scheduleDrawerOpen) renderScheduleDrawer();
      scheduleLoad();
    });
    termContainer.appendChild(button);
  });

  const program = document.querySelector("#program");
  const priorProgram = program.value;
  const cookieProgram = savedMajorProgram();
  const preferredProgram = priorProgram || cookieProgram;
  populateSelect(program, options.programs, "Any program");
  if (options.programs.includes(preferredProgram)) {
    program.value = preferredProgram;
  } else if (cookieProgram && options.programs.length) {
    persistMajorProgram("");
  }
  program.disabled = options.programs.length === 0;

  const catalogYear = document.querySelector("#catalog-year");
  const priorCatalogYear = catalogYear.value;
  populateSelect(catalogYear, options.catalog_years, "Any year");
  if (options.catalog_years.includes(priorCatalogYear)) catalogYear.value = priorCatalogYear;
  if (program.value && !catalogYear.value && options.catalog_years.length === 1) {
    catalogYear.value = options.catalog_years[0];
  }
  catalogYear.disabled = options.catalog_years.length === 0;

  const campuses = document.querySelector("#campuses");
  const requirements = document.querySelector("#requirements");
  const classifications = document.querySelector("#classifications");
  const gradings = document.querySelector("#gradings");
  const formats = document.querySelector("#formats");
  const seatStatuses = document.querySelector("#seat-statuses");
  campuses.replaceChildren();
  requirements.replaceChildren();
  classifications.replaceChildren();
  gradings.replaceChildren();
  formats.replaceChildren();
  seatStatuses.replaceChildren();

  const campusOptions = [...new Set([
    ...(options.campuses?.length
      ? options.campuses
      : ["San Diego Campus", "Imperial Valley Campus"]),
    "Global Campus",
  ])];
  const preferredCampus = preferredCampusForTerm(state.selectedTerm, campusOptions);
  campusOptions.forEach((value) => checkbox(
    campuses,
    "campus",
    value,
    value,
    { checked: value === preferredCampus },
  ));

  if (options.requirements.length) {
    options.requirements.forEach((value) => checkbox(requirements, "requirement", value, value));
  } else {
    renderUnavailableOptions(
      requirements,
      "requirement",
      fallbackRequirements,
      (value) => value,
      "Requirement mappings are not loaded for this schedule yet. These options will activate when catalog requirement data is added.",
    );
  }

  if (options.classifications.length) {
    options.classifications.forEach((value) => checkbox(classifications, "classification", value, labels[value] || value));
    const note = document.createElement("p");
    note.id = "classification-context-note";
    note.className = "microcopy filter-unavailable-note";
    note.textContent = "Choose a major and catalog year to scope classifications to one SDSU degree program.";
    classifications.appendChild(note);
  } else {
    renderUnavailableOptions(
      classifications,
      "classification",
      fallbackClassifications,
      (value) => labels[value] || value,
      "Program classification mappings are not loaded yet. These options will activate when degree-program data is added.",
    );
  }
  options.gradings.forEach((value) => checkbox(gradings, "grading", value, labels[value] || value));
const instructionModeOptions = [
  "in_person",
  "hybrid",
  "online_asynchronous",
  "online_synchronous",
  "online_with_in_person_exams",
];

instructionModeOptions.forEach((value) =>
  checkbox(
    formats,
    "instruction_mode",
    value,
    labels[value] || value
  )
);  options.seat_statuses.filter((value) => value !== "unknown").forEach((value) => checkbox(seatStatuses, "seat_status", value, labels[value] || value));

  const days = document.querySelector("#days");
  days.replaceChildren();
  Object.entries(dayLabels).forEach(([value, text]) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "day-toggle";
    button.dataset.day = value;
    button.dataset.state = "off";
    button.textContent = text;
    button.setAttribute("aria-label", `${text}: not filtered. Click to include.`);
    button.addEventListener("click", () => {
      const nextState = button.dataset.state === "off"
        ? "include"
        : button.dataset.state === "include"
          ? "exclude"
          : "off";
      button.dataset.state = nextState;
      button.setAttribute(
        "aria-label",
        nextState === "include"
          ? `${text}: included. Click to exclude.`
          : nextState === "exclude"
            ? `${text}: excluded. Click to clear.`
            : `${text}: not filtered. Click to include.`,
      );
      scheduleLoad();
    });
    days.appendChild(button);
  });
  const dayHelp = document.createElement("p");
  dayHelp.className = "microcopy day-filter-help";
  dayHelp.textContent = "Click once to include a day, twice to exclude it, and a third time to clear it.";
  days.insertAdjacentElement("afterend", dayHelp);
  syncClassificationAvailability();
}

function syncClassificationAvailability() {
  const hasCatalogMappings = Boolean(state.options?.classifications?.length);
  const program = document.querySelector("#program").value;
  const catalogYear = document.querySelector("#catalog-year").value;
  const enabled = hasCatalogMappings && Boolean(program && catalogYear);
  document.querySelectorAll('input[name="classification"]').forEach((input) => {
    if (!enabled) input.checked = false;
    input.disabled = !enabled;
    input.closest("label")?.classList.toggle("unavailable-option", !enabled);
  });
  const note = document.querySelector("#classification-context-note");
  if (note) {
    note.textContent = enabled
      ? `Classifications are scoped to ${program} (${catalogYear}).`
      : "Choose a major and catalog year to scope classifications to one SDSU degree program.";
  }
}

function renderCatalogStatus(status) {
  state.catalogStatus = status;
  const container = document.querySelector("#catalog-status");
  if (!container) return;
  if (!status.loaded) {
    container.className = "catalog-status";
    container.innerHTML = "<strong>Degree mappings not loaded</strong><span>Install the public SDSU catalog overlay to activate planning filters.</span>";
    return;
  }
  container.className = "catalog-status catalog-status-loaded";
  const yearText = status.catalog_years.length ? status.catalog_years.join(", ") : "catalog year unavailable";
  container.innerHTML = `<strong>SDSU catalog mappings loaded</strong><span>${status.programs.toLocaleString()} programs · ${status.requirements.toLocaleString()} requirements · ${escapeHtml(yearText)}</span>`;
}

function hideProgramSummary() {
  const summary = document.querySelector("#program-summary");
  if (summary) summary.hidden = true;
}

function renderProgramSummary(summary) {
  const container = document.querySelector("#program-summary");
  document.querySelector("#program-summary-title").textContent = `${summary.program} · ${summary.catalog_year}`;
  const source = document.querySelector("#program-summary-source");
  source.href = summary.source_url;
  document.querySelector("#program-summary-counts").textContent =
    `${summary.completed_required_course_count.toLocaleString()}/${summary.required_course_count.toLocaleString()} required courses completed:`;
  const preview = summary.remaining_scheduled_courses.slice(0, 8);
  document.querySelector("#program-summary-remaining").textContent = preview.length
    ? `Next mapped schedule options: ${preview.join(", ")}${summary.remaining_scheduled_courses.length > preview.length ? "…" : ""}`
    : "No remaining mapped courses are present in the loaded schedule.";
  container.hidden = false;
}

async function updateProgramSummary() {
  const program = document.querySelector("#program").value;
  const catalogYear = document.querySelector("#catalog-year").value;
  if (!program || !catalogYear || !state.catalogStatus?.loaded) {
    setServiceMessage("profile-summary");
    hideProgramSummary();
    return;
  }
  if (state.profileController) state.profileController.abort();
  const controller = new AbortController();
  state.profileController = controller;
  const params = new URLSearchParams({ program, catalog_year: catalogYear });
  completedCourseValues().forEach((course) => params.append("completed_course", course));
  try {
    const summary = await fetchJson(`/api/profile/summary?${params.toString()}`, { signal: controller.signal });
    setServiceMessage("profile-summary");
    renderProgramSummary(summary);
  } catch (error) {
    if (error?.name !== "AbortError") {
      hideProgramSummary();
      setServiceMessage("profile-summary", safeErrorMessage(error, "Catalog information is temporarily unavailable."));
    }
  } finally {
    if (state.profileController === controller) state.profileController = null;
  }
}

function scheduleProgramSummary() {
  window.clearTimeout(state.profileDebounceTimer);
  state.profileDebounceTimer = window.setTimeout(updateProgramSummary, 180);
}

function formatTime(value) {
  if (!value) return "TBA";
  const [hourText, minute] = value.split(":");
  const hour = Number(hourText);
  const suffix = hour >= 12 ? "PM" : "AM";
  const displayHour = hour % 12 || 12;
  return `${displayHour}:${minute} ${suffix}`;
}

function meetingText(meetings) {
  if (!meetings.length) return "Asynchronous / TBA";
  return meetings.map((meeting) => {
    const days = meeting.days.length ? meeting.days.map((day) => dayLabels[day]).join("/") : "TBA";
    if (!meeting.start_time || !meeting.end_time) return days;
    return `${days} · ${formatTime(meeting.start_time)}–${formatTime(meeting.end_time)}`;
  }).join("; ");
}

function meetingLocationText(meetings, fallbackLocation = null) {
  const rows = meetings
    .filter((meeting) => meeting.location)
    .map((meeting) => {
      const days = meeting.days.length ? meeting.days.map((day) => dayLabels[day]).join("/") : "Meeting";
      return `${days}: ${meeting.location}`;
    });
  if (rows.length) return [...new Set(rows)].join("; ");
  return fallbackLocation || "Online / TBA";
}

function professorProfileLink(instructor, metrics, className = "professor-name") {
  const label = escapeHtml(instructor || "Instructor TBA");
  const url = metrics?.profile_url;
  if (!url) return `<span class="${className}">${label}</span>`;
  return `<a class="${className} professor-profile-link" href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer" title="Open RateMyProfessors profile">${label}<span class="external-link-mark" aria-hidden="true">↗</span></a>`;
}

function rmpMetricTone(value, metric) {
  if (value == null || !Number.isFinite(Number(value))) return "neutral";
  const numeric = Number(value);

  if (metric === "quality") {
    if (numeric >= 4) return "good";
    if (numeric >= 2.5) return "mixed";
    return "poor";
  }

  if (metric === "difficulty") {
    if (numeric <= 2) return "good";
    if (numeric <= 3.5) return "mixed";
    return "poor";
  }

  if (metric === "take-again") {
    if (numeric >= 80) return "good";
    if (numeric >= 50) return "mixed";
    return "poor";
  }

  return "neutral";
}

function professorPanel(section) {
  if (!section.instructor) return `<div class="professor-panel"><p class="professor-name">Instructor TBA</p><p class="microcopy">No RateMyProfessors match available.</p></div>`;
  const metrics = section.professor;
  const professorName = professorProfileLink(section.instructor, metrics);
  if (!metrics) return `<div class="professor-panel"><p>${professorName}</p><p class="microcopy">No RateMyProfessors match available.</p></div>`;
  const quality = metrics.rating == null ? "—" : `${metrics.rating.toFixed(1)} / 5`;
  const difficulty = metrics.difficulty == null ? "—" : `${metrics.difficulty.toFixed(1)} / 5`;
  const takeAgain = metrics.would_take_again_percent == null ? "—" : `${Math.round(metrics.would_take_again_percent)}%`;
  return `
    <div class="professor-panel">
      <p>${professorName}</p>
      <p class="rmp-source-label">RateMyProfessors</p>
      <div class="professor-metrics rmp-stat-list">
        <div class="rmp-stat-row"><span>Reviews</span><strong class="rmp-score neutral">${metrics.num_reviews}</strong></div>
        <div class="rmp-stat-row"><span>Quality</span><strong class="rmp-score ${rmpMetricTone(metrics.rating, "quality")}">${quality}</strong></div>
        <div class="rmp-stat-row"><span>Professor Difficulty</span><strong class="rmp-score ${rmpMetricTone(metrics.difficulty, "difficulty")}">${difficulty}</strong></div>
        <div class="rmp-stat-row"><span>Take Again %</span><strong class="rmp-score ${rmpMetricTone(metrics.would_take_again_percent, "take-again")}">${takeAgain}</strong></div>
      </div>
    </div>`;
}

function seatSummary(section) {
  const capacity = section.seat_capacity;
  let enrolled = section.seats_enrolled;
  let available = section.seats_available;

  if (enrolled == null && capacity != null && available != null) {
    enrolled = Math.max(capacity - available, 0);
  }
  if (available == null && capacity != null && enrolled != null) {
    available = Math.max(capacity - enrolled, 0);
  }

  let status = section.seat_status;
  // Seat availability is more useful than a lagging PeopleSoft status label.
  // This makes Waitlist -> Open visible immediately when SDSU reports positive
  // available seats, even if the text status takes another refresh to catch up.
  if (available != null && available > 0) status = "open";
  if (status === "unknown") {
    if (available != null && available > 0) status = "open";
    else if (capacity != null && enrolled != null && enrolled < capacity) status = "open";
    else if (section.waitlist_available != null && section.waitlist_available > 0) status = "waitlist";
    else if (available === 0 || (capacity != null && enrolled != null && enrolled >= capacity)) status = "closed";
  }

  const statusLabel = status === "unknown"
    ? "Not posted"
    : labels[status] || status || "Not posted";
  // CLASSCATALOG_WAITLIST_LIVE_V1: waitlist numerator = available places,
  // denominator = total waitlist capacity (not the classroom capacity).
  const validWaitlist = Number.isInteger(section.waitlist_available)
    && Number.isInteger(section.waitlist_capacity)
    && section.waitlist_capacity > 0
    && section.waitlist_available >= 0
    && section.waitlist_available <= section.waitlist_capacity;
  const primary = status === "waitlist"
    ? (validWaitlist
        ? `${statusLabel} ${section.waitlist_available}/${section.waitlist_capacity}`
        : statusLabel)
    : (capacity != null && available != null
        ? `${statusLabel} ${available}/${capacity}`
        : statusLabel);

  let secondary = "";
  if (status === "open" && available != null) {
    secondary = `${available} seat${available === 1 ? "" : "s"} available`;
  } else if (
    status === "waitlist"
    && section.waitlist_available != null
    && section.waitlist_available > 0
  ) {
    secondary = `${section.waitlist_available} waitlist spot${section.waitlist_available === 1 ? "" : "s"} available`;
  }
  return { primary, secondary, status };
}

function seatFreshnessDetails(updatedAt) {
  if (!updatedAt) {
    return {
      text: state.seatRefreshStatus?.enabled ? "Live update pending" : "Seat update time unavailable",
      tone: "pending",
      title: "Waiting for the live SDSU seat refresher to update this class.",
    };
  }
  const timestamp = Date.parse(updatedAt);
  if (!Number.isFinite(timestamp)) {
    return { text: "Seat update time unavailable", tone: "pending", title: "" };
  }
  const ageSeconds = Math.max(0, (Date.now() - timestamp) / 1000);
  const stale = ageSeconds > state.seatStaleAfterSeconds;
  let ageText;
  if (ageSeconds < 90) {
    ageText = "just now";
  } else if (ageSeconds < 3600) {
    ageText = `${Math.max(1, Math.round(ageSeconds / 60))} min ago`;
  } else if (ageSeconds < 86400) {
    const hours = ageSeconds / 3600;
    ageText = `${hours < 10 ? hours.toFixed(1) : Math.round(hours)} hr ago`;
  } else {
    const days = Math.floor(ageSeconds / 86400);
    ageText = `${days} day${days === 1 ? "" : "s"} ago`;
  }
  return {
    text: stale ? `Stale · updated ${ageText}` : `Updated ${ageText}`,
    tone: stale ? "stale" : "fresh",
    title: `Last live SDSU seat refresh: ${new Date(timestamp).toLocaleString()}`,
  };
}

function seatFreshnessMarkup(section, className = "seat-card-freshness") {
  const freshness = seatFreshnessDetails(section?.seat_updated_at);
  const warning = freshness.tone === "stale" ? `<span aria-hidden="true">⚠</span> ` : "";
  return `<span class="${className} ${freshness.tone}"${freshness.title ? ` title="${escapeHtml(freshness.title)}"` : ""}>${warning}${escapeHtml(freshness.text)}</span>`;
}

function componentSeatSummary(component) {
  return seatSummary(component);
}

function componentProfessorSummary(component) {
  const instructor = component.instructor || "TBA";
  const metrics = component.professor;
  const professorName = professorProfileLink(instructor, metrics, "component-professor-name");
  if (!metrics) {
    return `${professorName}<span class="component-professor-meta">No RateMyProfessors match</span>`;
  }
  const quality = metrics.rating == null ? "—" : `${metrics.rating.toFixed(1)} / 5`;
  const difficulty = metrics.difficulty == null ? "—" : `${metrics.difficulty.toFixed(1)} / 5`;
  const takeAgain = metrics.would_take_again_percent == null ? "—" : `${Math.round(metrics.would_take_again_percent)}%`;
  return `${professorName}<span class="component-professor-meta rmp-component-metrics"><span class="rmp-component-stat"><span>Reviews</span><strong class="rmp-score neutral">${metrics.num_reviews}</strong></span><span class="rmp-component-stat"><span>Quality</span><strong class="rmp-score ${rmpMetricTone(metrics.rating, "quality")}">${quality}</strong></span><span class="rmp-component-stat"><span>Professor Difficulty</span><strong class="rmp-score ${rmpMetricTone(metrics.difficulty, "difficulty")}">${difficulty}</strong></span><span class="rmp-component-stat"><span>Take Again %</span><strong class="rmp-score ${rmpMetricTone(metrics.would_take_again_percent, "take-again")}">${takeAgain}</strong></span></span>`;
}

function componentRows(section) {
  const components = section.linked_components || [];
  if (components.length < 2) return "";
  const rows = components.map((component) => {
    const seats = componentSeatSummary(component);
    const sectionText = component.section_number ? `Section ${component.section_number}` : "";
    return `
      <div class="component-row" role="row">
        <div class="component-class" role="cell">
          <strong class="component-name">${escapeHtml(component.component || "Class")}</strong>
          <span class="component-class-number">Class #${escapeHtml(component.schedule_number)}</span>
          ${sectionText ? `<span class="component-subvalue">${escapeHtml(sectionText)}</span>` : ""}
        </div>
        <div class="component-cell" role="cell">${escapeHtml(meetingText(component.meetings || []))}</div>
        <div class="component-cell" role="cell">${escapeHtml(meetingLocationText(component.meetings || [], component.location))}</div>
        <div class="component-cell component-professor" role="cell">
          <div class="component-professor-copy">${componentProfessorSummary(component)}</div>
        </div>
        <div class="component-cell component-seats" role="cell">
          <span class="component-seat ${escapeHtml(seats.status)}">${escapeHtml(seats.primary)}</span>
          ${seats.secondary ? `<span class="component-subvalue">${escapeHtml(seats.secondary)}</span>` : ""}
          ${seatFreshnessMarkup(component, "component-seat-freshness")}
        </div>
      </div>`;
  }).join("");
  return `
    <div class="component-group" aria-label="Class option components">
      <div class="component-group-toolbar">
        <div class="component-group-title">Class components</div>
      </div>
      <div class="component-table" role="table" aria-label="Classes included in this option">
        <div class="component-header" role="row">
          <div role="columnheader">Class</div>
          <div role="columnheader">Meetings</div>
          <div role="columnheader">Location</div>
          <div role="columnheader">Professor</div>
          <div role="columnheader">Seats</div>
        </div>
        ${rows}
      </div>
    </div>`;
}

function courseCard(section, { tooltipPrefix = "course-description" } = {}) {
  const card = document.createElement("article");
  const grouped = (section.linked_components || []).length > 1;
  card.className = grouped ? "course-card course-card-grouped" : "course-card";
  const seats = seatSummary(section);
  const selectedProgram = document.querySelector("#program").value;
  const selectedCatalogYear = document.querySelector("#catalog-year").value;
  const programTags = selectedProgram
    ? [...new Set(
      section.program_tags
        .filter((tag) => (
          tag.program === selectedProgram
          && (!selectedCatalogYear || tag.catalog_year === selectedCatalogYear)
        ))
        .map((tag) => labels[tag.classification] || tag.classification),
    )]
    : [];

  const singleTags = [
    `<span class="badge ${seats.status}">${escapeHtml(labels[seats.status] || seats.status)}</span>`,
    `<span class="badge">${escapeHtml(labels[section.instruction_mode] || section.instruction_mode)}</span>`,
    ...section.requirement_tags.map((tag) => `<span class="badge">${escapeHtml(tag)}</span>`),
  ];
  programTags.forEach((tag) => singleTags.push(`<span class="badge">${escapeHtml(tag)}</span>`));

  const location = meetingLocationText(section.meetings || [], section.location);
  const description = section.description?.trim() || "Course description is not available yet.";
  const tooltipId = `${tooltipPrefix}-${String(section.id).replace(/[^a-zA-Z0-9_-]/g, "-")}`;
  const seatSecondary = seats.secondary
    ? `<span class="data-subvalue">${escapeHtml(seats.secondary)}</span>`
    : "";
  const seatFreshness = seatFreshnessMarkup(section);
  const componentLabel = section.component ? `${section.component} · ` : "";
  const groupedMeta = grouped
    ? `${section.option_number ? `Option ${section.option_number} · ` : ""}${section.linked_components.length} class components · ${escapeHtml(section.units_text || String(section.units))} units · ${escapeHtml(labels[section.grading] || section.grading)}`
    : `${escapeHtml(componentLabel)}Section ${escapeHtml(section.section_number || "—")} · Schedule #${escapeHtml(section.schedule_number)} · ${escapeHtml(section.units_text || String(section.units))} units · ${escapeHtml(labels[section.grading] || section.grading)}`;

  const groupedTags = [
    `<span class="badge ${seats.status}">${escapeHtml(labels[seats.status] || seats.status)}</span>`,
    `<span class="badge">${escapeHtml(labels[section.instruction_mode] || section.instruction_mode)}</span>`,
    ...section.requirement_tags.map((tag) => `<span class="badge">${escapeHtml(tag)}</span>`),
  ];

  const groupedSharedInfo = `
    <div class="shared-course-info">
      <p class="shared-course-title">Shared course information</p>
      <div class="schedule-grid grouped-shared-grid">
        <div><span class="data-label">Prerequisites</span><span class="data-value">${escapeHtml(section.prerequisite_text || "None listed")}</span></div>
        <div><span class="data-label">Campus</span><span class="data-value">${escapeHtml(section.campus)}</span></div>
        <div><span class="data-label">Term</span><span class="data-value">${escapeHtml(section.term)}</span></div>
      </div>
    </div>`;

  const singleGrid = `
    <div class="schedule-grid">
      <div><span class="data-label">Term</span><span class="data-value">${escapeHtml(section.term)}</span></div>
      <div><span class="data-label">Meetings</span><span class="data-value">${escapeHtml(meetingText(section.meetings))}</span></div>
      <div><span class="data-label">Seats</span><span class="data-value seat-value">${escapeHtml(seats.primary)}</span>${seatSecondary}${seatFreshness}</div>
      <div><span class="data-label">Campus</span><span class="data-value">${escapeHtml(section.campus)}</span></div>
      <div><span class="data-label">Prerequisites</span><span class="data-value">${escapeHtml(section.prerequisite_text || "None listed")}</span></div>
      <div><span class="data-label">Location</span><span class="data-value">${escapeHtml(location)}</span></div>
    </div>`;

  card.innerHTML = `
    <div>
      <div class="course-card-heading-row${grouped ? " is-grouped" : ""}">
        <div class="course-top">
          <div class="course-code-wrap">
            <p class="course-code">${escapeHtml(section.course_code)}</p>
            <button class="course-info" type="button" aria-label="Description for ${escapeHtml(section.course_code)}" aria-describedby="${tooltipId}">
              <span aria-hidden="true">i</span>
              <span id="${tooltipId}" class="course-tooltip" role="tooltip">${escapeHtml(description)}</span>
            </button>
            <button class="course-favorite" type="button" aria-label="Add ${escapeHtml(section.course_code)} ${escapeHtml(section.title)} to favorites" aria-pressed="false">
              <svg class="favorite-star-icon" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                <path d="M12 2.75l2.77 5.61 6.19.9-4.48 4.37 1.06 6.17L12 16.88 6.46 19.8l1.06-6.17-4.48-4.37 6.19-.9L12 2.75z"></path>
              </svg>
            </button>
          </div>
          <div>
            <h3>${escapeHtml(section.title)}</h3>
            <p class="course-meta">${groupedMeta}</p>
          </div>
        </div>
        ${grouped ? `<div class="grouped-schedule-side">${scheduleActionButtonMarkup()}</div>` : ""}
      </div>
      ${grouped ? `<div class="badges grouped-badges">${groupedTags.join("")}</div>${componentRows(section)}` : ""}
      ${grouped ? groupedSharedInfo : `<div class="badges">${singleTags.join("")}</div>${singleGrid}`}
    </div>
    ${grouped ? "" : `<div class="course-side-panel">${scheduleActionButtonMarkup()}${professorPanel(section)}</div>`}
  `;
  const favoriteButton = card.querySelector(".course-favorite");
  if (favoriteButton) {
    favoriteButton.dataset.favoriteKey = sectionFavoriteKey(section);
    setFavoriteButtonState(favoriteButton, section);
    favoriteButton.addEventListener("click", () => toggleFavorite(section));
  }
  wireScheduleButtons(card, section);
  return card;
}

function renderFavoritesPage() {
  const list = document.querySelector("#favorites-list");
  const empty = document.querySelector("#favorites-empty");
  if (!list || !empty) return;
  list.replaceChildren();
  const favorites = favoriteSections().sort((left, right) =>
    String(left.course_code).localeCompare(String(right.course_code), undefined, { numeric: true })
    || String(left.section_number || "").localeCompare(String(right.section_number || ""), undefined, { numeric: true })
  );
  empty.hidden = favorites.length > 0;
  favorites.forEach((section) => list.appendChild(courseCard(section)));
}

function adminNumber(value) {
  const numeric = Number(value);
  return Number.isFinite(numeric) ? numeric.toLocaleString() : "—";
}

function adminPercent(value) {
  const numeric = Number(value);
  return Number.isFinite(numeric) ? `${numeric.toFixed(1)}%` : "—";
}

function adminDate(value) {
  if (!value) return "Not available";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return String(value);
  return parsed.toLocaleString();
}

function adminBytes(value) {
  const bytes = Number(value);
  if (!Number.isFinite(bytes) || bytes <= 0) return "—";
  const units = ["B", "KB", "MB", "GB"];
  let amount = bytes;
  let index = 0;
  while (amount >= 1024 && index < units.length - 1) {
    amount /= 1024;
    index += 1;
  }
  return `${amount >= 10 || index === 0 ? amount.toFixed(0) : amount.toFixed(1)} ${units[index]}`;
}

function adminMetric(label, value, { tone = "", note = "" } = {}) {
  return `<div class="admin-metric ${tone ? `admin-metric-${tone}` : ""}">
    <span class="admin-metric-label">${escapeHtml(label)}</span>
    <strong class="admin-metric-value">${escapeHtml(String(value))}</strong>
    ${note ? `<span class="admin-metric-note">${escapeHtml(note)}</span>` : ""}
  </div>`;
}

function renderAdminProfessorOverrides(professors) {
  const overrides = Array.isArray(professors.manual_overrides)
    ? professors.manual_overrides
    : [];
  const badge = document.querySelector("#admin-professor-override-count");
  if (badge) {
    badge.textContent = overrides.length
      ? `${adminNumber(overrides.length)} saved`
      : "None";
    badge.className = `admin-health-badge ${overrides.length ? "is-good" : ""}`;
  }

  const refreshRunning = Boolean(professors.refresh?.running);
  const available = Boolean(professors.manual_matching_enabled)
    && !professors.manual_matching_error
    && !refreshRunning;
  const instructorInput = document.querySelector("#admin-professor-instructor-input");
  const profileInput = document.querySelector("#admin-professor-profile-input");
  const saveButton = document.querySelector("#admin-professor-override-save");
  [instructorInput, profileInput, saveButton].forEach((control) => {
    if (control) control.disabled = !available;
  });
  const result = document.querySelector("#admin-professor-override-result");
  if (!available && !refreshRunning && result) {
    result.textContent = professors.manual_matching_error
      ? "The professor ratings cache could not be read safely."
      : "Configure the professor ratings cache before adding manual matches.";
    result.className = "admin-seat-refresh-result is-error";
  }

  const table = document.querySelector("#admin-professor-overrides");
  if (!table) return;
  table.innerHTML = overrides.length
    ? overrides.map((record) => {
        const metrics = record.metrics || {};
        const profileUrl = metrics.profile_url || "";
        const profileLabel = record.rmp_name || `Professor ${metrics.external_id || ""}`;
        const profile = profileUrl
          ? `<a href="${escapeHtml(profileUrl)}" target="_blank" rel="noopener noreferrer">${escapeHtml(profileLabel)} ↗</a>`
          : escapeHtml(profileLabel);
        const rating = metrics.rating == null ? "—" : Number(metrics.rating).toFixed(1);
        const difficulty = metrics.difficulty == null ? "—" : Number(metrics.difficulty).toFixed(1);
        const reviews = adminNumber(metrics.num_reviews || 0);
        return `<tr>
          <td><strong>${escapeHtml(record.name || "Unknown instructor")}</strong><span>${escapeHtml((record.course_codes || []).join(", ") || "No active course")}</span></td>
          <td>${profile}<span>${escapeHtml(record.rmp_department || "Department unavailable")}</span></td>
          <td>${escapeHtml(`${rating} quality · ${difficulty} difficulty · ${reviews} reviews`)}</td>
          <td>${escapeHtml(adminDate(record.updated_at || record.created_at))}</td>
          <td><div class="admin-professor-override-actions">
            <button class="admin-refresh" type="button" data-edit-professor="${escapeHtml(record.name || "")}" data-edit-profile="${escapeHtml(profileUrl || metrics.external_id || "")}">Change</button>
            <button class="admin-refresh admin-professor-override-remove" type="button" data-delete-professor="${escapeHtml(record.name || "")}">Remove</button>
          </div></td>
        </tr>`;
      }).join("")
    : '<tr><td class="admin-seat-failure-empty" colspan="5">No manual professor matches have been saved.</td></tr>';

  table.querySelectorAll("[data-edit-professor]").forEach((button) => {
    button.addEventListener("click", () => editAdminProfessorOverride(
      button.dataset.editProfessor,
      button.dataset.editProfile,
    ));
  });
  table.querySelectorAll("[data-delete-professor]").forEach((button) => {
    button.addEventListener("click", () => deleteAdminProfessorOverride(
      button.dataset.deleteProfessor,
      button,
    ));
  });
}

function renderAdminOperations(data) {
  const operations = data?.operations || {};
  const seats = data?.seat_refresh || {};
  const professors = data?.professors || {};

  const metrics = document.querySelector("#admin-operations-metrics");
  if (metrics) {
    const change = operations.section_count_change;
    const hasChange = change != null && Number.isFinite(Number(change));
    const changeLabel = hasChange
      ? `${Number(change) > 0 ? "+" : ""}${adminNumber(change)}`
      : "No prior snapshot";
    metrics.innerHTML = [
      adminMetric("Latest published scrape", operations.latest_published_at ? adminDate(operations.latest_published_at) : "Unavailable"),
      adminMetric("Incomplete subjects", adminNumber(operations.incomplete_subjects || 0), { tone: operations.incomplete_subjects ? "bad" : "good" }),
      adminMetric("Section-count change", changeLabel, { tone: Number(change) < 0 ? "warning" : "" }),
      adminMetric("New subjects", adminNumber((operations.subjects_added || []).length), { tone: (operations.subjects_added || []).length ? "good" : "" }),
      adminMetric("Removed subjects", adminNumber((operations.subjects_removed || []).length), { tone: (operations.subjects_removed || []).length ? "warning" : "good" }),
      adminMetric("Stale seat records", adminNumber(seats.stale_cached_sections || 0), { tone: seats.stale_cached_sections ? "warning" : "good" }),
      adminMetric("Professor matching failures", adminNumber(professors.unmatched || 0), { tone: professors.unmatched ? "warning" : "good" }),
    ].join("");
  }

  const note = document.querySelector("#admin-operations-note");
  if (note) {
    const parts = [];
    if (operations.incomplete_subjects_note) parts.push(operations.incomplete_subjects_note);
    if (operations.previous_snapshot) parts.push(`Comparison snapshot: ${operations.previous_snapshot}`);
    note.textContent = parts.join(" · ");
  }

  const termCoverage = document.querySelector("#admin-term-coverage");
  if (termCoverage) {
    termCoverage.replaceChildren();
    (operations.term_coverage || []).forEach((item) => {
      const row = document.createElement("div");
      row.className = "admin-ops-row";
      const label = document.createElement("strong");
      label.textContent = item.term || "Unknown term";
      const value = document.createElement("span");
      const hasDelta = item.change != null && Number.isFinite(Number(item.change));
      const delta = hasDelta
        ? ` · ${Number(item.change) >= 0 ? "+" : ""}${adminNumber(item.change)} vs previous snapshot`
        : "";
      value.textContent = `${adminNumber(item.sections)} sections${delta}`;
      row.append(label, value);
      termCoverage.appendChild(row);
    });
  }

  const subjectChanges = document.querySelector("#admin-subject-changes");
  if (subjectChanges) {
    subjectChanges.replaceChildren();
    const groups = [
      ["New subjects", operations.subjects_added || [], "is-good"],
      ["Removed subjects", operations.subjects_removed || [], "is-warning"],
    ];
    groups.forEach(([title, values, className]) => {
      const group = document.createElement("div");
      group.className = "admin-ops-change-group";
      const heading = document.createElement("strong");
      heading.textContent = title;
      group.appendChild(heading);
      if (!values.length) {
        const none = document.createElement("span");
        none.textContent = "None";
        group.appendChild(none);
      } else {
        const chips = document.createElement("div");
        chips.className = "admin-ops-chip-list";
        values.forEach((value) => {
          const chip = document.createElement("span");
          chip.className = `admin-ops-chip ${className}`;
          chip.textContent = value;
          chips.appendChild(chip);
        });
        group.appendChild(chips);
      }
      subjectChanges.appendChild(group);
    });
  }

  const failures = document.querySelector("#admin-professor-match-failures");
  if (failures) {
    failures.replaceChildren();
    const unmatched = Array.isArray(professors.unmatched_instructors) ? professors.unmatched_instructors : [];
    if (!unmatched.length) {
      const allMatched = document.createElement("p");
      allMatched.className = "admin-note";
      allMatched.textContent = "No unmatched active instructors.";
      failures.appendChild(allMatched);
    } else {
      unmatched.slice(0, 100).forEach((item) => {
        const row = document.createElement("div");
        row.className = "admin-professor-failure-row";
        const name = document.createElement("strong");
        name.textContent = item.name || "Unknown instructor";
        const courses = document.createElement("span");
        courses.textContent = (item.course_codes || []).join(", ") || "No active course code";
        row.append(name, courses);
        failures.appendChild(row);
      });
    }
  }
}

// CLASSCATALOG_REMOVAL_REVIEW_V1: deletion is never automatic.
async function loadRemovalReview() {
  if (!state.adminAuthenticated || window.location.hash !== "#admin") return;
  const tbody = document.querySelector("#admin-removal-list");
  if (!tbody) return;
  try {
    const data = await fetchJson("/api/admin/removals", { cache: "no-store" },
      { fallbackMessage: "Flagged classes could not be loaded.", allowDetail: true });
    const items = Array.isArray(data.items) ? data.items : [];
    // Legacy auto-hide history (only present when explicitly enabled).
    const result = document.querySelector("#admin-removal-result");
    const recent = Array.isArray(data.recent_auto_hides) ? data.recent_auto_hides : [];
    if (result && recent.length && !result.textContent.includes("Dismissed")) {
      const latest = recent[0];
      result.className = "admin-seat-refresh-result is-success";
      result.textContent = `Automatically hidden ${latest.course_code} class #${latest.class_number} (${latest.term}). Original dataset preserved.`;
    }
    // CLASSCATALOG_VISIBILITY_OVERLAY_V1: restore controls for confirmed hidden physical sections.
    const hiddenBody = document.querySelector("#admin-removal-hidden-list");
    const hiddenItems = Array.isArray(data.hidden_items) ? data.hidden_items : [];
    if (hiddenBody) hiddenBody.innerHTML = hiddenItems.length ? hiddenItems.map((item) => {
      const sourceLink = item.source_url
        ? `<a href="${escapeHtml(item.source_url)}" target="_blank" rel="noopener noreferrer">Open SDSU Source</a>` : "";
      return `<tr data-removal-key="${escapeHtml(item.key)}"><td>${escapeHtml(item.term)} · ${escapeHtml(item.course_code)}${sourceLink ? `<small class="removal-evidence">${sourceLink}</small>` : ""}</td><td>${escapeHtml(item.class_number)}</td><td>${escapeHtml(item.hidden_at)}</td><td><button class="admin-refresh" data-removal-action="unhide">Unhide class</button></td></tr>`;
    }).join("") : '<tr><td colspan="4">No hidden classes.</td></tr>';
    // INVENTORY_SYNC_REPORT_ONLY_V2: per-semester downloadable key files.
    const targets = Array.isArray(data.rescrape_targets) ? data.rescrape_targets : [];
    const targetBody = document.querySelector("#admin-removal-rescrape-list");
    if (targetBody) targetBody.innerHTML = targets.length ? targets.map((row) =>
      `<tr><td>${escapeHtml(row.term)} · ${escapeHtml(row.course_code)}</td>` +
      `<td>${escapeHtml((row.class_numbers || []).join(", ") || "New section(s) detected")}</td>` +
      `<td>${escapeHtml((row.signals || []).join(", "))}</td>` +
      `<td><code>${escapeHtml(row.course_key)}</code></td></tr>`
    ).join("") : '<tr><td colspan="4">No hidden or missing-grid courses to rescrape.</td></tr>';
    const exports = document.querySelector("#admin-removal-rescrape-exports");
    if (exports) {
      exports.replaceChildren();
      const byTerm = new Map();
      targets.forEach((row) => {
        if (!byTerm.has(row.term)) byTerm.set(row.term, new Set());
        byTerm.get(row.term).add(row.course_key);
      });
      byTerm.forEach((keys, term) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "admin-refresh";
        button.textContent = `Export ${term} keys (${keys.size})`;
        button.addEventListener("click", () => {
          const payload = JSON.stringify([...keys].sort(), null, 2) + "\n";
          const blob = new Blob([payload], { type: "application/json" });
          const url = URL.createObjectURL(blob);
          const link = document.createElement("a");
          link.href = url;
          link.download = `classcatalog-rescrape-${term.toLowerCase().replace(/[^a-z0-9]+/g, "-")}.json`;
          document.body.appendChild(link);
          link.click();
          link.remove();
          window.setTimeout(() => URL.revokeObjectURL(url), 1000);
        });
        exports.appendChild(button);
      });
    }
    tbody.innerHTML = items.length ? items.map((item) => {
      const label = `${item.term} · ${item.course_codes?.join(", ") || item.course_code}`;
      // CLASSCATALOG_REMOVAL_SOURCE_LINK_V1: official link mirrors Seat Refresh Failures.
      const sourceLink = item.source_url
        ? `<a href="${escapeHtml(item.source_url)}" target="_blank" rel="noopener noreferrer">Open SDSU Source</a>`
        : "";
      const evidence = item.missing_class_number_failure
        ? "Missing expected class numbers in recent seat refresh"
        : "Stale seat update";
      const age = item.seat_age_hours == null ? "Never updated" : `${Math.round(item.seat_age_hours)} hours ago`;
      const status = item.crosslisted ? "Cross-listed: review separately"
        : item.status === "confirmed_missing" ? "Confirmed missing (2 checks)"
        : item.status === "checking" ? "Checking SDSU…"
        : item.status === "still_present" ? "Still listed on SDSU"
        : item.status === "inconclusive" ? "Inconclusive — retry"
        : item.status === "suspected" ? "Suspected removal" : "Needs verification";
      const verify = !item.crosslisted && item.status !== "checking"
        ? `<button class="admin-refresh" data-removal-action="verify">Verify SDSU</button>` : "";
      // Prefer targeted rescraping to rebuilding the live index by hiding.
      const del = "";
      return `<tr data-removal-key="${escapeHtml(item.key)}">
        <td><strong>${escapeHtml(label)}</strong><small class="removal-evidence">${escapeHtml(evidence)}</small>${sourceLink ? `<small class="removal-evidence">${sourceLink}</small>` : ""}</td>
        <td>${escapeHtml(item.class_number)}</td>
        <td>${escapeHtml(age)}</td>
        <td><span class="${item.can_delete ? "removal-confirmed" : ""}">${escapeHtml(status)}</span>${item.error ? `<small class="removal-evidence">${escapeHtml(item.error)}</small>` : ""}</td>
        <td><div class="removal-actions">${verify}${del}<button class="admin-refresh" data-removal-action="dismiss">Dismiss</button></div></td>
      </tr>`;
    }).join("") : '<tr><td colspan="5">No stale or suspicious classes found.</td></tr>';
    tbody.querySelectorAll("[data-removal-action]").forEach((button) => {
      button.addEventListener("click", () => changeRemovalReview(button));
    });
    document.querySelectorAll("#admin-removal-hidden-list [data-removal-action]").forEach((button) => {
      button.addEventListener("click", () => changeRemovalReview(button));
    });
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="5">${escapeHtml(safeErrorMessage(err, "Unable to load flagged classes."))}</td></tr>`;
  }
}

async function changeRemovalReview(button) {
  const row = button.closest("tr[data-removal-key]");
  const key = row?.dataset.removalKey;
  const action = button.dataset.removalAction;
  const result = document.querySelector("#admin-removal-result");
  if (!key || !["verify", "hide", "unhide", "dismiss"].includes(action)) return;
  if (action === "hide" && !window.confirm(`Hide class ${key} from ClassCatalog? sections.json will be preserved.`)) return;
  button.disabled = true;
  try {
    const payload = await fetchJson(`/api/admin/removals/${action}`, {
      method: "POST", cache: "no-store", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key }),
    }, { fallbackMessage: "Removal action failed.", allowDetail: true });
    if (result) {
      result.className = "admin-seat-refresh-result is-success";
      result.textContent = action === "verify" ? "Fresh SDSU verification started. Results will appear here shortly."
        : action === "dismiss" ? `Dismissed ${key} until the server restarts.`
        : action === "hide" ? `Hidden ${key}. Original sections.json preserved.` : `Unhidden ${key}. Class restored to public listings.`;
    }
    if (action === "hide" || action === "unhide") { await loadAdminHealth(); await loadRemovalReview(); await refreshHiddenFavoriteVisibility(); }
    else await loadRemovalReview();
  } catch (err) {
    if (result) {
      result.className = "admin-seat-refresh-result is-error";
      result.textContent = safeErrorMessage(err, "Removal action failed.");
    }
  } finally { if (button.isConnected) button.disabled = false; }
}

function renderAdminHealth(data) {
  state.adminHealth = data;
  const dashboard = document.querySelector("#admin-dashboard");
  if (!dashboard) return;
  dashboard.hidden = false;

  const passed = data?.status === "passed";
  const statusText = document.querySelector("#admin-status-text");
  const statusDot = document.querySelector("#admin-status-dot");
  const checkedAt = document.querySelector("#admin-checked-at");
  if (statusText) statusText.textContent = passed ? "Coverage audit passed" : "Coverage audit failed";
  if (statusDot) statusDot.className = `admin-status-dot ${passed ? "is-good" : "is-bad"}`;
  if (checkedAt) checkedAt.textContent = `Checked ${adminDate(data?.checked_at)}`;

  renderAdminOperations(data);
  renderAdminAnnouncementHistory();
  void loadRemovalReview();

  const seats = data?.seat_refresh || {};
  const seatMetrics = document.querySelector("#admin-seat-metrics");
  if (seatMetrics) {
    const staleMinutes = Number(seats.stale_after_seconds) / 60;
    const priorityMinutes = Number(seats.priority_interval_seconds) / 60;
    seatMetrics.innerHTML = [
      adminMetric("Service", seats.enabled ? (seats.running ? "Running" : "Stopped") : "Unavailable", { tone: seats.running ? "good" : "warning" }),
      adminMetric("Course pages", adminNumber(seats.refreshable_course_pages)),
      adminMetric("Cached sections", adminNumber(seats.cached_sections)),
      adminMetric("Fresh cached", adminNumber(seats.fresh_cached_sections), { tone: "good" }),
      adminMetric("Stale cached", adminNumber(seats.stale_cached_sections), { tone: seats.stale_cached_sections ? "warning" : "good" }),
      adminMetric("Priority pages", adminNumber(seats.priority_sources)),
      adminMetric("Successful refreshes", adminNumber(seats.successful_course_refreshes), { tone: "good" }),
      adminMetric("Failed refreshes", adminNumber(seats.failed_course_refreshes), { tone: seats.failed_course_refreshes ? "warning" : "good" }),
      adminMetric("Requests", adminNumber(seats.requests_completed)),
      adminMetric("Manual queue", adminNumber(seats.manual_refresh_pending)),
      adminMetric("Browser poll", `${adminNumber(seats.browser_poll_seconds)} sec`),
      adminMetric("Priority cadence", Number.isFinite(priorityMinutes) ? `${priorityMinutes.toFixed(priorityMinutes % 1 ? 1 : 0)} min` : "—"),
      adminMetric("Stale warning", Number.isFinite(staleMinutes) ? `${staleMinutes.toFixed(staleMinutes % 1 ? 1 : 0)} min` : "—"),
      adminMetric("Request delay", `${adminNumber(seats.request_delay_seconds)} sec`),
      adminMetric("Cooling down", adminNumber(seats.cooldown_sources)),
      adminMetric("Recent request avg", seats.recent_duration_avg_seconds == null ? "—" : `${adminNumber(seats.recent_duration_avg_seconds)} sec`),
      adminMetric("Recent request p95", seats.recent_duration_p95_seconds == null ? "—" : `${adminNumber(seats.recent_duration_p95_seconds)} sec`),
      adminMetric("Slow attempts (20s+)", adminNumber(seats.slow_refresh_attempts)),
    ].join("");
  }
  // SEAT_REFRESH_PATCH_3: per-term freshness for the administrator only.
  const seatTermBody = document.querySelector("#admin-seat-term-body");
  if (seatTermBody) {
    const rows = Array.isArray(seats.semester_freshness) ? seats.semester_freshness : [];
    seatTermBody.innerHTML = rows.length ? rows.map((item) => `<tr>
      <td>${escapeHtml(item.term || "Unknown")}</td>
      <td>${escapeHtml(adminNumber(item.source_pages))}</td>
      <td>${escapeHtml(adminNumber(item.fresh_cached_sections))} / ${escapeHtml(adminNumber(item.refreshable_sections))} (${escapeHtml(adminNumber(item.fresh_percent))}%)</td>
      <td>${escapeHtml(adminNumber(item.stale_cached_sections))}</td>
      <td>${escapeHtml(adminNumber(item.uncached_sections))}</td>
      <td>${escapeHtml(adminNumber(item.source_pages_successful_since_start))} / ${escapeHtml(adminNumber(item.source_pages))}</td>
      <td>${escapeHtml(adminNumber(item.failures_since_start))}</td>
    </tr>`).join("") : '<tr><td colspan="7">No refreshable classes available.</td></tr>';
  }
  const seatNote = document.querySelector("#admin-seat-note");
  if (seatNote) {
    const last = seats.last_success_at ? `Last success ${adminDate(seats.last_success_at)}` : "No live seat refresh completed yet";
    const cycle = seats.last_full_cycle_at ? ` · Last full sweep ${adminDate(seats.last_full_cycle_at)}` : "";
    const course = seats.last_course ? ` · Last course ${seats.last_course}` : "";
    const error = seats.last_error ? ` · Last error: ${seats.last_error}` : "";
    seatNote.textContent = `${last}${cycle}${course}${error}`;
  }
  const seatRefreshButton = document.querySelector("#admin-seat-refresh-now");
  if (seatRefreshButton) seatRefreshButton.disabled = !seats.enabled || !seats.running;
  const seatCourseInput = document.querySelector("#admin-seat-course-input");
  const seatCourseButton = document.querySelector("#admin-seat-refresh-course");
  const courseRefreshUnavailable = !seats.enabled || !seats.running;
  if (seatCourseInput) seatCourseInput.disabled = courseRefreshUnavailable;
  if (seatCourseButton) seatCourseButton.disabled = courseRefreshUnavailable;

  const seatFailures = Array.isArray(seats.seat_failures) ? seats.seat_failures : [];
  const unresolvedSeatFailures = seatFailures.filter((item) => !item.resolved).length;
  const seatFailureBadge = document.querySelector("#admin-seat-failure-count");
  if (seatFailureBadge) {
    seatFailureBadge.textContent = seatFailures.length
      ? `${adminNumber(unresolvedSeatFailures)} unresolved · ${adminNumber(seatFailures.length)} retained`
      : "None";
    seatFailureBadge.className = `admin-health-badge ${unresolvedSeatFailures ? "is-bad" : "is-good"}`;
  }
  const seatFailureList = document.querySelector("#admin-seat-failures");
  if (seatFailureList) {
    seatFailureList.innerHTML = seatFailures.length
      ? seatFailures.map((item) => {
          const courseCode = item.course_code || "Unknown course";
          const courseCodes = Array.isArray(item.course_codes) ? item.course_codes.join(", ") : courseCode;
          const sourceLink = item.source_url
            ? `<a href="${escapeHtml(item.source_url)}" target="_blank" rel="noopener noreferrer">Open SDSU source</a>`
            : "";
          const statusClass = item.resolved ? "is-recovered" : "is-unresolved";
          const statusLabel = item.resolved ? "Recovered" : "Unresolved";
          return `<tr>
            <td><div class="admin-seat-failure-course"><strong>${escapeHtml(courseCodes)}</strong>${sourceLink}</div></td>
            <td>${escapeHtml(adminDate(item.last_failed_at))}</td>
            <td class="admin-seat-failure-error"><strong>${escapeHtml(item.error_type || "Error")}</strong>: ${escapeHtml(item.detail || "No additional detail")}</td>
            <td>${escapeHtml(adminNumber(item.occurrences || 1))}</td>
            <td><span class="admin-seat-failure-status ${statusClass}">${statusLabel}</span></td>
            <td><button class="admin-refresh admin-seat-failure-retry" type="button" data-retry-course="${escapeHtml(courseCode)}" ${courseRefreshUnavailable ? "disabled" : ""}>Retry</button></td>
          </tr>`;
        }).join("")
      : '<tr><td class="admin-seat-failure-empty" colspan="6">No seat-refresh failures have been retained since this server started.</td></tr>';
    seatFailureList.querySelectorAll("[data-retry-course]").forEach((button) => {
      button.addEventListener("click", () => retrySeatFailureCourse(button.dataset.retryCourse, button));
    });
  }

  const coverage = data?.coverage || {};
  const coverageBadge = document.querySelector("#admin-coverage-badge");
  if (coverageBadge) {
    coverageBadge.textContent = passed ? "Passed" : "Failed";
    coverageBadge.className = `admin-health-badge ${passed ? "is-good" : "is-bad"}`;
  }
  const coverageMetrics = document.querySelector("#admin-coverage-metrics");
  if (coverageMetrics) {
    coverageMetrics.innerHTML = [
      adminMetric("Physical sections", adminNumber(coverage.physical_sections)),
      adminMetric("Accounted", adminNumber(coverage.accounted_physical_sections), { tone: coverage.unaccounted_physical_sections === 0 ? "good" : "" }),
      adminMetric("Unaccounted", adminNumber(coverage.unaccounted_physical_sections), { tone: coverage.unaccounted_physical_sections === 0 ? "good" : "bad" }),
      adminMetric("Displayed options", adminNumber(coverage.displayed_options)),
      adminMetric("Standalone physical", adminNumber(coverage.standalone_physical_sections)),
      adminMetric("Grouped physical", adminNumber(coverage.grouped_component_physical_sections)),
      adminMetric("Option memberships", adminNumber(coverage.physical_option_memberships)),
      adminMetric("Duplicate memberships", adminNumber(coverage.duplicate_option_memberships)),
    ].join("");
  }

  const unaccounted = document.querySelector("#admin-unaccounted");
  const examples = Array.isArray(coverage.unaccounted_examples) ? coverage.unaccounted_examples : [];
  if (unaccounted) {
    unaccounted.hidden = examples.length === 0;
    unaccounted.innerHTML = examples.length
      ? `<strong>Unaccounted examples</strong><ul>${examples.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>`
      : "";
  }

  const inventory = data?.inventory || {};
  const inventoryMetrics = document.querySelector("#admin-inventory-metrics");
  if (inventoryMetrics) {
    inventoryMetrics.innerHTML = [
      adminMetric("Course-section listings", adminNumber(inventory.course_section_listings)),
      adminMetric("Physical sections", adminNumber(inventory.physical_sections)),
      adminMetric("Enrollment options", adminNumber(inventory.displayed_options)),
      adminMetric("Course offerings", adminNumber(inventory.courses)),
      adminMetric("Subjects", adminNumber(inventory.subjects)),
      adminMetric("Terms", adminNumber(inventory.terms)),
    ].join("");
  }

  const professors = data?.professors || {};
  const rmpMetrics = document.querySelector("#admin-rmp-metrics");
  if (rmpMetrics) {
    rmpMetrics.innerHTML = [
      adminMetric("Named instructors", adminNumber(professors.instructors)),
      adminMetric("RMP matched", adminNumber(professors.matched), { tone: "good" }),
      adminMetric("RMP unmatched", adminNumber(professors.unmatched), { tone: professors.unmatched ? "warning" : "good" }),
      adminMetric("Match rate", adminPercent(professors.match_rate)),
      adminMetric("Cached records", adminNumber(professors.cached_rating_records)),
    ].join("");
  }
  const rmpProgress = document.querySelector("#admin-rmp-progress span");
  if (rmpProgress) {
    const rate = Math.max(0, Math.min(100, Number(professors.match_rate) || 0));
    rmpProgress.style.width = `${rate}%`;
  }
  const sync = professors.sync || {};
  const syncNote = document.querySelector("#admin-rmp-sync");
  if (syncNote) {
    syncNote.textContent = sync.generated_at
      ? `Last sync ${adminDate(sync.generated_at)} · ${adminNumber(sync.matched)} matched · ${adminNumber(sync.unmatched)} unmatched · ${adminNumber(sync.errors)} errors`
      : "No RateMyProfessors sync metadata available.";
  }
  const ratingsRefresh = professors.refresh || {};
  const activeInstructors = Array.isArray(professors.active_instructors)
    ? professors.active_instructors
    : [];
  const refreshOptions = document.querySelector("#admin-professor-refresh-options");
  if (refreshOptions) {
    refreshOptions.innerHTML = activeInstructors
      .map((item) => `<option value="${escapeHtml(item.name || "")}">${escapeHtml((item.course_codes || []).join(", "))}</option>`)
      .join("");
  }
  const refreshAllButton = document.querySelector("#admin-professor-refresh-all");
  const refreshOneInput = document.querySelector("#admin-professor-refresh-input");
  const refreshOneButton = document.querySelector("#admin-professor-refresh-one");
  const refreshUnavailable = !ratingsRefresh.enabled || ratingsRefresh.running;
  if (refreshAllButton) refreshAllButton.disabled = refreshUnavailable;
  if (refreshOneInput) refreshOneInput.disabled = refreshUnavailable;
  if (refreshOneButton) refreshOneButton.disabled = refreshUnavailable;

  const refreshStatus = document.querySelector("#admin-professor-refresh-status");
  if (refreshStatus) {
    if (ratingsRefresh.running) {
      const target = ratingsRefresh.scope === "one" && ratingsRefresh.instructor_name
        ? ratingsRefresh.instructor_name
        : "all active instructors";
      refreshStatus.textContent = `RateMyProfessors refresh is running for ${target}. Started ${adminDate(ratingsRefresh.started_at)}.`;
    } else if (ratingsRefresh.last_error) {
      refreshStatus.textContent = `Last RateMyProfessors refresh failed: ${ratingsRefresh.last_error}`;
    } else if (ratingsRefresh.completed_at) {
      const partial = Number(ratingsRefresh.last_exit_code) !== 0;
      const changed = adminNumber(ratingsRefresh.updated_section_listings || 0);
      refreshStatus.textContent = partial
        ? `Last refresh completed with source errors ${adminDate(ratingsRefresh.completed_at)}. ${changed} section listings were reloaded.`
        : `Last refresh completed ${adminDate(ratingsRefresh.completed_at)}. ${changed} section listings were reloaded.`;
    } else {
      refreshStatus.textContent = ratingsRefresh.enabled
        ? "No Admin-triggered RateMyProfessors refresh has run since this server started."
        : "RateMyProfessors refresh is not configured.";
    }
  }
  if (ratingsRefresh.running && !state.adminProfessorRefreshPollTimer) {
    state.adminProfessorRefreshPollTimer = window.setTimeout(async () => {
      state.adminProfessorRefreshPollTimer = null;
      if (state.adminAuthenticated && window.location.hash === "#admin") await loadAdminHealth();
    }, 1500);
  } else if (!ratingsRefresh.running && state.adminProfessorRefreshPollTimer) {
    window.clearTimeout(state.adminProfessorRefreshPollTimer);
    state.adminProfessorRefreshPollTimer = null;
  }
  renderAdminProfessorOverrides(professors);

  const completeness = data?.completeness || {};
  const completenessMetrics = document.querySelector("#admin-completeness-metrics");
  if (completenessMetrics) {
    const missingInstructor = Number(completeness.physical_sections_missing_instructor) || 0;
    const missingLocation = Number(completeness.physical_sections_missing_location) || 0;
    const missingMeetings = Number(completeness.physical_sections_missing_meetings) || 0;
    completenessMetrics.innerHTML = [
      adminMetric("Missing instructor", adminNumber(missingInstructor), { tone: missingInstructor ? "warning" : "good", note: "physical sections" }),
      adminMetric("Missing location", adminNumber(missingLocation), { tone: missingLocation ? "warning" : "good", note: "physical sections" }),
      adminMetric("No meeting rows", adminNumber(missingMeetings), { tone: missingMeetings ? "warning" : "good", note: "physical sections" }),
    ].join("");
  }
  const tbaRefreshButton = document.querySelector("#admin-instructor-refresh-tba");
  if (tbaRefreshButton) {
    const seatRefresh = data?.seat_refresh || {};
    const refreshableTba = Number(seatRefresh.tba_instructor_physical_sections) || 0;
    tbaRefreshButton.textContent = refreshableTba
      ? `Refresh TBA Professors (${adminNumber(refreshableTba)})`
      : "Refresh TBA Professors";
    tbaRefreshButton.disabled = !seatRefresh.enabled || refreshableTba === 0;
  }

  const catalog = data?.catalog || {};
  const catalogMetrics = document.querySelector("#admin-catalog-metrics");
  if (catalogMetrics) {
    catalogMetrics.innerHTML = [
      adminMetric("Catalog status", catalog.loaded ? "Loaded" : "Not loaded", { tone: catalog.loaded ? "good" : "warning" }),
      adminMetric("Programs", adminNumber(catalog.programs)),
      adminMetric("Requirements", adminNumber(catalog.requirements)),
    ].join("");
  }

  const files = data?.files || {};
  const fileList = document.querySelector("#admin-files");
  if (fileList) {
    const labelsByKey = { sections: "Class sections", catalog: "Catalog mappings", ratings: "Professor ratings" };
    fileList.innerHTML = Object.entries(labelsByKey).map(([key, label]) => {
      const file = files[key] || {};
      return `<div class="admin-file-row">
        <div>
          <strong>${escapeHtml(label)}</strong>
          <span>${escapeHtml(file.name || "Not loaded")}</span>
        </div>
        <div class="admin-file-meta">
          <span>${file.loaded ? adminBytes(file.size_bytes) : "Unavailable"}</span>
          <span>${file.loaded ? `Updated ${escapeHtml(adminDate(file.modified_at))}` : ""}</span>
        </div>
      </div>`;
    }).join("");
  }

  const recentErrors = Array.isArray(data?.recent_errors) ? data.recent_errors : [];
  const recentErrorBadge = document.querySelector("#admin-recent-error-count");
  if (recentErrorBadge) {
    recentErrorBadge.textContent = recentErrors.length ? `${adminNumber(recentErrors.length)} retained` : "None";
    recentErrorBadge.className = `admin-health-badge ${recentErrors.length ? "is-bad" : "is-good"}`;
  }
  const recentErrorList = document.querySelector("#admin-recent-errors");
  if (recentErrorList) {
    recentErrorList.innerHTML = recentErrors.length
      ? recentErrors.map((item) => `<article class="admin-error-row">
          <div class="admin-error-heading">
            <strong>${escapeHtml(item.public_message || "Request failed")}</strong>
            <span>${escapeHtml(adminDate(item.occurred_at))}${Number(item.occurrences) > 1 ? ` · ${escapeHtml(adminNumber(item.occurrences))} occurrences` : ""}</span>
          </div>
          <div class="admin-error-meta">
            <span class="admin-error-status">${escapeHtml(String(item.status_code || 500))}</span>
            <code>${escapeHtml(`${item.method || "GET"} ${item.path || "Unknown path"}`)}</code>
            <span>${escapeHtml(item.code || "service_unavailable")}</span>
          </div>
          <p>${escapeHtml(`${item.exception_type || "Error"}: ${item.detail || "No additional detail"}`)}</p>
          <small>Reference ${escapeHtml(item.request_id || "not available")}</small>
        </article>`).join("")
      : '<p class="admin-errors-empty">No server errors have been recorded since this process started.</p>';
  }
}

async function refreshTbaProfessorsNow() {
  const button = document.querySelector("#admin-instructor-refresh-tba");
  const result = document.querySelector("#admin-instructor-refresh-result");
  if (!button) return;
  button.disabled = true;
  if (result) {
    result.textContent = "Finding course pages that still have TBA professors…";
    result.className = "admin-seat-refresh-result";
  }
  try {
    const payload = await fetchJson("/api/admin/instructors/refresh-tba", {
      method: "POST",
      cache: "no-store",
    }, { fallbackMessage: "TBA professor refresh could not be queued.", allowDetail: true });
    const pages = Number(payload.queued_course_pages) || 0;
    const sections = Number(payload.tba_physical_sections) || 0;
    if (result) {
      result.textContent = pages
        ? `Queued ${pages} SDSU course page${pages === 1 ? "" : "s"} covering ${sections} TBA physical section${sections === 1 ? "" : "s"}.`
        : "No refreshable TBA professor sections remain.";
      result.className = "admin-seat-refresh-result is-success";
    }
    await loadAdminHealth();
  } catch (err) {
    if (result) {
      result.textContent = safeErrorMessage(err, "TBA professor refresh could not be queued.");
      result.className = "admin-seat-refresh-result is-error";
    }
  } finally {
    button.disabled = false;
  }
}

async function refreshAllProfessorRatings() {
  const button = document.querySelector("#admin-professor-refresh-all");
  const result = document.querySelector("#admin-professor-refresh-result");
  if (!button) return;
  button.disabled = true;
  if (result) {
    result.textContent = "Starting a full RateMyProfessors refresh...";
    result.className = "admin-seat-refresh-result";
  }
  try {
    await fetchJson("/api/admin/professors/refresh", {
      method: "POST",
      cache: "no-store",
    }, { fallbackMessage: "RateMyProfessors refresh could not be started.", allowDetail: true });
    if (result) {
      result.textContent = "RateMyProfessors refresh started for all active instructors.";
      result.className = "admin-seat-refresh-result is-success";
    }
    await loadAdminHealth();
  } catch (err) {
    if (result) {
      result.textContent = safeErrorMessage(err, "RateMyProfessors refresh could not be started.");
      result.className = "admin-seat-refresh-result is-error";
    }
  } finally {
    if (button.isConnected) button.disabled = false;
  }
}

async function refreshOneProfessorRating(event) {
  event.preventDefault();
  const input = document.querySelector("#admin-professor-refresh-input");
  const button = document.querySelector("#admin-professor-refresh-one");
  const result = document.querySelector("#admin-professor-refresh-result");
  if (!input || !button) return;

  const activeInstructors = Array.isArray(state.adminHealth?.professors?.active_instructors)
    ? state.adminHealth.professors.active_instructors
    : [];
  const selected = activeInstructors.find(
    (item) => normalizeProfessorName(item.name) === normalizeProfessorName(input.value),
  );
  if (!selected) {
    if (result) {
      result.textContent = "Select an active professor from the list.";
      result.className = "admin-seat-refresh-result is-error";
    }
    return;
  }

  button.disabled = true;
  if (result) {
    result.textContent = `Starting a RateMyProfessors refresh for ${selected.name}...`;
    result.className = "admin-seat-refresh-result";
  }
  try {
    const payload = await fetchJson("/api/admin/professors/refresh/one", {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ instructor_name: selected.name }),
    }, { fallbackMessage: "Professor refresh could not be started.", allowDetail: true });
    if (result) {
      result.textContent = `RateMyProfessors refresh started for ${payload.instructor_name || selected.name}.`;
      result.className = "admin-seat-refresh-result is-success";
    }
    input.value = "";
    await loadAdminHealth();
  } catch (err) {
    if (result) {
      result.textContent = safeErrorMessage(err, "Professor refresh could not be started.");
      result.className = "admin-seat-refresh-result is-error";
    }
  } finally {
    if (button.isConnected) button.disabled = false;
  }
}

async function refreshAllSeatsNow() {
  const button = document.querySelector("#admin-seat-refresh-now");
  if (button) button.disabled = true;
  try {
    await fetchJson("/api/admin/seats/refresh", { method: "POST", cache: "no-store" });
    await loadAdminHealth();
  } catch (err) {
    const error = document.querySelector("#admin-error");
    if (error) {
      error.textContent = safeErrorMessage(err, "Seat data is temporarily unavailable.");
      error.hidden = false;
    }
  } finally {
    if (button) button.disabled = false;
  }
}

function closeAdminSeatCourseSuggestions() {
  const box = document.querySelector("#admin-seat-course-suggestions");
  const input = document.querySelector("#admin-seat-course-input");
  if (!box || !input) return;
  box.hidden = true;
  box.replaceChildren();
  input.setAttribute("aria-expanded", "false");
  input.removeAttribute("aria-activedescendant");
  state.adminSeatCourseSuggestions = [];
  state.adminSeatCourseSuggestionIndex = -1;
}

function updateAdminSeatCourseSuggestionHighlight() {
  const box = document.querySelector("#admin-seat-course-suggestions");
  const input = document.querySelector("#admin-seat-course-input");
  if (!box || !input) return;
  [...box.querySelectorAll(".completed-course-suggestion")].forEach((button, index) => {
    const active = index === state.adminSeatCourseSuggestionIndex;
    button.classList.toggle("is-active", active);
    button.setAttribute("aria-selected", String(active));
    if (active) input.setAttribute("aria-activedescendant", button.id);
  });
  if (state.adminSeatCourseSuggestionIndex < 0) input.removeAttribute("aria-activedescendant");
}

function selectAdminSeatCourse(course) {
  const input = document.querySelector("#admin-seat-course-input");
  if (!input || !course) return;
  input.value = normalizeCourseCode(course.course_code);
  closeAdminSeatCourseSuggestions();
}

function renderAdminSeatCourseSuggestions() {
  const input = document.querySelector("#admin-seat-course-input");
  const box = document.querySelector("#admin-seat-course-suggestions");
  if (!input || !box) return;
  const matches = matchingAdminSeatCourseOptions(input.value);
  state.adminSeatCourseSuggestions = matches;
  state.adminSeatCourseSuggestionIndex = matches.length ? 0 : -1;
  box.replaceChildren();
  if (!matches.length) {
    closeAdminSeatCourseSuggestions();
    return;
  }
  matches.forEach((course, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "completed-course-suggestion";
    button.id = `admin-seat-course-option-${index}`;
    button.setAttribute("role", "option");
    const code = document.createElement("strong");
    code.textContent = course.course_code;
    const title = document.createElement("span");
    title.textContent = course.title || "Course title unavailable";
    button.append(code, title);
    button.addEventListener("mousedown", (event) => event.preventDefault());
    button.addEventListener("click", () => {
      selectAdminSeatCourse(course);
      input.focus();
    });
    box.appendChild(button);
  });
  box.hidden = false;
  input.setAttribute("aria-expanded", "true");
  updateAdminSeatCourseSuggestionHighlight();
}

function handleAdminSeatCourseKeydown(event) {
  const suggestions = state.adminSeatCourseSuggestions;
  if (event.key === "ArrowDown" && suggestions.length) {
    event.preventDefault();
    state.adminSeatCourseSuggestionIndex = (state.adminSeatCourseSuggestionIndex + 1) % suggestions.length;
    updateAdminSeatCourseSuggestionHighlight();
    return;
  }
  if (event.key === "ArrowUp" && suggestions.length) {
    event.preventDefault();
    state.adminSeatCourseSuggestionIndex = (state.adminSeatCourseSuggestionIndex - 1 + suggestions.length) % suggestions.length;
    updateAdminSeatCourseSuggestionHighlight();
    return;
  }
  if (event.key === "Escape") {
    closeAdminSeatCourseSuggestions();
    return;
  }
  if (event.key !== "Enter" || !suggestions.length) return;
  event.preventDefault();
  selectAdminSeatCourse(
    suggestions[state.adminSeatCourseSuggestionIndex] || suggestions[0],
  );
}

function setupAdminSeatCoursePicker() {
  const input = document.querySelector("#admin-seat-course-input");
  if (!input) return;
  input.addEventListener("input", renderAdminSeatCourseSuggestions);
  input.addEventListener("focus", renderAdminSeatCourseSuggestions);
  input.addEventListener("keydown", handleAdminSeatCourseKeydown);
  input.addEventListener("blur", () => window.setTimeout(closeAdminSeatCourseSuggestions, 120));
}

function closeAdminProfessorSuggestions() {
  const box = document.querySelector("#admin-professor-instructor-suggestions");
  const input = document.querySelector("#admin-professor-instructor-input");
  if (!box || !input) return;
  box.hidden = true;
  box.replaceChildren();
  input.setAttribute("aria-expanded", "false");
  input.removeAttribute("aria-activedescendant");
  state.adminProfessorSuggestions = [];
  state.adminProfessorSuggestionIndex = -1;
}

function updateAdminProfessorSuggestionHighlight() {
  const box = document.querySelector("#admin-professor-instructor-suggestions");
  const input = document.querySelector("#admin-professor-instructor-input");
  if (!box || !input) return;
  [...box.querySelectorAll(".completed-course-suggestion")].forEach((button, index) => {
    const active = index === state.adminProfessorSuggestionIndex;
    button.classList.toggle("is-active", active);
    button.setAttribute("aria-selected", String(active));
    if (active) input.setAttribute("aria-activedescendant", button.id);
  });
  if (state.adminProfessorSuggestionIndex < 0) {
    input.removeAttribute("aria-activedescendant");
  }
}

function selectAdminProfessor(item) {
  const input = document.querySelector("#admin-professor-instructor-input");
  if (!input || !item) return;
  input.value = item.name || "";
  closeAdminProfessorSuggestions();
}

function renderAdminProfessorSuggestions() {
  const input = document.querySelector("#admin-professor-instructor-input");
  const box = document.querySelector("#admin-professor-instructor-suggestions");
  if (!input || !box) return;
  const matches = matchingAdminProfessorOptions(input.value);
  state.adminProfessorSuggestions = matches;
  state.adminProfessorSuggestionIndex = matches.length ? 0 : -1;
  box.replaceChildren();
  if (!matches.length) {
    closeAdminProfessorSuggestions();
    return;
  }
  matches.forEach((item, index) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "completed-course-suggestion";
    button.id = `admin-professor-option-${index}`;
    button.setAttribute("role", "option");
    const name = document.createElement("strong");
    name.textContent = item.name || "Unknown instructor";
    const detail = document.createElement("span");
    const courses = (item.course_codes || []).join(", ") || "No active course";
    detail.textContent = item.manual_override ? `${courses} · Current manual match` : courses;
    button.append(name, detail);
    button.addEventListener("mousedown", (event) => event.preventDefault());
    button.addEventListener("click", () => {
      selectAdminProfessor(item);
      input.focus();
    });
    box.appendChild(button);
  });
  box.hidden = false;
  input.setAttribute("aria-expanded", "true");
  updateAdminProfessorSuggestionHighlight();
}

function handleAdminProfessorKeydown(event) {
  const suggestions = state.adminProfessorSuggestions;
  if (event.key === "ArrowDown" && suggestions.length) {
    event.preventDefault();
    state.adminProfessorSuggestionIndex = (state.adminProfessorSuggestionIndex + 1) % suggestions.length;
    updateAdminProfessorSuggestionHighlight();
    return;
  }
  if (event.key === "ArrowUp" && suggestions.length) {
    event.preventDefault();
    state.adminProfessorSuggestionIndex = (state.adminProfessorSuggestionIndex - 1 + suggestions.length) % suggestions.length;
    updateAdminProfessorSuggestionHighlight();
    return;
  }
  if (event.key === "Escape") {
    closeAdminProfessorSuggestions();
    return;
  }
  if (event.key !== "Enter" || !suggestions.length) return;
  event.preventDefault();
  selectAdminProfessor(
    suggestions[state.adminProfessorSuggestionIndex] || suggestions[0],
  );
}

function setupAdminProfessorPicker() {
  const input = document.querySelector("#admin-professor-instructor-input");
  if (!input) return;
  input.addEventListener("input", renderAdminProfessorSuggestions);
  input.addEventListener("focus", renderAdminProfessorSuggestions);
  input.addEventListener("keydown", handleAdminProfessorKeydown);
  input.addEventListener("blur", () => window.setTimeout(closeAdminProfessorSuggestions, 120));
}

function editAdminProfessorOverride(instructorName, profile) {
  const instructorInput = document.querySelector("#admin-professor-instructor-input");
  const profileInput = document.querySelector("#admin-professor-profile-input");
  if (!instructorInput || !profileInput) return;
  instructorInput.value = instructorName || "";
  profileInput.value = profile || "";
  closeAdminProfessorSuggestions();
  document.querySelector("#admin-professor-override-form")?.scrollIntoView({ behavior: "smooth", block: "center" });
  profileInput.focus();
  profileInput.select();
}

async function saveAdminProfessorOverride(event) {
  event.preventDefault();
  const instructorInput = document.querySelector("#admin-professor-instructor-input");
  const profileInput = document.querySelector("#admin-professor-profile-input");
  const button = document.querySelector("#admin-professor-override-save");
  const result = document.querySelector("#admin-professor-override-result");
  if (!instructorInput || !profileInput || !button) return;

  const selected = adminProfessorEditableOptions().find(
    (item) => normalizeProfessorName(item.name) === normalizeProfessorName(instructorInput.value),
  );
  if (!selected) {
    if (result) {
      result.textContent = "Select an unmatched instructor from the suggestions.";
      result.className = "admin-seat-refresh-result is-error";
    }
    return;
  }

  closeAdminProfessorSuggestions();
  button.disabled = true;
  if (result) {
    result.textContent = `Checking the RateMyProfessors profile for ${selected.name}…`;
    result.className = "admin-seat-refresh-result";
  }
  try {
    const payload = await fetchJson("/api/admin/professors/overrides", {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        instructor_name: selected.name,
        rmp_profile: profileInput.value.trim(),
      }),
    }, { fallbackMessage: "Professor match could not be saved.", allowDetail: true });
    const record = payload.override || {};
    const metrics = record.metrics || {};
    if (result) {
      const rating = metrics.rating == null ? "no rating yet" : `${Number(metrics.rating).toFixed(1)}/5`;
      result.textContent = `Saved ${record.name || selected.name} → ${record.rmp_name || "RateMyProfessors profile"} (${rating}, ${adminNumber(metrics.num_reviews || 0)} reviews).`;
      result.className = "admin-seat-refresh-result is-success";
    }
    instructorInput.value = "";
    profileInput.value = "";
    await loadAdminHealth();
  } catch (err) {
    if (result) {
      result.textContent = safeErrorMessage(err, "Professor match could not be saved.");
      result.className = "admin-seat-refresh-result is-error";
    }
  } finally {
    button.disabled = false;
  }
}

async function deleteAdminProfessorOverride(instructorName, button) {
  if (!instructorName || !button) return;
  if (!window.confirm(`Remove the manual RateMyProfessors match for ${instructorName}?`)) return;
  const result = document.querySelector("#admin-professor-override-result");
  button.disabled = true;
  try {
    const params = new URLSearchParams({ instructor_name: instructorName });
    await fetchJson(`/api/admin/professors/overrides?${params.toString()}`, {
      method: "DELETE",
      cache: "no-store",
    }, { fallbackMessage: "Professor match could not be removed.", allowDetail: true });
    if (result) {
      result.textContent = `Removed the manual match for ${instructorName}.`;
      result.className = "admin-seat-refresh-result is-success";
    }
    await loadAdminHealth();
  } catch (err) {
    if (result) {
      result.textContent = safeErrorMessage(err, "Professor match could not be removed.");
      result.className = "admin-seat-refresh-result is-error";
    }
  } finally {
    if (button.isConnected) button.disabled = false;
  }
}

async function refreshSpecificCourseSeats(event) {
  event.preventDefault();
  const input = document.querySelector("#admin-seat-course-input");
  const button = document.querySelector("#admin-seat-refresh-course");
  const result = document.querySelector("#admin-seat-refresh-result");
  if (!input || !button) return;

  const selectedCourse = courseLookupByCode(input.value);
  if (!selectedCourse) {
    if (result) {
      result.textContent = "Select a course from the suggestions.";
      result.className = "admin-seat-refresh-result is-error";
    }
    return;
  }

  const courseCode = normalizeCourseCode(selectedCourse.course_code);
  closeAdminSeatCourseSuggestions();
  button.disabled = true;
  if (result) {
    result.textContent = `Queueing ${courseCode}…`;
    result.className = "admin-seat-refresh-result";
  }
  try {
    const payload = await fetchJson("/api/admin/seats/refresh/course", {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ course_code: courseCode }),
    }, { fallbackMessage: "Seat refresh could not be queued.", allowDetail: true });
    if (result) {
      const pages = Number(payload.queued_course_pages) || 1;
      result.textContent = `${payload.course_code} queued across ${pages} course page${pages === 1 ? "" : "s"}.`;
      result.className = "admin-seat-refresh-result is-success";
    }
    input.value = "";
    await loadAdminHealth();
  } catch (err) {
    if (result) {
      result.textContent = safeErrorMessage(err, "Seat refresh could not be queued.");
      result.className = "admin-seat-refresh-result is-error";
    }
  } finally {
    button.disabled = false;
  }
}

async function retrySeatFailureCourse(courseCode, button) {
  const normalizedCode = normalizeCourseCode(courseCode);
  const result = document.querySelector("#admin-seat-failure-result");
  if (!normalizedCode || !button) return;
  button.disabled = true;
  if (result) {
    result.textContent = `Queueing ${normalizedCode} for another seat refresh…`;
    result.className = "admin-seat-refresh-result";
  }
  try {
    const payload = await fetchJson("/api/admin/seats/refresh/course", {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ course_code: normalizedCode }),
    }, { fallbackMessage: "Seat refresh could not be queued.", allowDetail: true });
    if (result) {
      const pages = Number(payload.queued_course_pages) || 1;
      result.textContent = `${payload.course_code} queued across ${pages} course page${pages === 1 ? "" : "s"}. Refresh Admin health after it runs to see whether it recovered.`;
      result.className = "admin-seat-refresh-result is-success";
    }
    await loadAdminHealth();
  } catch (err) {
    if (result) {
      result.textContent = safeErrorMessage(err, "Seat refresh could not be queued.");
      result.className = "admin-seat-refresh-result is-error";
    }
  } finally {
    button.disabled = false;
  }
}

function updateAdminAccessUi() {
  const adminNav = document.querySelector("#admin-nav");
  const authPanel = document.querySelector("#admin-auth-panel");
  const loginForm = document.querySelector("#admin-login-form");
  const disabled = document.querySelector("#admin-disabled");
  const refresh = document.querySelector("#admin-refresh");
  const logout = document.querySelector("#admin-logout");
  const dashboard = document.querySelector("#admin-dashboard");
  const loading = document.querySelector("#admin-loading");

  if (adminNav) adminNav.hidden = !state.adminAuthenticated;
  if (authPanel) authPanel.hidden = state.adminAuthenticated;
  if (loginForm) loginForm.hidden = !state.adminEnabled;
  if (disabled) disabled.hidden = state.adminEnabled;
  if (refresh) refresh.hidden = !state.adminAuthenticated;
  if (logout) logout.hidden = !state.adminAuthenticated;
  if (!state.adminAuthenticated) {
    if (dashboard) dashboard.hidden = true;
    if (loading) loading.hidden = true;
  }
}

async function loadAdminSession() {
  try {
    const session = await fetchJson("/api/admin/session", { cache: "no-store" });
    state.adminEnabled = Boolean(session.enabled);
    state.adminAuthenticated = Boolean(session.authenticated);
  } catch (_err) {
    state.adminEnabled = false;
    state.adminAuthenticated = false;
  }
  updateAdminAccessUi();
  if (window.location.hash === "#admin" && state.adminAuthenticated) await loadAdminHealth();
}

async function submitAdminLogin(event) {
  event.preventDefault();
  const password = document.querySelector("#admin-password");
  const submit = document.querySelector("#admin-login");
  const error = document.querySelector("#admin-login-error");
  if (!password || !submit) return;
  if (error) error.hidden = true;
  submit.disabled = true;
  try {
    await fetchJson("/api/admin/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password: password.value }),
    }, { fallbackMessage: "Admin sign in failed.", allowDetail: true });
    password.value = "";
    state.adminEnabled = true;
    state.adminAuthenticated = true;
    updateAdminAccessUi();
    await loadAdminHealth();
  } catch (err) {
    if (error) {
      error.textContent = safeErrorMessage(err, "Admin sign in failed.");
      error.hidden = false;
    }
  } finally {
    submit.disabled = false;
  }
}

async function logoutAdmin() {
  try {
    await fetchJson("/api/admin/logout", { method: "POST", cache: "no-store" });
  } finally {
    state.adminAuthenticated = false;
    state.adminHealth = null;
    updateAdminAccessUi();
    window.location.hash = "";
  }
}

async function loadAdminHealth() {
  const loading = document.querySelector("#admin-loading");
  const error = document.querySelector("#admin-error");
  const refresh = document.querySelector("#admin-refresh");
  if (loading) loading.hidden = false;
  if (error) error.hidden = true;
  if (refresh) refresh.disabled = true;
  try {
    const payload = await fetchJson(
      "/api/admin/health",
      { cache: "no-store" },
      { fallbackMessage: "Admin data is temporarily unavailable.", allowDetail: true },
    );
    renderAdminHealth(payload);
  } catch (err) {
    if (err?.status === 401 || err?.status === 403 || err?.status === 404) {
      state.adminAuthenticated = false;
      updateAdminAccessUi();
    }
    if (error) {
      error.textContent = safeErrorMessage(err, "Admin data is temporarily unavailable.");
      error.hidden = false;
    }
  } finally {
    if (loading) loading.hidden = true;
    if (refresh) refresh.disabled = false;
  }
}

function syncPageFromHash() {
  const favoritesActive = window.location.hash === "#favorites";
  const adminActive = window.location.hash === "#admin";
  const aboutActive = window.location.hash === "#about";
  const browseActive = !favoritesActive && !adminActive && !aboutActive;
  const browsePage = document.querySelector("#browse-page");
  const favoritesPage = document.querySelector("#favorites-page");
  const adminPage = document.querySelector("#admin-page");
  const aboutPage = document.querySelector("#about-page");
  const favoritesNav = document.querySelector("#favorites-nav");
  const homeNav = document.querySelector("#home-nav");
  const adminNav = document.querySelector("#admin-nav");
  const aboutNav = document.querySelector("#about-nav");
  if (browsePage) browsePage.hidden = !browseActive;
  if (favoritesPage) favoritesPage.hidden = !favoritesActive;
  if (adminPage) adminPage.hidden = !adminActive;
  if (aboutPage) aboutPage.hidden = !aboutActive;
  if (favoritesNav) {
    favoritesNav.classList.toggle("is-active", favoritesActive);
    favoritesNav.setAttribute("aria-current", favoritesActive ? "page" : "false");
  }
  if (homeNav) {
    homeNav.classList.toggle("is-active", browseActive);
    homeNav.setAttribute("aria-current", browseActive ? "page" : "false");
  }
  if (adminNav) {
    adminNav.classList.toggle("is-active", adminActive);
    adminNav.setAttribute("aria-current", adminActive ? "page" : "false");
  }
  if (aboutNav) {
    aboutNav.classList.toggle("is-active", aboutActive);
    aboutNav.setAttribute("aria-current", aboutActive ? "page" : "false");
  }
  if (favoritesActive) {
    document.title = "Favorites — ClassCatalog";
    renderFavoritesPage();
  } else if (adminActive) {
    document.title = "Data Health — ClassCatalog";
    updateAdminAccessUi();
    if (state.adminAuthenticated) loadAdminHealth();
  } else if (aboutActive) {
    document.title = "About & Privacy — ClassCatalog";
  } else {
    document.title = "ClassCatalog — SDSU class finder";
  }
  window.scrollTo({ top: 0, behavior: "auto" });
}

function paginationTokens(currentPage, totalPages) {
  if (totalPages <= 7) {
    return Array.from({ length: totalPages }, (_, index) => index + 1);
  }

  const pages = new Set([1, totalPages, currentPage - 1, currentPage, currentPage + 1]);
  if (currentPage <= 4) [2, 3, 4, 5].forEach((page) => pages.add(page));
  if (currentPage >= totalPages - 3) {
    [totalPages - 4, totalPages - 3, totalPages - 2, totalPages - 1].forEach((page) => pages.add(page));
  }

  const validPages = [...pages]
    .filter((page) => page >= 1 && page <= totalPages)
    .sort((left, right) => left - right);
  const tokens = [];
  validPages.forEach((page, index) => {
    if (index > 0 && page - validPages[index - 1] > 1) tokens.push("ellipsis");
    tokens.push(page);
  });
  return tokens;
}

const paginationViews = [
  {
    root: "#top-pagination",
    controls: "#top-page-controls",
    summary: "#top-showing-count",
    previous: "#top-previous-page",
    next: "#top-next-page",
    buttons: "#top-page-buttons",
    compact: true,
    hideWhenSingle: true,
  },
  {
    root: "#pagination",
    controls: "#page-controls",
    summary: "#showing-count",
    previous: "#previous-page",
    next: "#next-page",
    buttons: "#page-buttons",
    compact: false,
    hideWhenSingle: false,
  },
];

function setPaginationDisabled(disabled) {
  document.querySelectorAll(".page-button").forEach((button) => {
    const isBoundary = button.dataset.boundaryDisabled === "true";
    const isCurrentPage = button.getAttribute("aria-current") === "page";
    button.disabled = disabled || isBoundary || isCurrentPage;
  });
}

function goToPage(page) {
  if (state.debounceTimer !== null) return;
  if (page < 1 || page > state.totalPages || page === state.page) return;
  loadCourses({ page, scrollToResults: true });
}

function openPageJumpInput(ellipsis, currentPage, totalPages) {
  const input = document.createElement("input");
  input.type = "text";
  input.className = "page-jump-input";
  input.inputMode = "numeric";
  input.autocomplete = "off";
  input.placeholder = "Page";
  input.setAttribute("aria-label", `Go to page, 1 through ${totalPages}`);

  const restoreEllipsis = () => {
    if (input.isConnected) input.replaceWith(ellipsis);
  };

  const submitPageJump = () => {
    const raw = input.value.trim();
    const page = Number(raw);
    const valid = /^\d+$/.test(raw)
      && Number.isInteger(page)
      && page >= 1
      && page <= totalPages;

    if (!valid) {
      input.setCustomValidity(`Enter a page from 1 to ${totalPages}.`);
      input.reportValidity();
      input.focus();
      input.select();
      return;
    }

    input.setCustomValidity("");
    if (page === currentPage) {
      restoreEllipsis();
      return;
    }
    goToPage(page);
  };

  input.addEventListener("input", () => input.setCustomValidity(""));
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      submitPageJump();
    } else if (event.key === "Escape") {
      event.preventDefault();
      restoreEllipsis();
      ellipsis.focus();
    }
  });
  input.addEventListener("blur", () => {
    window.setTimeout(() => {
      if (input.isConnected) restoreEllipsis();
    }, 0);
  });

  ellipsis.replaceWith(input);
  input.focus();
}
function renderPaginationView(view, data, firstShown, lastShown) {
  const pagination = document.querySelector(view.root);
  const pageControls = document.querySelector(view.controls);
  const showingCount = document.querySelector(view.summary);
  const previous = document.querySelector(view.previous);
  const next = document.querySelector(view.next);
  const pageButtons = document.querySelector(view.buttons);

  pagination.hidden = data.filtered_total === 0 || (view.hideWhenSingle && data.total_pages <= 1);
  if (pagination.hidden) return;

  showingCount.textContent = view.compact
    ? `Page ${data.page.toLocaleString()} of ${data.total_pages.toLocaleString()} · ${firstShown.toLocaleString()}–${lastShown.toLocaleString()} of ${data.filtered_total.toLocaleString()}`
    : `Showing ${firstShown.toLocaleString()}–${lastShown.toLocaleString()} of ${data.filtered_total.toLocaleString()} classes · Page ${data.page.toLocaleString()} of ${data.total_pages.toLocaleString()}`;

  pageControls.hidden = data.total_pages <= 1;
  previous.dataset.boundaryDisabled = String(data.page <= 1);
  next.dataset.boundaryDisabled = String(data.page >= data.total_pages);
  previous.disabled = data.page <= 1;
  next.disabled = data.page >= data.total_pages;
  pageButtons.replaceChildren();

  paginationTokens(data.page, data.total_pages).forEach((token) => {
    if (token === "ellipsis") {
      const ellipsis = document.createElement("button");
      ellipsis.type = "button";
      ellipsis.className = "page-ellipsis";
      ellipsis.textContent = "\u2026";
      ellipsis.setAttribute("aria-label", "Jump to a page");
      ellipsis.title = "Jump to a page";
      ellipsis.addEventListener("click", () => {
        openPageJumpInput(ellipsis, data.page, data.total_pages);
      });
      pageButtons.appendChild(ellipsis);
      return;
    }

    const button = document.createElement("button");
    button.type = "button";
    button.className = "page-button page-number";
    button.textContent = String(token);
    button.setAttribute("aria-label", `Go to page ${token}`);
    if (token === data.page) {
      button.classList.add("current");
      button.setAttribute("aria-current", "page");
      button.disabled = true;
    } else {
      button.addEventListener("click", () => goToPage(token));
    }
    pageButtons.appendChild(button);
  });
}

function renderPagination(data) {
  state.page = data.page;
  state.totalPages = data.total_pages;
  if (data.filtered_total === 0) {
    paginationViews.forEach((view) => {
      document.querySelector(view.root).hidden = true;
    });
    return;
  }

  const firstShown = (data.page - 1) * data.page_size + 1;
  const lastShown = Math.min(data.page * data.page_size, data.filtered_total);
  paginationViews.forEach((view) => renderPaginationView(view, data, firstShown, lastShown));
}

function renderCourses(data) {
  const list = document.querySelector("#course-list");
  list.replaceChildren();
  document.querySelector("#result-count").textContent = data.filtered_total.toLocaleString();
  document.querySelector("#result-context").textContent = data.filtered_total === data.unfiltered_total ? "classes available" : `of ${data.unfiltered_total.toLocaleString()} classes`;

  if (!data.items.length) {
    const empty = document.createElement("div");
    empty.className = "empty";
    empty.innerHTML = "<strong>No classes match.</strong><br>Remove one or two filters and try again.";
    list.appendChild(empty);
    renderPagination(data);
    return;
  }

  data.items.forEach((section) => list.appendChild(courseCard(section)));
  renderPagination(data);
}

function removeActiveFilter(key, value) {
  const checkboxKeys = new Set([
    "campus",
    "requirement",
    "grading",
    "classification",
    "instruction_mode",
    "seat_status",
  ]);
  let profileChanged = false;

  if (checkboxKeys.has(key)) {
    document.querySelectorAll(`input[name="${key}"]`).forEach((input) => {
      if (input.value === value) input.checked = false;
    });
  } else if (key === "q") {
    document.querySelector("#query").value = "";
  } else if (key === "program") {
    document.querySelector("#program").value = "";
    persistMajorProgram("");
    syncClassificationAvailability();
    profileChanged = true;
  } else if (key === "catalog_year") {
    document.querySelector("#catalog-year").value = "";
    syncClassificationAvailability();
    profileChanged = true;
  } else if (key === "major_only") {
    document.querySelector("#major-only").checked = false;
  } else if (key === "completed_course") {
    const hideCompleted = document.querySelector("#hide-completed-courses");
    if (hideCompleted) hideCompleted.checked = false;
    persistHideCompletedCourses(false);
  } else if (key === "day" || key === "exclude_day") {
    const button = [...document.querySelectorAll("#days .day-toggle")]
      .find((item) => item.dataset.day === value);
    if (button) {
      button.dataset.state = "off";
      const label = button.textContent.trim();
      button.setAttribute("aria-label", `${label}: not filtered. Click to include.`);
    }
  } else {
    const targetIds = {
      units_min: "units-min",
      units_max: "units-max",
      time_from: "time-from",
      time_to: "time-to",
      rating_min: "rating-min",
      difficulty_max: "difficulty-max",
      would_take_again_min: "would-take-again-min",
      reviews_min: "reviews-min",
    };
    const targetId = targetIds[key];
    if (!targetId) return;
    const control = document.querySelector(`#${targetId}`);
    if (control) control.value = "";
  }

  if (profileChanged) scheduleProgramSummary();
  scheduleLoad();
}

function appendActiveFilterChip(container, label, key, value, { removable = true } = {}) {
  const chip = document.createElement("span");
  chip.className = "filter-chip";

  const text = document.createElement("span");
  text.className = "filter-chip-label";
  text.textContent = label;
  chip.appendChild(text);

  if (removable) {
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "filter-chip-remove";
    remove.setAttribute("aria-label", `Remove filter ${label}`);
    remove.title = `Remove ${label}`;
    remove.textContent = "×";
    remove.addEventListener("click", () => removeActiveFilter(key, value));
    chip.appendChild(remove);
  }

  container.appendChild(chip);
}

function renderActiveFilters(params) {
  const container = document.querySelector("#active-filters");
  container.replaceChildren();
  const hiddenKeys = ["page", "page_size", "sort_by"];
  const entries = [...params.entries()].filter(([key]) => !hiddenKeys.includes(key));
  let completedCoursesChipAdded = false;

  entries.forEach(([key, value]) => {
    // major_only=false is the non-restrictive state required by the API because its
    // server-side default is true. Keep sending it, but do not present it as an active filter.
    if (key === "major_only" && value === "false") return;

    // The semester is a required single-choice state. It may be changed with the
    // term buttons, but it cannot be cleared from the active-filter summary.
    if (key === "term") {
      appendActiveFilterChip(container, `term: ${value}`, key, value, { removable: false });
      return;
    }

    if (key === "completed_course") {
      if (completedCoursesChipAdded) return;
      completedCoursesChipAdded = true;
      appendActiveFilterChip(container, "completed courses", key, value);
      return;
    }

    const displayKey = key === "exclude_day" ? "exclude day" : key.replaceAll("_", " ");
    const label = `${displayKey}: ${labels[value] || dayLabels[value] || value}`;
    appendActiveFilterChip(container, label, key, value);
  });
}

async function loadCourses({ page = 1, scrollToResults = false, quiet = false } = {}) {
  if (quiet && (state.controller || state.debounceTimer !== null)) return;
  if (state.controller) state.controller.abort();
  const controller = new AbortController();
  state.controller = controller;
  const revision = ++state.courseLoadRevision;
  const ownsResult = () => state.controller === controller
    && state.courseLoadRevision === revision && !controller.signal.aborted;

  const loading = document.querySelector("#loading");
  const error = document.querySelector("#error");
  if (!quiet) loading.hidden = false;
  error.hidden = true;
  if (!quiet) setPaginationDisabled(true);

  const params = buildParams(page);
  renderActiveFilters(params);
  try {
    const data = await fetchJson(`/api/classes?${params.toString()}`, { signal: controller.signal });
    if (!ownsResult()) return;
    renderCourses(data);
    if (scrollToResults) {
      window.requestAnimationFrame(() => {
        if (state.courseLoadRevision !== revision || controller.signal.aborted) return;
        const results = document.querySelector(".results");
        const toolbar = document.querySelector(".toolbar");
        const offset = window.matchMedia("(min-width: 761px)").matches
          ? (toolbar?.getBoundingClientRect().height || 0) + 16
          : 12;
        const top = results.getBoundingClientRect().top + window.scrollY - offset;
        window.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
      });
    }
  } catch (err) {
    if (ownsResult() && err?.name !== "AbortError") {
      error.textContent = safeErrorMessage(err, "Class results are temporarily unavailable. Please try again.");
      error.hidden = false;
    }
  } finally {
    if (state.controller === controller) {
      state.controller = null;
      if (!quiet) {
        loading.hidden = true;
        setPaginationDisabled(false);
      }
    }
  }
}

function scheduleLoad() {
  window.clearTimeout(state.debounceTimer);
  // Invalidate the previous result immediately, not 140 ms from now.
  state.courseLoadRevision += 1;
  if (state.controller) state.controller.abort();
  state.debounceTimer = window.setTimeout(() => {
    state.debounceTimer = null;
    void loadCourses({ page: 1 });
  }, 140);
}

function ensureTimeResetButtons() {
  const definitions = [
    { targetId: "time-from", label: "Starts after" },
    { targetId: "time-to", label: "Ends before" },
  ];

  definitions.forEach(({ targetId, label }) => {
    const input = document.querySelector(`#${targetId}`);
    if (!input) return;
    let control = input.closest(".time-filter-control");
    if (!control) {
      const parentLabel = input.closest("label");
      control = document.createElement("div");
      control.className = "time-filter-control";
      if (parentLabel) {
        parentLabel.parentNode.insertBefore(control, parentLabel);
        control.appendChild(parentLabel);
      } else {
        input.parentNode.insertBefore(control, input);
        control.appendChild(input);
      }
    }

    let row = control.querySelector(".time-filter-label-row");
    if (!row) {
      row = document.createElement("div");
      row.className = "time-filter-label-row";
      const existingLabel = control.querySelector("label");
      if (existingLabel) {
        const nestedInput = existingLabel.querySelector(`#${targetId}`);
        if (nestedInput) control.appendChild(nestedInput);
        existingLabel.htmlFor = targetId;
        if (!existingLabel.textContent.trim()) existingLabel.textContent = label;
        row.appendChild(existingLabel);
      } else {
        const createdLabel = document.createElement("label");
        createdLabel.htmlFor = targetId;
        createdLabel.textContent = label;
        row.appendChild(createdLabel);
      }
      control.insertBefore(row, control.firstChild);
    }

    let button = control.querySelector(`.time-reset[data-time-target="${targetId}"]`);
    if (!button) {
      button = document.createElement("button");
      button.className = "time-reset";
      button.type = "button";
      button.dataset.timeTarget = targetId;
      button.setAttribute("aria-label", `Reset ${label} to any time`);
      button.textContent = "Reset";
      row.appendChild(button);
    }
  });
}

function resetTimeFilter(targetId) {
  const input = document.querySelector(`#${targetId}`);
  if (!input) return;
  input.value = "";
  input.dispatchEvent(new Event("change", { bubbles: true }));
}

function syncStickyFilterOffset() {
  const header = document.querySelector(".site-header");
  if (header) {
    const headerHeight = Math.ceil(header.getBoundingClientRect().height);
    document.documentElement.style.setProperty("--site-header-sticky-height", `${headerHeight}px`);
  }

  const toolbar = document.querySelector(".toolbar");
  if (!toolbar) return;
  const toolbarHeight = Math.ceil(toolbar.getBoundingClientRect().height);
  document.documentElement.style.setProperty("--toolbar-sticky-height", `${toolbarHeight}px`);
}

function setupFilterFlyouts() {
  const filters = document.querySelector(".filters");
  if (!filters) return;

  const groups = [...filters.querySelectorAll(":scope > details")];
  if (!groups.length) return;

  const sideFlyoutBreakpoint = 900;
  let animationFrame = 0;

  const openGroup = () => groups.find((group) => group.open);

  function closeOtherGroups(activeGroup) {
    groups.forEach((group) => {
      if (group !== activeGroup && group.open) group.open = false;
    });
  }

  function syncFlyoutMode() {
    const useSideFlyout = window.innerWidth > sideFlyoutBreakpoint;
    filters.classList.toggle("filters-side-flyout", useSideFlyout);

    if (!useSideFlyout) {
      filters.style.setProperty("--filter-flyout-x-shift", "0px");
      filters.style.setProperty("--filter-flyout-y-shift", "0px");
    }

    positionOpenFlyout();
  }

  function positionOpenFlyout() {
    const group = openGroup();
    if (!group || !filters.classList.contains("filters-side-flyout")) {
      filters.style.setProperty("--filter-flyout-x-shift", "0px");
      filters.style.setProperty("--filter-flyout-y-shift", "0px");
      return;
    }

    const body = group.querySelector(":scope > .filter-body");
    if (!body) return;

    filters.style.setProperty("--filter-flyout-x-shift", "0px");
    filters.style.setProperty("--filter-flyout-y-shift", "0px");

    const rect = body.getBoundingClientRect();
    const edge = 12;
    let xShift = 0;
    let yShift = 0;

    // Prefer extending left, but never let the popout be clipped by the
    // viewport. If the filter rail is close to the left edge, this naturally
    // makes more of the popout overlap the rail, like a native select menu.
    if (rect.left < edge) xShift += edge - rect.left;
    if (rect.right + xShift > window.innerWidth - edge) {
      xShift -= rect.right + xShift - (window.innerWidth - edge);
    }

    const bottomLimit = window.innerHeight - edge;
    if (rect.bottom > bottomLimit) yShift -= rect.bottom - bottomLimit;
    if (rect.top + yShift < edge) yShift += edge - (rect.top + yShift);

    filters.style.setProperty("--filter-flyout-x-shift", `${Math.round(xShift)}px`);
    filters.style.setProperty("--filter-flyout-y-shift", `${Math.round(yShift)}px`);
  }

  function requestFlyoutPosition() {
    if (animationFrame) return;
    animationFrame = window.requestAnimationFrame(() => {
      animationFrame = 0;
      positionOpenFlyout();
    });
  }

  groups.forEach((group) => {
    group.open = false;
    group.addEventListener("toggle", () => {
      if (group.open) closeOtherGroups(group);
      requestFlyoutPosition();
    });
  });

  document.addEventListener("pointerdown", (event) => {
    if (!filters.classList.contains("filters-side-flyout")) return;
    if (filters.contains(event.target)) return;
    const group = openGroup();
    if (group) group.open = false;
  });

  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    const group = openGroup();
    if (!group) return;
    const summary = group.querySelector(":scope > summary");
    group.open = false;
    summary?.focus();
  });

  window.addEventListener("resize", syncFlyoutMode);
  window.addEventListener("scroll", requestFlyoutPosition, { passive: true });

  if ("ResizeObserver" in window) {
    const resizeObserver = new ResizeObserver(requestFlyoutPosition);
    groups.forEach((group) => {
      const body = group.querySelector(":scope > .filter-body");
      if (body) resizeObserver.observe(body);
    });
  }

  syncFlyoutMode();
}

function clearFilters() {
  clearSearchQuery({ refresh: false });
  document.querySelectorAll('.filters input[type="checkbox"]').forEach((input) => { input.checked = false; });
  document.querySelectorAll('#days .day-toggle').forEach((button) => {
    button.dataset.state = "off";
    const label = button.textContent.trim();
    button.setAttribute("aria-label", `${label}: not filtered. Click to include.`);
  });
  const defaultCampus = document.querySelector('input[name="campus"][value="San Diego Campus"]');
  if (defaultCampus) defaultCampus.checked = true;
  document.querySelectorAll('.filters input:not([type="checkbox"]):not(#completed-courses), .filters select').forEach((control) => { control.value = ""; });
  persistMajorProgram("");
  persistHideCompletedCourses(false);
  closeCompletedCourseSuggestions();
  syncClassificationAvailability();
  hideProgramSummary();
  scheduleLoad();
}

async function boot() {
  setupThemePicker();
  refreshHiddenFavoriteVisibility();
  window.setInterval(refreshHiddenFavoriteVisibility, 60 * 1000);
  updateFavoritesCount();
  setupFilterFlyouts();
  syncPageFromHash();
  window.addEventListener("hashchange", syncPageFromHash);
  const adminRefresh = document.querySelector("#admin-refresh");
  if (adminRefresh) adminRefresh.addEventListener("click", loadAdminHealth);
  const adminSeatRefresh = document.querySelector("#admin-seat-refresh-now");
  if (adminSeatRefresh) adminSeatRefresh.addEventListener("click", refreshAllSeatsNow);
  const adminInstructorRefresh = document.querySelector("#admin-instructor-refresh-tba");
  if (adminInstructorRefresh) adminInstructorRefresh.addEventListener("click", refreshTbaProfessorsNow);
  const adminProfessorRefreshAll = document.querySelector("#admin-professor-refresh-all");
  if (adminProfessorRefreshAll) adminProfessorRefreshAll.addEventListener("click", refreshAllProfessorRatings);
  const adminProfessorRefreshForm = document.querySelector("#admin-professor-refresh-form");
  if (adminProfessorRefreshForm) adminProfessorRefreshForm.addEventListener("submit", refreshOneProfessorRating);
  const adminSeatRefreshForm = document.querySelector("#admin-seat-refresh-form");
  if (adminSeatRefreshForm) adminSeatRefreshForm.addEventListener("submit", refreshSpecificCourseSeats);
  setupAdminSeatCoursePicker();
  const removalRefresh = document.querySelector("#admin-removal-refresh");
  removalRefresh?.addEventListener("click", loadRemovalReview);
  window.setInterval(() => {
    if (state.adminAuthenticated && window.location.hash === "#admin") void loadRemovalReview();
  }, 12000);
  const adminProfessorOverrideForm = document.querySelector("#admin-professor-override-form");
  if (adminProfessorOverrideForm) adminProfessorOverrideForm.addEventListener("submit", saveAdminProfessorOverride);
  setupAdminProfessorPicker();
  const adminAnnouncementForm = document.querySelector("#admin-announcement-form");
  if (adminAnnouncementForm) adminAnnouncementForm.addEventListener("submit", sendAdminAnnouncement);
  const adminLoginForm = document.querySelector("#admin-login-form");
  if (adminLoginForm) adminLoginForm.addEventListener("submit", submitAdminLogin);
  const adminLogout = document.querySelector("#admin-logout");
  if (adminLogout) adminLogout.addEventListener("click", logoutAdmin);
  await loadAdminSession();
  const [options, catalogStatus, ratingsStatus] = await Promise.all([
    fetchJson("/api/options"),
    fetchJson("/api/catalog/status").catch((error) => {
      setServiceMessage("catalog-status", safeErrorMessage(error, "Catalog information is temporarily unavailable."));
      return { loaded: false, catalog_years: [], programs: 0, requirements: 0 };
    }),
    fetchJson("/api/ratings/status", { cache: "no-store" }).catch((error) => {
      setServiceMessage("ratings-status", safeErrorMessage(error, "Professor ratings could not be loaded."));
      return null;
    }),
  ]);
  populateOptions(options);
  updateFavoritesCount();
  if (window.location.hash === "#favorites") renderFavoritesPage();
  setupScheduleDrawer();
  setupInboxDrawer();
  await loadAnnouncements();
  window.setInterval(loadAnnouncements, 60000);
  restoreCompletedCourses();
  restoreHideCompletedCourses();
  renderCatalogStatus(catalogStatus);
  if (ratingsStatus) {
    setServiceMessage(
      "ratings-status",
      ratingsStatus.available ? "" : "Professor ratings are currently unavailable.",
    );
  }
  ensureTimeResetButtons();

  document.querySelectorAll("input, select").forEach((control) => {
    if (control.hasAttribute("data-no-search")) return;
    const eventName = control.type === "search" || control.type === "text" || control.type === "number" ? "input" : "change";
    control.addEventListener(eventName, scheduleLoad);
  });
  const hideCompletedCourses = document.querySelector("#hide-completed-courses");
  if (hideCompletedCourses) {
    hideCompletedCourses.addEventListener("change", () => {
      persistHideCompletedCourses(hideCompletedCourses.checked);
    });
  }
  document.querySelector("#clear-filters").addEventListener("click", clearFilters);
  document.querySelector("#program").addEventListener("change", () => {
    const selectedProgram = document.querySelector("#program").value;
    persistMajorProgram(selectedProgram);
    const year = document.querySelector("#catalog-year");
    if (selectedProgram && !year.value && state.options.catalog_years.length === 1) {
      year.value = state.options.catalog_years[0];
    }
    syncClassificationAvailability();
    scheduleProgramSummary();
  });
  document.querySelector("#catalog-year").addEventListener("change", () => {
    syncClassificationAvailability();
    scheduleProgramSummary();
  });
  setupCompletedCoursePicker();
  document.querySelectorAll(".time-reset").forEach((button) => {
    button.addEventListener("click", () => resetTimeFilter(button.dataset.timeTarget));
  });

  syncStickyFilterOffset();
  window.addEventListener("resize", syncStickyFilterOffset);
  if ("ResizeObserver" in window) {
    new ResizeObserver(syncStickyFilterOffset).observe(document.querySelector(".toolbar"));
  }

  document.querySelector("#top-previous-page").addEventListener("click", () => goToPage(state.page - 1));
  document.querySelector("#top-next-page").addEventListener("click", () => goToPage(state.page + 1));
  document.querySelector("#previous-page").addEventListener("click", () => goToPage(state.page - 1));
  document.querySelector("#next-page").addEventListener("click", () => goToPage(state.page + 1));
  await loadCourses({ page: 1 });
  await loadSeatRefreshStatus();
  startSeatPolling();
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) queueSavedSeatInterest();
  });
}

window.addEventListener("error", () => {
  setServiceMessage("unexpected-browser-error", "Something went wrong. Please try again.");
});

window.addEventListener("unhandledrejection", (event) => {
  if (event.reason?.name === "AbortError") return;
  setServiceMessage(
    "unexpected-browser-error",
    safeErrorMessage(event.reason, "Something went wrong. Please try again."),
  );
});

boot().catch((err) => {
  const error = document.querySelector("#error");
  error.textContent = safeErrorMessage(err, "ClassCatalog could not finish loading. Please try again.");
  error.hidden = false;
});
// Inbox drawer outside-click behavior v1
document.addEventListener("click", (event) => {
  if (!state.inboxDrawerOpen) return;

  const target = event.target;
  if (!(target instanceof Element)) return;

  if (target.closest("#inbox-drawer") || target.closest("#inbox-nav")) return;
  closeInboxDrawer();
});
