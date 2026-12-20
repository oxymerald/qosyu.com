"use strict";

/* ================= Утилиты ================= */

const API_BASE = "";
// Opened from the Android app or the installed PWA (start_url carries source=pwa).
const APP_MODE = (() => {
  try {
    if (new URLSearchParams(location.search).get("source") === "pwa") sessionStorage.setItem("qosyu_app", "1");
    return sessionStorage.getItem("qosyu_app") === "1" || matchMedia("(display-mode: standalone)").matches;
  } catch (_) { return false; }
})();
let backGuarded = false;  // see guardBackButton()

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function toast(message, kind = "info") {
  const root = document.getElementById("toastRoot");
  const el = document.createElement("div");
  el.className = `toast ${kind === "error" ? "error" : kind === "success" ? "success" : ""}`;
  el.textContent = message;
  root.appendChild(el);
  while (root.children.length > 3) root.firstElementChild.remove();
  setTimeout(() => el.remove(), 4200);
}

async function api(endpoint, method = "GET", body = null) {
  if (state.demo && !endpoint.startsWith("/public/")) return QosyuDemo.request(endpoint, method, body);
  const headers = {};
  if (body !== null) headers["Content-Type"] = "application/json";
  if (state.token) headers["Authorization"] = `Bearer ${state.token}`;
  const resp = await fetch(`${API_BASE}${endpoint}`, {
    method,
    headers,
    body: body !== null ? JSON.stringify(body) : undefined,
  });
  if (resp.status === 401 && state.token) {
    setSession(null, null);
    showLanding();
    throw new Error(t("toast.sessionExpired"));
  }
  if (!resp.ok) {
    let detail = `Error ${resp.status}`;
    try {
      const data = await resp.json();
      if (typeof data.detail === "string") detail = data.detail;
      else if (Array.isArray(data.detail) && data.detail[0]?.msg) detail = data.detail[0].msg;
    } catch (_) {}
    const err = new Error(detail);
    err.status = resp.status;
    throw err;
  }
  if (resp.status === 204) return null;
  return resp.json();
}

const wasteLabel = (v) => t(`waste.${v}`) === `waste.${v}` ? v : t(`waste.${v}`);
const statusLabel = (v) => (t(`status.${v}`) === `status.${v}` ? v : t(`status.${v}`));
const orderStatusLabel = (v) => (t(`order.${v}`) === `order.${v}` ? v : t(`order.${v}`));

/* ================= Состояние ================= */

const state = {
  token: localStorage.getItem("qosyu_token") || null,
  user: null,
  map: null,
  markersLayer: null,
  zonesLayer: null,
  routeLayer: null,
  chatWs: null,
  chatPartnerId: null,
  chatPartnerName: null,
  chatReconnectTimer: null,
  chatReconnectAttempt: 0,
  leafletLoading: null,
  selectedPoint: null,
  selectedMarker: null,
  mapLoadId: 0,
  routeLoadId: 0,
  sessionId: 0,
  requestOffset: 0,
  currentRouteZoneId: null,
  selectedAddress: null,
  demo: null,
  recyclerFilters: null,
  features: null,
};

function setSession(token, user) {
  document.getElementById("toastRoot").innerHTML = "";
  state.sessionId++;
  state.mapLoadId++;
  clearRoute();
  state.selectedMarker?.remove();
  state.selectedMarker = null;
  state.selectedPoint = null;
  state.requestOffset = 0;
  state.markersLayer?.clearLayers();
  state.zonesLayer?.clearLayers();
  if (state.map) state.map.remove();
  state.map = null;
  state.markersLayer = state.zonesLayer = state.routeLayer = null;
  state.selectedAddress = null;
  assistantHistory.length = 0;
  assistantReady = false;
  document.getElementById("assistantLog").innerHTML = "";
  state.token = token;
  state.user = user;
  state.demo = null;
  state.recyclerFilters = null;
  state.features = null;
  closeChatSocket();
  document.getElementById("demoNotice").classList.add("hidden");
  if (token) localStorage.setItem("qosyu_token", token);
  else localStorage.removeItem("qosyu_token");
  renderHeader();
  updateRoleTabs();
}

/* ================= Ленивая загрузка Leaflet ================= */

function loadLeaflet() {
  if (window.L) return Promise.resolve();
  if (state.leafletLoading) return state.leafletLoading;
  state.leafletLoading = new Promise((resolve, reject) => {
    const css = document.createElement("link");
    css.rel = "stylesheet";
    css.href = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.css";
    css.integrity = "sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=";
    css.crossOrigin = "";
    document.head.appendChild(css);
    const js = document.createElement("script");
    js.src = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js";
    js.integrity = "sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=";
    js.crossOrigin = "";
    js.onload = () => resolve();
    js.onerror = () => {
      state.leafletLoading = null;
      js.remove();
      css.remove();
      reject(new Error(t("map.loadError")));
    };
    document.body.appendChild(js);
  });
  return state.leafletLoading;
}

/* ================= Навигация ================= */

const landingPage = document.getElementById("landingPage");
const cabinetPage = document.getElementById("cabinetPage");
const mainFooter = document.getElementById("mainFooter");
const mainNav = document.getElementById("mainNav");

function showLanding() {
  document.body.classList.remove("workspace");
  landingPage.classList.remove("hidden");
  mainFooter.classList.remove("hidden");
  cabinetPage.classList.add("hidden");
  closeChatSocket();
}

async function showCabinet() {
  if (!state.user) { openLoginModal(); return; }
  document.body.classList.add("workspace");
  landingPage.classList.add("hidden");
  mainFooter.classList.add("hidden");
  cabinetPage.classList.remove("hidden");
  updateRoleTabs();
  activateTab("map");
  renderCabinetSidebar();
  try {
    await initMap();
    await loadMapData();
  } catch (err) { toast(err.message, "error"); }
  refreshUnreadBadge();
}

document.getElementById("brandLink").addEventListener("click", (e) => {
  if (!cabinetPage.classList.contains("hidden")) { e.preventDefault(); showLanding(); }
});

/* ================= Мобильное меню ================= */

const navToggle = document.getElementById("navToggle");
navToggle.addEventListener("click", () => {
  const open = mainNav.classList.toggle("nav-open");
  navToggle.classList.toggle("active", open);
  navToggle.setAttribute("aria-expanded", String(open));
});
mainNav.addEventListener("click", (e) => {
  if (e.target.tagName === "A") {
    mainNav.classList.remove("nav-open");
    navToggle.classList.remove("active");
    navToggle.setAttribute("aria-expanded", "false");
  }
});

/* ================= Язык ================= */

const langSwitch = document.getElementById("langSwitch");
function markActiveLang() {
  langSwitch.querySelectorAll("[data-lang]").forEach((b) =>
    b.classList.toggle("lang-active", b.dataset.lang === getLang())
  );
}
langSwitch.addEventListener("click", (e) => {
  const lang = e.target.closest("[data-lang]")?.dataset.lang;
  if (lang) { setLang(lang); markActiveLang(); }
});
document.addEventListener("langchange", () => {
  renderHeader();
  if (!cabinetPage.classList.contains("hidden")) {
    renderCabinetSidebar();
    const active = document.querySelector(".tab-btn.tab-active")?.dataset.tab;
    if (active) activateTab(active);
    if (state.recyclerFilters) loadMapData();
  }
});

/* ================= Шапка ================= */

function renderHeader() {
  const box = document.getElementById("headerActions");
  if (!state.user) {
    box.innerHTML = `
      <button class="btn btn-outline btn-sm" data-hdr="login">${esc(t("header.login"))}</button>
      <button class="btn btn-wine btn-sm" data-hdr="register">${esc(t("header.register"))}</button>`;
  } else {
    box.innerHTML = `
      <span class="header-user"><strong>${esc(state.user.company_name || state.user.email)}</strong></span>
      <button class="btn btn-wine btn-sm" data-hdr="cabinet">${esc(t("header.cabinet"))}</button>
      <button class="btn btn-outline btn-sm" data-hdr="logout">${esc(t("header.logout"))}</button>`;
  }
}

document.getElementById("headerActions").addEventListener("click", (e) => {
  const action = e.target.closest("[data-hdr]")?.dataset.hdr;
  if (action === "login") openLoginModal();
  if (action === "register") openRegisterModal();
  if (action === "cabinet") showCabinet();
  if (action === "logout") { setSession(null, null); showLanding(); toast(t("toast.loggedOut")); }
});

document.querySelectorAll('[data-action="prototype"]').forEach((btn) =>
  btn.addEventListener("click", () => (state.user ? showCabinet() : openLoginModal()))
);
document.querySelector('[data-action="pilot"]').addEventListener("click", openPilotModal);

/* ================= Модалки ================= */

const modalBackdrop = document.getElementById("modalBackdrop");
const modalContent = document.getElementById("modalContent");

function openModal(html) {
  modalContent.innerHTML = html;
  modalBackdrop.classList.remove("hidden");
  guardBackButton();
}
function closeModal() {
  modalBackdrop.classList.add("hidden");
  modalContent.innerHTML = "";
}
document.getElementById("modalCloseBtn").addEventListener("click", closeModal);
modalBackdrop.addEventListener("click", (e) => { if (e.target === modalBackdrop) closeModal(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeModal(); });

function openLoginModal() {
  openModal(`
    <h3>${esc(t("modal.loginTitle"))}</h3>
    ${demoButtons()}
    <form id="loginForm">
      <label for="loginEmail">${esc(t("modal.email"))}</label>
      <input class="field" id="loginEmail" type="email" required autocomplete="email" />
      <label for="loginPassword">${esc(t("modal.password"))}</label>
      <input class="field" id="loginPassword" type="password" required autocomplete="current-password" />
      <p class="form-error" id="loginError"></p>
      <button class="btn btn-wine" type="submit">${esc(t("modal.loginBtn"))}</button>
    </form>
    <button class="modal-switch" id="toRegister">${esc(t("modal.toRegister"))}</button>`);
  document.getElementById("toRegister").addEventListener("click", openRegisterModal);
  bindDemoButtons();
  document.getElementById("loginForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errorBox = document.getElementById("loginError");
    errorBox.textContent = "";
    try {
      const data = await api("/auth/login", "POST", {
        email: document.getElementById("loginEmail").value.trim(),
        password: document.getElementById("loginPassword").value,
      });
      setSession(data.access_token, data.user);
      closeModal();
      toast(`${t("toast.welcome")}, ${data.user.company_name || data.user.email}!`, "success");
      showCabinet();
    } catch (err) {
      errorBox.textContent = err.message;
    }
  });
}

function openRegisterModal() {
  openModal(`
    <h3>${esc(t("modal.registerTitle"))}</h3>
    <form id="regForm">
      <label for="regCompany">${esc(t("modal.company"))}</label>
      <input class="field" id="regCompany" type="text" required minlength="2" maxlength="120" />
      <label for="regEmail">${esc(t("modal.email"))}</label>
      <input class="field" id="regEmail" type="email" required autocomplete="email" />
      <label for="regPassword">${esc(t("modal.passwordHint"))}</label>
      <input class="field" id="regPassword" type="password" required minlength="8" autocomplete="new-password" />
      <label for="regRole">${esc(t("modal.whoAreYou"))}</label>
      <select class="field" id="regRole">
        <option value="sme">${esc(t("modal.roleSme"))}</option>
        <option value="recycler">${esc(t("modal.roleRecycler"))}</option>
      </select>
      <label class="consent-check"><input type="checkbox" id="regConsent" required />
        <span>${esc(t("consent.label"))} <a href="/privacy?lang=${getLang()}" target="_blank" rel="noopener">${esc(t("footer.privacy"))}</a></span></label>
      <p class="form-error" id="regError"></p>
      <button class="btn btn-wine" type="submit">${esc(t("modal.createAccount"))}</button>
    </form>
    <button class="modal-switch" id="toLogin">${esc(t("modal.toLogin"))}</button>`);
  document.getElementById("toLogin").addEventListener("click", openLoginModal);
  document.getElementById("regForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errorBox = document.getElementById("regError");
    errorBox.textContent = "";
    const email = document.getElementById("regEmail").value.trim();
    const password = document.getElementById("regPassword").value;
    try {
      await api("/auth/register", "POST", {
        email,
        password,
        company_name: document.getElementById("regCompany").value.trim(),
        role: document.getElementById("regRole").value,
        consent: document.getElementById("regConsent").checked,
      });
      const data = await api("/auth/login", "POST", { email, password });
      setSession(data.access_token, data.user);
      closeModal();
      toast(t("toast.accountCreated"), "success");
      showCabinet();
    } catch (err) {
      errorBox.textContent = err.message;
    }
  });
}

/* ================= Вкладки кабинета ================= */

const panes = {
  map: "pane-map",
  requests: "pane-requests",
  chat: "pane-chat",
  market: "pane-market",
  assistant: "pane-assistant",
  admin: "pane-admin",
};

function updateRoleTabs() {
  const role = state.user?.role;
  const isAdmin = role === "admin";
  document.getElementById("tabAdminBtn").classList.toggle("hidden", !isAdmin);
  const reqTab = document.getElementById("tabRequestsBtn");
  if (reqTab) {
    reqTab.classList.toggle("hidden", isAdmin);
    reqTab.textContent = t(role === "recycler" ? "tab.history" : "tab.requests");
  }
  // AI-помощник показываем всем авторизованным (виджет сам сообщит, если ключ не задан)
  document.getElementById("tabAssistantBtn").classList.toggle("hidden", !state.user);
}

function activateTab(name) {
  if (name !== "map") guardBackButton();
  document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("tab-active", b.dataset.tab === name));
  Object.entries(panes).forEach(([key, id]) =>
    document.getElementById(id).classList.toggle("hidden", key !== name)
  );
  if (name === "map" && state.map) setTimeout(() => state.map.invalidateSize(), 60);
  if (name === "requests") loadRequestsHistory();
  if (name === "chat") loadChatPartners();
  if (name === "market") { loadMarketplace(); loadMyOrders(); }
  if (name === "assistant") initAssistant();
  if (name === "admin") loadAdmin();
}

document.getElementById("cabinetTabs").addEventListener("click", (e) => {
  const tab = e.target.closest(".tab-btn")?.dataset.tab;
  if (tab) activateTab(tab);
});

/* ================= Карта ================= */

async function initMap() {
  if (state.map) return;
  const session = state.sessionId;
  await loadLeaflet();
  if (session !== state.sessionId || !state.user || state.map) return;
  state.map = L.map("cabinetMap").setView([47.1167, 51.8833], 12);
  // Base map: OpenStreetMap only. 2GIS stays for address search, routes and "Open in 2GIS".
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors', maxZoom: 19,
  }).addTo(state.map);
  state.markersLayer = L.layerGroup().addTo(state.map);
  state.zonesLayer = L.layerGroup().addTo(state.map);
  state.routeLayer = L.layerGroup().addTo(state.map);
  state.map.on("click", (e) => selectMapPoint(e.latlng));
}

function selectMapPoint(point) {
  if (!state.user || !state.map) return;
  state.selectedPoint = { lat: point.lat, lng: point.lng };
  state.selectedAddress = null;
  const addressField = document.getElementById("reqAddress");
  if (addressField) addressField.value = "";
  if (!state.selectedMarker) {
    state.selectedMarker = L.marker(point, { draggable: true }).addTo(state.map);
    state.selectedMarker.on("dragend", (e) => selectMapPoint(e.target.getLatLng()));
  } else state.selectedMarker.setLatLng(point);
  state.selectedMarker.bindPopup(esc(t(state.user.role === "sme" ? "map.pickup" : "map.start")));
  updateSelectedPoint();
  clearRoute();
}

function updateSelectedPoint() {
  const label = document.getElementById("selectedPointLabel");
  if (label) label.textContent = state.selectedPoint
    ? `${state.selectedAddress ? state.selectedAddress + " · " : ""}${state.selectedPoint.lat.toFixed(5)}, ${state.selectedPoint.lng.toFixed(5)}`
    : t(state.user?.role === "sme" ? "map.notSelected" : "map.depotHint");
}

async function loadMapData(fitFilteredPoints = false) {
  if (!state.map || !state.user) return;
  const loadId = ++state.mapLoadId;
  try {
    if (state.user.role === "sme") {
      const reqs = [];
      let page;
      do {
        page = await api(`/requests/my?limit=100&offset=${reqs.length}`);
        if (loadId !== state.mapLoadId) return;
        reqs.push(...page);
      } while (page.length === 100);
      state.markersLayer.clearLayers();
      state.zonesLayer.clearLayers();
      reqs.forEach((r) => {
        L.circleMarker([r.latitude, r.longitude], {
          bubblingMouseEvents: false,
          radius: 7, color: ["collected", "verified"].includes(r.status) ? "#24815d" : "#990011",
          fillOpacity: 0.8,
        })
          .bindPopup(`#${r.id} · ${esc(wasteLabel(r.waste_type))} — ${esc(r.weight_kg)} ${esc(t("common.kg"))}<br>${esc(statusLabel(r.status))}${pickupDetails(r)}`)
          .addTo(state.markersLayer);
      });
      return;
    }
    if (isPendingRecycler()) return;
    const [open, mine] = await Promise.all([
      api("/clustering/zones/open"),
      state.user.role === "recycler" ? api("/recycler/zones/my") : Promise.resolve([]),
    ]);
    if (loadId !== state.mapLoadId) return;
    let zones = [...open, ...mine];
    const filters = state.user.role === "recycler" ? state.recyclerFilters : null;
    const points = filters ? await api(`/recycler/map-requests?${filters}`) : null;
    if (loadId !== state.mapLoadId) return;
    state.markersLayer.clearLayers();
    state.zonesLayer.clearLayers();
    if (points) {
      const zoneIds = new Set(points.items.map(item => item.zone_id));
      zones = zones.filter(zone => zoneIds.has(zone.id));
      for (const item of points.items) {
        const marker = L.circleMarker([item.latitude, item.longitude], {
          bubblingMouseEvents: false, radius: 7, color: "#990011", fillOpacity: .65,
        });
        marker.bindPopup(() => {
          const popup = document.createElement("div");
          popup.innerHTML = `#${esc(item.id)} · ${esc(item.weight_kg)} ${esc(t("common.kg"))}<br>${esc(statusLabel(item.status))}${pickupDetails(item)}`;
          const button = document.createElement("button");
          button.className = "btn btn-outline btn-sm";
          button.textContent = t("cab.route");
          button.addEventListener("click", () => showZoneRoute(item.zone_id));
          popup.appendChild(button);
          return popup;
        });
        marker.addTo(state.markersLayer);
      }
      if (fitFilteredPoints && points.items.length) {
        const bounds = L.latLngBounds(points.items.map(item => [item.latitude, item.longitude]));
        state.map.fitBounds(bounds, { padding: [24, 24], maxZoom: 16 });
      }
    }
    const filterResult = document.getElementById("recyclerFilterResult");
    if (filterResult) {
      filterResult.textContent = points
        ? `${t("filters.found")} ${points.items.length}${points.truncated ? "+ · " + t("filters.truncated") : ""}`
        : "";
    }
    zones.forEach((z) => {
      L.circle([z.centroid_lat, z.centroid_lon], {
        bubblingMouseEvents: false,
        radius: Math.max(z.radius_km * 1000, 60),
        color: z.status === "open" ? "#990011" : "#24815d",
        weight: 2,
        fillColor: "#FBEEEE",
        fillOpacity: 0.35,
      })
        .bindPopup(() => {
          const box = document.createElement("div");
          box.innerHTML = `#${z.id} · ${z.request_count} · ${esc(z.total_weight_kg)} ${esc(t("common.kg"))}<br>${esc(z.status === "open" ? t("cab.openZones") : t("cab.myZones"))}<br>`;
          const button = document.createElement("button");
          button.className = "btn btn-outline btn-sm";
          button.textContent = t("cab.route");
          button.addEventListener("click", () => showZoneRoute(z.id));
          box.appendChild(button);
          return box;
        })
        .addTo(state.zonesLayer);
    });
  } catch (err) { if (loadId === state.mapLoadId) toast(err.message, "error"); }
}

/* ================= Боковая панель кабинета ================= */

function isPendingRecycler() {
  return state.user?.role === "recycler" && !state.user.is_approved;
}

function renderCabinetSidebar() {
  if (!state.user) return;
  const userCard = document.getElementById("cabinetUserCard");
  const roleLabel = state.user.role === "sme" ? t("benefit.business") : state.user.role === "recycler" ? t("benefit.recycler") : "Admin";
  userCard.innerHTML = `<div style="display:flex;justify-content:space-between;align-items:center;gap:.5rem;flex-wrap:wrap">
    <span><strong>${esc(state.user.company_name || state.user.email)}</strong><span class="role-chip">${esc(roleLabel)}</span></span>
    ${!state.demo ? `<button class="btn btn-outline btn-sm" id="changePassBtn" type="button">${esc(t("cab.changePassword"))}</button>` : ""}
  </div>`;
  document.getElementById("changePassBtn")?.addEventListener("click", openChangePasswordModal);

  const box = document.getElementById("cabinetActions");
  if (state.user.role === "sme") {
    box.innerHTML = `
      <div class="side-block">
        <h3>${esc(t("cab.newRequest"))}</h3>
        <label for="reqType">${esc(t("cab.wasteType"))}</label>
        <select class="field" id="reqType">
          <option value="cardboard">${esc(t("waste.cardboard"))}</option>
          <option value="plastic">${esc(t("waste.plastic"))}</option>
          <option value="glass">${esc(t("waste.glass"))}</option>
          <option value="metal">${esc(t("waste.metal"))}</option>
        </select>
        <label for="reqWeight">${esc(t("cab.weight"))}</label>
        <input class="field" id="reqWeight" type="number" min="1" max="50000" step="0.5" placeholder="15" />
        <p class="meta">${esc(t("map.selectHint"))}</p>
        <p id="selectedPointLabel" class="point-label" aria-live="polite"></p>
        <button class="btn btn-outline btn-sm" id="locateMapBtn" type="button">${esc(t("map.locate"))}</button>
        <label for="reqAddress">${esc(t("cab.address"))}</label>
        <input class="field" id="reqAddress" maxlength="300" value="${esc(state.selectedAddress || "")}" />
        <label for="reqPickupNote">${esc(t("cab.pickupNote"))}</label>
        <textarea class="field" id="reqPickupNote" maxlength="500" rows="2" placeholder="${esc(t("cab.pickupHint"))}"></textarea>
        <details class="form-extra">
          <summary>${esc(t("cab.pickupWindow"))}</summary>
          <p class="meta">${esc(t("cab.pickupWindowHint"))}</p>
          <div class="field-pair">
            <div><label for="reqPickupFrom">${esc(t("cab.pickupFrom"))}</label>
              <input class="field" id="reqPickupFrom" type="time" min="08:00" max="20:00" step="900" /></div>
            <div><label for="reqPickupTo">${esc(t("cab.pickupTo"))}</label>
              <input class="field" id="reqPickupTo" type="time" min="08:00" max="20:00" step="900" /></div>
          </div>
        </details>
        <button class="btn btn-wine" id="createReqBtn">${esc(t("cab.createRequest"))}</button>
      </div>
      <div class="side-block">
        <h3>${esc(t("cab.myRequests"))}</h3>
        <div id="sideRequestsList" class="side-stack"></div>
      </div>
      <div class="side-block">
        <h3>${esc(t("cab.esgReport"))}</h3>
        <div id="sideEsg"></div>
      </div>
      <div class="side-block" id="telegramBlock"></div>`;
    document.getElementById("createReqBtn").addEventListener("click", createRequestFromMap);
    loadSmeSidebar();
    renderTelegramBlock();
  } else if (isPendingRecycler()) {
    box.innerHTML = `<div class="side-block"><p class="meta">${esc(t("cab.pendingApproval"))}</p></div>`;
  } else if (state.user.role === "recycler") {
    box.innerHTML = `
      <div class="side-block">
        <h3>${esc(t("filters.title"))}</h3>
        <form id="recyclerFilters">
          <div class="recycler-filter-range">
            <div><label for="minKg">${esc(t("filters.min"))}</label>
            <input id="minKg" name="min_kg" class="field" type="number" min="0" step="any" /></div>
            <div><label for="maxKg">${esc(t("filters.max"))}</label>
            <input id="maxKg" name="max_kg" class="field" type="number" min="0" step="any" /></div>
          </div>
          <label for="pickupStatus">${esc(t("filters.status"))}</label>
          <select class="field" id="pickupStatus" name="status">
            <option value="">${esc(t("filters.any"))}</option>
            ${["clustered", "assigned", "collected", "verified"].map(status =>
              `<option value="${status}">${esc(statusLabel(status))}</option>`).join("")}
          </select>
          <label for="pickupSearch">${esc(t("filters.query"))}</label>
          <input id="pickupSearch" name="q" class="field" type="search" maxlength="160" />
          <button class="btn btn-wine btn-sm" type="submit">${esc(t("filters.apply"))}</button>
          <button class="btn btn-outline btn-sm" type="reset">${esc(t("filters.reset"))}</button>
          <p class="meta" id="recyclerFilterResult" aria-live="polite"></p>
        </form>
      </div>
      <div class="side-block">
        <h3>${esc(t("map.start"))}</h3>
        <p class="meta">${esc(t("map.startHint"))}</p>
        <p id="selectedPointLabel" class="point-label" aria-live="polite"></p>
        <button class="btn btn-outline btn-sm" id="locateMapBtn" type="button">${esc(t("map.locate"))}</button>
        <button class="btn btn-outline btn-sm" id="resetStartBtn">${esc(t("map.resetStart"))}</button>
      </div>
      <div class="side-block">
        <h3>${esc(t("cab.openZones"))}</h3>
        <div id="sideOpenZones" class="side-stack"></div>
        <button class="btn btn-outline" id="genZonesBtn">${esc(t("cab.genZones"))}</button>
        <details class="form-extra hidden" id="fleetBox">
          <summary>${esc(t("cab.fleet"))}</summary>
          <p class="meta">${esc(t("cab.fleetHint"))}</p>
          <div class="field-pair">
            <div><label for="fleetVehicles">${esc(t("cab.fleetVehicles"))}</label>
              <input class="field" id="fleetVehicles" type="number" min="1" max="10" step="1" placeholder="${esc(t("cab.fleetAuto"))}" /></div>
            <div><label for="fleetCapacity">${esc(t("cab.fleetCapacity"))}</label>
              <input class="field" id="fleetCapacity" type="number" min="10" max="20000" step="10" /></div>
          </div>
        </details>
      </div>
      <div class="side-block">
        <h3>${esc(t("cab.myZones"))}</h3>
        <div id="sideMyZones" class="side-stack"></div>
      </div>
      <div class="side-block" id="telegramBlock"></div>`;
    const filterForm = document.getElementById("recyclerFilters");
    for (const [name, value] of new URLSearchParams(state.recyclerFilters || "")) {
      filterForm.elements.namedItem(name).value = value;
    }
    filterForm.addEventListener("submit", async event => {
      event.preventDefault();
      const params = new URLSearchParams();
      for (const [key, value] of new FormData(filterForm)) {
        if (value.trim()) params.set(key, value.trim());
      }
      if (params.has("min_kg") && params.has("max_kg") && Number(params.get("min_kg")) > Number(params.get("max_kg"))) {
        document.getElementById("recyclerFilterResult").textContent = t("filters.invalid");
        return;
      }
      state.recyclerFilters = params;
      clearRoute();
      await loadMapData(true);
    });
    filterForm.addEventListener("reset", () => {
      state.recyclerFilters = null;
      clearRoute();
      loadMapData();
    });
    document.getElementById("resetStartBtn").addEventListener("click", () => {
      state.selectedMarker?.remove();
      state.selectedMarker = null;
      state.selectedPoint = null;
      updateSelectedPoint();
      clearRoute();
    });
    document.getElementById("genZonesBtn").addEventListener("click", async (e) => {
      const button = e.currentTarget;
      button.disabled = true;
      try {
        const res = await api("/clustering/generate-zones", "POST", fleetOverride());
        toast(res.message, "success");
        if (res.fallback_zones) toast(t("toast.zonesFallback"));
        await loadRecyclerSidebar();
        await loadMapData();
      } catch (err) { toast(err.message, "error"); }
      finally { button.disabled = false; }
    });
    loadRecyclerSidebar();
    loadRoutingSettings();
    renderTelegramBlock();
  } else {
    box.innerHTML = `<div class="side-block"><p class="meta">${esc(t("admin.title"))} → ${esc(t("tab.admin"))}</p></div>
      <div class="side-block" id="telegramBlock"></div>`;
    renderTelegramBlock();
  }
  box.insertAdjacentHTML("afterbegin", `<div class="side-block"><h3>${esc(t("map.searchTitle"))}</h3>
    <form id="mapSearchForm"><label for="mapSearchInput">${esc(t("map.searchHint"))}</label>
      <input id="mapSearchInput" class="field" minlength="3" maxlength="250" required placeholder="${esc(t("map.searchPlaceholder"))}" />
      <button class="btn btn-outline btn-sm" type="submit">${esc(t("map.searchButton"))}</button></form>
    <div id="mapSearchResults" class="side-stack" aria-live="polite"></div></div>`);
  document.getElementById("mapSearchForm").addEventListener("submit", async e => {
    e.preventDefault();
    const button = e.currentTarget.querySelector("button");
    const results = document.getElementById("mapSearchResults");
    const session = state.sessionId;
    button.disabled = true;
    results.textContent = "…";
    try {
      const found = await api(`/maps/search?q=${encodeURIComponent(document.getElementById("mapSearchInput").value.trim())}`);
      if (session !== state.sessionId) return;
      results.textContent = found.items.length ? "" : t("map.noAddresses");
      for (const item of found.items) {
        const choice = document.createElement("button");
        choice.className = "btn btn-outline btn-sm";
        choice.textContent = item.name;
        choice.onclick = async () => {
          try {
            await initMap();
            if (session !== state.sessionId || !state.map) return;
            selectMapPoint({ lat: item.lat, lng: item.lon });
            state.selectedAddress = item.name;
            const addressField = document.getElementById("reqAddress");
            if (addressField) addressField.value = item.name.slice(0, 300);
            updateSelectedPoint();
            state.map.setView([item.lat, item.lon], 17);
            state.selectedMarker.openPopup();
          } catch (err) { if (session === state.sessionId) toast(err.message, "error"); }
        };
        results.appendChild(choice);
      }
    } catch (err) { if (session === state.sessionId) results.textContent = err.message; }
    finally { button.disabled = false; }
  });
  document.getElementById("locateMapBtn")?.addEventListener("click", useCurrentLocation);
  updateSelectedPoint();
}

function useCurrentLocation() {
  if (!navigator.geolocation) {
    toast(t("map.locateUnsupported"), "error");
    return;
  }
  const button = document.getElementById("locateMapBtn");
  if (button) {
    button.disabled = true;
    button.textContent = t("map.locating");
  }
  navigator.geolocation.getCurrentPosition(
    async ({ coords }) => {
      try {
        await initMap();
        selectMapPoint({ lat: coords.latitude, lng: coords.longitude });
        state.selectedAddress = null;
        updateSelectedPoint();
        state.map.setView([coords.latitude, coords.longitude], 16, { animate: true });
        state.selectedMarker.openPopup();
      } finally {
        if (button) { button.disabled = false; button.textContent = t("map.locate"); }
      }
    },
    () => {
      toast(t("map.locateError"), "error");
      if (button) { button.disabled = false; button.textContent = t("map.locate"); }
    },
    { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 },
  );
}

function openChangePasswordModal() {
  openModal(`
    <h3>${esc(t("modal.changePassTitle"))}</h3>
    <form id="changePassForm">
      <label for="curPass">${esc(t("modal.currentPassword"))}</label>
      <input class="field" id="curPass" type="password" required autocomplete="current-password" />
      <label for="newPass">${esc(t("modal.newPassword"))}</label>
      <input class="field" id="newPass" type="password" required minlength="8" autocomplete="new-password" />
      <p class="form-error" id="changePassError"></p>
      <button class="btn btn-wine" type="submit">${esc(t("modal.save"))}</button>
    </form>`);
  document.getElementById("changePassForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errorBox = document.getElementById("changePassError");
    errorBox.textContent = "";
    try {
      const res = await api("/auth/change-password", "POST", {
        current_password: document.getElementById("curPass").value,
        new_password: document.getElementById("newPass").value,
      });
      if (res.access_token) {
        state.token = res.access_token;
        localStorage.setItem("qosyu_token", res.access_token);
      }
      closeModal();
      toast(t("toast.passwordChanged"), "success");
    } catch (err) {
      errorBox.textContent = err.message;
    }
  });
}

/* ================= Telegram-привязка ================= */

async function renderTelegramBlock() {
  const block = document.getElementById("telegramBlock");
  if (!block) return;
  const sessionId = state.sessionId;
  if (!state.features) {
    try { state.features = await api("/auth/features"); }
    catch (_) { state.features = { telegram_enabled: false, telegram_bot: null }; }
  }
  if (sessionId !== state.sessionId) return;
  if (!state.features.telegram_enabled) {
    block.classList.add("hidden");
    block.innerHTML = "";
    return;
  }
  block.classList.remove("hidden");
  if (state.user.telegram_linked) {
    block.innerHTML = `<h3>${esc(t("cab.telegram"))}</h3><p class="status-chip ok" style="font-size:.9rem">${esc(t("cab.telegram.linked"))}</p>`;
    return;
  }
  const botHandle = `@${state.features.telegram_bot || "QosyuBot"}`;
  block.innerHTML = `
    <h3>${esc(t("cab.telegram"))}</h3>
    <p class="meta" style="margin-bottom:.6rem">${esc(t("cab.telegram.hint"))}</p>
    <button class="btn btn-outline" id="tgLinkBtn">${esc(t("cab.telegram.btn"))}</button>`;
  document.getElementById("tgLinkBtn").addEventListener("click", async () => {
    try {
      const { code } = await api("/auth/telegram-link-code", "POST");
      // One tap: the bot receives "/start <code>" and links the account at once.
      const deepLink = state.features.telegram_bot
        ? `https://t.me/${encodeURIComponent(state.features.telegram_bot)}?start=${encodeURIComponent(code)}`
        : "";
      openModal(`
        <h3>${esc(t("modal.tgTitle"))}</h3>
        <div class="policy-text">
          ${deepLink ? `<p><a class="btn btn-wine" href="${esc(deepLink)}" target="_blank" rel="noopener">${esc(t("modal.tgOpen"))}</a></p>
          <p class="meta">${esc(t("modal.tgManual"))}</p>` : ""}
          <p>${esc(t("modal.tgStep1"))} <strong>${esc(botHandle)}</strong></p>
          <p>${esc(t("modal.tgStep2"))}</p>
          <div class="tg-code">${esc(code)}</div>
          <p class="meta">${esc(t("modal.tgCodeHint"))}</p>
        </div>`);
    } catch (err) { toast(err.message, "error"); }
  });
}

// {} without a window, {pickup_from, pickup_to} for a valid one, false otherwise.
function readPickupWindow() {
  const from = document.getElementById("reqPickupFrom").value;
  const to = document.getElementById("reqPickupTo").value;
  if (!from && !to) return {};
  const minutes = value => Number(value.slice(0, 2)) * 60 + Number(value.slice(3, 5));
  if (!from || !to || minutes(from) < 480 || minutes(to) > 1200 || minutes(to) - minutes(from) < 60) return false;
  return { pickup_from: from.slice(0, 5), pickup_to: to.slice(0, 5) };
}

async function createRequestFromMap() {
  const weight = parseFloat(document.getElementById("reqWeight").value);
  if (!Number.isFinite(weight) || weight <= 0 || weight > 50000) { toast(t("toast.needWeight"), "error"); return; }
  if (!state.selectedPoint) { toast(t("map.selectHint"), "error"); return; }
  const pickupWindow = readPickupWindow();
  if (pickupWindow === false) { toast(t("toast.pickupWindow"), "error"); return; }
  const center = { ...state.selectedPoint };
  const button = document.getElementById("createReqBtn");
  if (button.disabled) return;
  button.disabled = true;
  try {
    await api("/requests/create", "POST", {
      waste_type: document.getElementById("reqType").value,
      weight_kg: weight,
      latitude: center.lat,
      longitude: center.lng,
      address: document.getElementById("reqAddress").value.trim() || null,
      pickup_note: document.getElementById("reqPickupNote").value.trim() || null,
      ...pickupWindow,
    });
    toast(t("toast.requestCreated"), "success");
    for (const id of ["reqWeight", "reqPickupNote", "reqPickupFrom", "reqPickupTo"]) document.getElementById(id).value = "";
    await loadSmeSidebar();
    await loadMapData();
  } catch (err) { toast(err.message, "error"); }
  finally { button.disabled = false; }
}

// Cancel while no recycler has taken the request; confirm once it was collected.
function requestActions(r) {
  if (r.status === "pending" || r.status === "clustered") {
    return `<button class="btn btn-outline btn-sm" data-cancel="${esc(r.id)}">${esc(t("cab.cancel"))}</button>`;
  }
  if (r.status === "collected") {
    return `<button class="btn btn-wine btn-sm" data-confirm="${esc(r.id)}">${esc(t("cab.confirmPickup"))}</button>`;
  }
  return "";
}

function actualWeight(r) {
  return r.actual_weight_kg != null
    ? ` (${esc(t("cab.actualWeight"))}: ${esc(r.actual_weight_kg)} ${esc(t("common.kg"))})` : "";
}

function bindRequestActions(box) {
  box.querySelectorAll("[data-cancel], [data-confirm]").forEach((btn) =>
    btn.addEventListener("click", async () => {
      const cancelId = btn.dataset.cancel;
      btn.disabled = true;
      try {
        if (cancelId) await api(`/requests/${cancelId}`, "DELETE");
        else await api(`/requests/${btn.dataset.confirm}/confirm`, "POST");
        toast(t(cancelId ? "toast.requestCancelled" : "toast.pickupConfirmed"), cancelId ? "info" : "success");
        await Promise.all([loadSmeSidebar(), loadRequestsHistory(), loadMapData()]);
      } catch (err) { toast(err.message, "error"); }
      finally { btn.disabled = false; }
    })
  );
}

async function loadSmeSidebar() {
  try {
    const kg = esc(t("common.kg"));
    const reqs = await api("/requests/my?limit=8");
    document.getElementById("sideRequestsList").innerHTML = reqs.length
      ? reqs.map((r) => `
          <div class="list-item">
            <span>${esc(wasteLabel(r.waste_type))} · ${esc(r.weight_kg)} ${kg}${actualWeight(r)}${pickupDetails(r)}</span>
            <span class="item-actions">
              <span class="status-chip ${r.status === "collected" || r.status === "verified" ? "ok" : ""}">${esc(statusLabel(r.status))}</span>
              ${requestActions(r)}
            </span>
          </div>`).join("")
      : `<p class="meta">${esc(t("cab.noRequests"))}</p>`;
    bindRequestActions(document.getElementById("sideRequestsList"));
    const eng = await api("/analytics/esg/sme");
    document.getElementById("sideEsg").innerHTML = `
      <div class="list-item"><span>${esc(t("cab.esg.recycled"))}</span><strong>${esc(eng.total_recycled_kg)} ${kg}</strong></div>
      <div class="list-item"><span>${esc(t("cab.esg.co2"))}<br><small class="meta">${esc(t("co2.formula"))}</small></span><strong>${new Intl.NumberFormat(getLang()).format(eng.co2_saved_kg)} ${kg}</strong></div>
      <div class="list-item"><span>${esc(t("cab.esg.trees"))}</span><strong>${esc(eng.equivalent_trees)}</strong></div>`;
  } catch (err) { toast(err.message, "error"); }
}

async function openCompleteZoneModal(zoneId, declaredWeight) {
  // Weight per pickup point when the zone's requests can be listed; otherwise one total.
  let points = [];
  try {
    const found = await api("/recycler/map-requests?status=assigned");
    points = found.items.filter((p) => String(p.zone_id) === String(zoneId));
  } catch (_) { points = []; }
  const fields = points.length
    ? `<p class="meta">${esc(t("modal.pointWeightsHint"))}</p>` + points.map((p) => `
      <label for="pointWeight${esc(p.id)}">#${esc(p.id)} · ${esc(wasteLabel(p.waste_type))}${p.address ? ` · ${esc(p.address)}` : ""}</label>
      <input class="field" id="pointWeight${esc(p.id)}" data-weight-for="${esc(p.id)}" type="number" min="0.1" max="50000" step="0.1" placeholder="${esc(p.weight_kg)}" />`).join("")
    : `<label for="actualWeightInput">${esc(t("modal.actualWeightLabel"))}</label>
      <input class="field" id="actualWeightInput" type="number" min="0.1" max="1000000" step="0.1" placeholder="${esc(declaredWeight)}" />
      <p class="meta" style="margin-top:.4rem">${esc(t("modal.actualWeightHint"))}</p>`;
  openModal(`
    <h3>${esc(t("modal.completeZoneTitle"))} #${esc(zoneId)}</h3>
    <form id="completeZoneForm">
      ${fields}
      <p class="form-error" id="completeZoneError"></p>
      <button class="btn btn-wine" type="submit">${esc(t("cab.complete"))}</button>
    </form>`);
  document.getElementById("completeZoneForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    let payload = null;
    if (points.length) {
      const weights = {};
      e.currentTarget.querySelectorAll("[data-weight-for]").forEach((input) => {
        const value = input.value.trim();
        if (value) weights[input.dataset.weightFor] = parseFloat(value);
      });
      if (Object.keys(weights).length) payload = { weights };
    } else {
      const raw = document.getElementById("actualWeightInput").value.trim();
      if (raw) payload = { actual_weight_kg: parseFloat(raw) };
    }
    const submitBtn = e.currentTarget.querySelector('button[type="submit"]');
    submitBtn.disabled = true;
    try {
      await api(`/recycler/zones/${zoneId}/complete`, "POST", payload);
      closeModal();
      toast(t("toast.zoneDone"), "success");
      clearRoute();
      await loadRecyclerSidebar();
      await loadMapData();
    } catch (err) {
      document.getElementById("completeZoneError").textContent = err.message;
    } finally { submitBtn.disabled = false; }
  });
}

async function loadRoutingSettings() {
  try {
    const config = await api("/clustering/settings");
    const box = document.getElementById("fleetBox");
    if (!box || config.routing_model !== "qosyu_p") return;
    document.getElementById("fleetCapacity").placeholder = String(config.capacity_kg);
    if (config.vehicles) document.getElementById("fleetVehicles").placeholder = String(config.vehicles);
    box.classList.remove("hidden");
  } catch (_) { /* the override is optional; zones still use the server settings */ }
}

// Fleet override for one run of the routing model; null keeps the server settings.
function fleetOverride() {
  const box = document.getElementById("fleetBox");
  if (!box || box.classList.contains("hidden")) return null;
  const vehicles = Number.parseInt(document.getElementById("fleetVehicles").value, 10);
  const capacity = Number.parseFloat(document.getElementById("fleetCapacity").value);
  const body = {};
  if (vehicles >= 1 && vehicles <= 10) body.vehicles = vehicles;
  if (capacity >= 10 && capacity <= 20000) body.capacity_kg = capacity;
  return Object.keys(body).length ? body : null;
}

async function loadRecyclerSidebar() {
  try {
    const kg = esc(t("common.kg"));
    const open = await api("/clustering/zones/open");
    const openBox = document.getElementById("sideOpenZones");
    openBox.innerHTML = open.length
      ? open.map((z) => `
          <div class="list-item">
            <span>#${z.id}<br /><span class="meta">${z.request_count} · ${esc(z.total_weight_kg)} ${kg}</span></span>
            <span class="zone-buttons">
              <button class="btn btn-outline btn-sm" data-route="${z.id}">${esc(t("cab.route"))}</button>
              <button class="btn btn-wine btn-sm" data-assign="${z.id}">${esc(t("cab.take"))}</button>
            </span>
          </div>`).join("")
      : `<p class="meta">${esc(t("cab.noOpenZones"))}</p>`;
    openBox.querySelectorAll("[data-assign]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        btn.disabled = true;
        try {
          await api(`/recycler/zones/${btn.dataset.assign}/assign`, "POST");
          toast(t("toast.zoneTaken"), "success");
          await loadRecyclerSidebar();
          await loadMapData();
        } catch (err) { toast(err.message, "error"); }
        finally { btn.disabled = false; }
      })
    );
    openBox.querySelectorAll("[data-route]").forEach((btn) =>
      btn.addEventListener("click", () => showZoneRoute(btn.dataset.route))
    );

    const mine = await api("/recycler/zones/my");
    const myBox = document.getElementById("sideMyZones");
    myBox.innerHTML = mine.length
      ? mine.map((z) => `
          <div class="list-item stacked">
            <span>#${z.id}<br /><span class="meta">${z.request_count} · ${esc(z.total_weight_kg)} ${kg}</span></span>
            <span class="item-actions">
              <button class="btn btn-outline btn-sm" data-route="${z.id}">${esc(t("cab.route"))}</button>
              <button class="btn btn-wine btn-sm" data-complete="${z.id}" data-weight="${esc(z.total_weight_kg)}">${esc(t("cab.complete"))}</button>
              <button class="btn btn-outline btn-sm" data-release="${z.id}">${esc(t("cab.releaseZone"))}</button>
            </span>
          </div>`).join("")
      : `<p class="meta">${esc(t("cab.noMyZones"))}</p>`;
    myBox.querySelectorAll("[data-complete]").forEach((btn) =>
      btn.addEventListener("click", () => openCompleteZoneModal(btn.dataset.complete, btn.dataset.weight))
    );
    myBox.querySelectorAll("[data-release]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        if (!window.confirm(t("cab.releaseConfirm"))) return;
        btn.disabled = true;
        try {
          await api(`/recycler/zones/${btn.dataset.release}/release`, "POST");
          toast(t("toast.zoneReleased"), "success");
          clearRoute();
          await loadRecyclerSidebar();
          await loadMapData();
        } catch (err) { toast(err.message, "error"); }
        finally { btn.disabled = false; }
      })
    );
    myBox.querySelectorAll("[data-route]").forEach((btn) =>
      btn.addEventListener("click", () => showZoneRoute(btn.dataset.route))
    );
  } catch (err) { toast(err.message, "error"); }
}

/* ================= Маршрут ================= */

function clearRoute() {
  state.routeLoadId++;
  state.currentRouteZoneId = null;
  if (state.routeLayer) state.routeLayer.clearLayers();
  document.getElementById("routePanel").classList.add("hidden");
}

async function showZoneRoute(zoneId, startOverride) {
  const loadId = ++state.routeLoadId;
  try {
    const start = startOverride || (state.selectedPoint ? { lat: state.selectedPoint.lat, lon: state.selectedPoint.lng } : null);
    const query = start
      ? `?start_lat=${encodeURIComponent(start.lat)}&start_lon=${encodeURIComponent(start.lon)}` : "";
    const route = await api(`/recycler/zones/${zoneId}/route${query}`);
    if (loadId !== state.routeLoadId) return;
    activateTab("map");
    await initMap();
    state.routeLayer.clearLayers();
    state.currentRouteZoneId = Number(zoneId);

    if (route.geometry?.length) {
      if (route.approximate) {
        const drawn = new Set();
        for (let i = 1; i < route.geometry.length; i++) {
          const pair = [route.geometry[i - 1], route.geometry[i]];
          const key = pair.map(p => p.join(",")).sort().join(";");
          if (drawn.has(key)) continue;
          drawn.add(key);
          L.polyline(pair, { color: "#990011", weight: 4, opacity: .85, dashArray: "8 8", interactive: false }).addTo(state.routeLayer);
        }
      } else L.polyline(route.geometry, { color: "#990011", weight: 4, opacity: .85, interactive: false }).addTo(state.routeLayer);
    }
    // Депо
    L.marker([route.start.lat, route.start.lon], {
      icon: L.divIcon({ className: "route-depot", html: "★", iconSize: [26, 26] }),
    }).bindPopup(esc(t("map.start"))).addTo(state.routeLayer);
    const kg = esc(t("common.kg"));
    // Точки по порядку
    route.stops.forEach((s) => {
      L.marker([s.lat, s.lon], {
        icon: L.divIcon({ className: "route-stop", html: String(s.order), iconSize: [26, 26] }),
      })
        .bindPopup(`${s.order}. ${esc(s.company || "")}<br>${esc(wasteLabel(s.waste_type))} — ${esc(s.weight_kg)} ${kg}${pickupDetails(s)}`)
        .addTo(state.routeLayer);
    });
    const bounds = L.latLngBounds(route.geometry.length ? route.geometry : route.stops.map((s) => [s.lat, s.lon]));


    const fast = route.order_source === "qosyu_p_fast" && route.model;
    const multiTrip = fast && (route.trips?.length || 0) > 1;
    const srcLabel = route.source === "2gis" ? t("route.source.2gis") : route.source === "osrm" ? t("route.source.osrm") : t("route.source.heuristic");
    const panel = document.getElementById("routePanel");
    panel.innerHTML = `
      <div class="route-head">
        <strong>${esc(t("route.title"))} #${esc(route.zone_id)}</strong>
        <button id="routeClose" aria-label="close">×</button>
      </div>
      <div class="route-metrics">
        <div><span>${esc(t("route.distance"))}</span><b>${esc(route.distance_km)} ${esc(t("common.km"))}</b></div>
        <div><span>${esc(t("route.eta"))}</span><b>${esc(route.duration_min)} ${esc(t("common.min"))}</b></div>
        <div><span>${esc(t("route.stops"))}</span><b>${route.stops.length}</b></div>
      </div>
      <div class="route-load"><span>${esc(t("route.totalWeight"))}</span><strong>${esc(route.total_weight_kg)} ${kg}</strong></div>
      ${multiTrip ? `<p class="route-note">${route.trips.map(trip => `${esc(t("route.trip"))} ${esc(trip.vehicle)}: ${esc(trip.request_ids.length)} · ${esc(trip.load_kg)} ${kg} · ${esc((trip.distance_m / 1000).toFixed(1))} ${esc(t("common.km"))}`).join("<br>")}</p>` : ""}
      ${route.approximate ? `<p class="route-warning">${esc(t("route.approxWarning"))}</p>` : ""}
      ${route.provider_warning ? `<p class="route-warning">${esc(t("route.providerFallback"))}</p>` : ""}
      ${fast ? `<p class="route-note">${esc(t(route.matrix_source === "osrm_table" ? "route.orderFast" : "route.orderFastEstimate").replace("{q}", route.model?.capacity_kg ?? ""))}</p>`
        : route.order_source === "qosyu_p" ? `<p class="route-note">${esc(t("route.orderModel"))}</p>` : route.order_source === "2gis_matrix" ? `<p class="route-note">${esc(t("public.orderRoad"))}</p>` : route.source === "2gis" && route.order_source === "geographic" ? `<p class="route-warning">${esc(t("public.orderGeo"))}</p>` : ""}
      ${route.model_fallback_reason && route.model_fallback_reason !== "disabled" ? `<p class="route-warning">${esc(t("route.modelFallback"))}</p>` : ""}
      <p class="route-note">${esc(t(fast ? "route.limitsFast" : route.order_source === "qosyu_p" ? "route.limitsModel" : "route.limits"))}</p>
      ${fast ? `<p class="meta">${esc(t("modelDemo.mode"))}: ${esc(route.model.algorithm)} · ${esc(route.model.runtime_ms)} ms · DirectValidator ✓</p>` : ""}
      <ol class="route-list">
        ${route.stops.map((s, i) => `<li class="route-item"><button class="route-stop-button" data-stop="${i}"><span class="route-num">${s.order}</span><span><strong>${esc(s.company || "—")}</strong><br>${multiTrip ? `${esc(t("route.trip"))} ${esc(s.trip)} · ` : ""}${esc(wasteLabel(s.waste_type))} · ${esc(s.weight_kg)} ${kg}${s.planned_at ? ` · ${esc(t("route.plannedAt"))} ${esc(s.planned_at)}` : ""}${pickupDetails(s)}</span></button>${dgisLink(s)}</li>`).join("")}
      </ol>
      <p class="meta route-src">${esc(srcLabel)}. ${esc(t(route.source === "2gis" ? "route.timeHint2gis" : "route.timeHint"))}</p>`;
    panel.classList.remove("hidden");
    setMapSheet(false);
    const mobile = window.matchMedia("(max-width: 760px)").matches;
    if (bounds.isValid()) state.map.fitBounds(bounds, {
      paddingTopLeft: [32, 32],
      paddingBottomRight: mobile ? [32, panel.offsetHeight + 64] : [panel.offsetWidth + 48, 32],
      maxZoom: 16,
    });
    panel.querySelectorAll("[data-stop]").forEach(button => button.addEventListener("click", () => {
      const stop = route.stops[Number(button.dataset.stop)];
      const point = L.latLng(stop.lat, stop.lon);
      state.map.setView(point, 17, { animate: false });
      state.map.panBy(mobile ? [0, panel.offsetHeight / 2] : [panel.offsetWidth / 2, 0], { animate: false });
      state.routeLayer.eachLayer(layer => {
        if (layer.getLatLng && layer.getLatLng().equals(point)) layer.openPopup();
      });
    }));
    document.getElementById("routeClose").addEventListener("click", clearRoute);
  } catch (err) { if (loadId === state.routeLoadId) toast(err.message, "error"); }
}

/* ================= История заявок ================= */

async function loadRequestsHistory() {
  const box = document.getElementById("requestsHistoryList");
  const title = document.getElementById("requestsHistoryTitle");
  const kg = esc(t("common.kg"));
  try {
    const sessionId = state.sessionId;
    if (state.user?.role === "recycler") {
      if (title) title.textContent = t("cab.completedZones");
      const zones = await api(`/recycler/zones/completed?limit=50&offset=${state.requestOffset}`);
      if (sessionId !== state.sessionId) return;
      box.innerHTML = zones.length
        ? zones.map((z) => `
            <div class="list-item">
              <span><strong>#${esc(z.id)}</strong> · ${esc(z.request_count)} · ${esc(z.total_weight_kg)} ${kg}${z.actual_weight_kg != null ? ` (${esc(t("cab.actualWeight"))}: ${esc(z.actual_weight_kg)} ${kg})` : ""}
                <br /><span class="meta">${esc((z.completed_at || "").slice(0, 10))} · CO₂: ${new Intl.NumberFormat(getLang()).format(z.co2_saved_kg)} ${kg}</span></span>
              <span class="status-chip ok">${esc(statusLabel("collected"))}</span>
            </div>`).join("")
        : `<p class="meta">${esc(t("cab.noCompletedZones"))}</p>`;
      box.insertAdjacentHTML("beforeend", `<div class="history-pagination">
        <button class="btn btn-outline btn-sm" id="requestsPrev" ${state.requestOffset === 0 ? "disabled" : ""}>${esc(t("common.previous"))}</button>
        <span>${Math.floor(state.requestOffset / 50) + 1}</span>
        <button class="btn btn-outline btn-sm" id="requestsNext" ${zones.length < 50 ? "disabled" : ""}>${esc(t("common.next"))}</button></div>`);
      document.getElementById("requestsPrev").onclick = () => { state.requestOffset = Math.max(0, state.requestOffset - 50); loadRequestsHistory(); };
      document.getElementById("requestsNext").onclick = () => { state.requestOffset += 50; loadRequestsHistory(); };
      return;
    }
    if (title) title.textContent = t("cab.requestsHistory");
    const reqs = await api(`/requests/my?limit=50&offset=${state.requestOffset}`);
    if (sessionId !== state.sessionId) return;
    box.innerHTML = reqs.length
      ? reqs.map((r) => `
          <div class="list-item">
            <span><strong>${esc(wasteLabel(r.waste_type))}</strong> — ${esc(r.weight_kg)} ${kg}${actualWeight(r)}
              <br /><span class="meta">${esc((r.created_at || "").slice(0, 10))}</span>${pickupDetails(r)}</span>
            <span class="item-actions">
              <span class="status-chip ${r.status === "collected" || r.status === "verified" ? "ok" : ""}">${esc(statusLabel(r.status))}</span>
              ${requestActions(r)}
            </span>
          </div>`).join("")
      : `<p class="meta">${esc(t("cab.noRequests"))}</p>`;
    box.insertAdjacentHTML("beforeend", `<div class="history-pagination">
      <button class="btn btn-outline btn-sm" id="requestsPrev" ${state.requestOffset === 0 ? "disabled" : ""}>${esc(t("common.previous"))}</button>
      <span>${Math.floor(state.requestOffset / 50) + 1}</span>
      <button class="btn btn-outline btn-sm" id="requestsNext" ${reqs.length < 50 ? "disabled" : ""}>${esc(t("common.next"))}</button></div>`);
    document.getElementById("requestsPrev").onclick = () => { state.requestOffset = Math.max(0, state.requestOffset - 50); loadRequestsHistory(); };
    document.getElementById("requestsNext").onclick = () => { state.requestOffset += 50; loadRequestsHistory(); };
    bindRequestActions(box);
  } catch (err) { box.innerHTML = `<p class="meta">${esc(err.message)}</p>`; }
}

/* ================= Чат ================= */

async function refreshUnreadBadge() {
  try {
    const { unread } = await api("/chat/unread-count");
    const badge = document.getElementById("chatUnreadBadge");
    badge.textContent = unread;
    badge.classList.toggle("hidden", !unread);
  } catch (_) {}
}

async function loadChatPartners() {
  const box = document.getElementById("chatPartnersList");
  try {
    const [conversations, partners] = await Promise.all([
      api("/chat/conversations"),
      api("/chat/partners"),
    ]);
    const known = new Set(conversations.map((c) => c.user_id));
    const items = [
      ...conversations.map((c) => ({ ...c, existing: true })),
      ...partners.filter((p) => !known.has(p.user_id)).map((p) => ({ ...p, existing: false })),
    ];
    box.innerHTML = items.length
      ? items.map((item) => `
          <button class="list-item" style="width:100%;text-align:left;cursor:pointer;border:none"
                  data-chat="${item.user_id}" data-name="${esc(item.name)}">
            <span><strong>${esc(item.name)}</strong>
              ${item.existing ? `<br /><span class="meta">${esc((item.last_message || "").slice(0, 40))}</span>` : `<br /><span class="meta">${esc(t("chat.startDialog"))}</span>`}
            </span>
            ${item.unread ? `<span class="badge">${item.unread}</span>` : ""}
          </button>`).join("")
      : `<p class="meta">${esc(t("chat.noPartners"))}</p>`;
    box.querySelectorAll("[data-chat]").forEach((btn) =>
      btn.addEventListener("click", () => openChat(parseInt(btn.dataset.chat, 10), btn.dataset.name))
    );
  } catch (err) { box.innerHTML = `<p class="meta">${esc(err.message)}</p>`; }
}

function closeChatSocket() {
  if (state.chatReconnectTimer) {
    clearTimeout(state.chatReconnectTimer);
    state.chatReconnectTimer = null;
  }
  state.chatReconnectAttempt = 0;
  if (state.chatWs) {
    state.chatWs.onclose = null;
    state.chatWs.close();
    state.chatWs = null;
  }
  state.chatPartnerId = null;
}

function appendChatBubble(msg, own) {
  const box = document.getElementById("chatMessages");
  const bubble = document.createElement("div");
  bubble.className = `chat-bubble ${own ? "own" : ""}`;
  const time = msg.time ? new Date(msg.time).toLocaleString(getLang(), { hour: "2-digit", minute: "2-digit", day: "2-digit", month: "2-digit" }) : "";
  bubble.innerHTML = `${esc(msg.message)}<time>${esc(time)}</time>`;
  box.appendChild(bubble);
  box.scrollTop = box.scrollHeight;
}

async function openChat(partnerId, partnerName, isReconnect = false) {
  if (!isReconnect) {
    closeChatSocket();
    state.chatPartnerId = partnerId;
    state.chatPartnerName = partnerName;
    document.getElementById("chatHead").textContent = partnerName;
    document.getElementById("chatForm").classList.remove("hidden");
    const box = document.getElementById("chatMessages");
    box.innerHTML = "";
    try {
      const history = await api(`/chat/history/${partnerId}?limit=50`);
      if (state.chatPartnerId !== partnerId) return;
      history.messages.forEach((m) => appendChatBubble(m, m.from === state.user.id));
    } catch (err) { toast(err.message, "error"); }
  } else if (state.chatWs) {
    state.chatWs.onclose = null;
    state.chatWs.close();
    state.chatWs = null;
  }

  const proto = location.protocol === "https:" ? "wss" : "ws";
  if (state.demo) return;
  let ticket;
  try {
    ({ ticket } = await api("/chat/ws-ticket", "POST", { receiver_id: partnerId }));
  } catch (err) {
    if (!isReconnect) toast(err.message, "error");
    return;
  }
  if (state.chatPartnerId !== partnerId || !state.token) return;
  const ws = new WebSocket(`${proto}://${location.host}/chat/ws/${partnerId}?ticket=${encodeURIComponent(ticket)}`);
  state.chatWs = ws;
  ws.onopen = () => { state.chatReconnectAttempt = 0; };
  ws.onmessage = (e) => {
    try {
      const data = JSON.parse(e.data);
      if (data.type === "message" && (data.own || data.from === state.chatPartnerId)) {
        appendChatBubble(data, Boolean(data.own));
      } else if (data.type === "error") {
        toast(data.detail, "error");
      }
      refreshUnreadBadge();
    } catch (_) {}
  };
  ws.onclose = () => {
    if (state.chatPartnerId === partnerId && state.chatReconnectAttempt < 5) {
      const delay = Math.min(3000 * (2 ** state.chatReconnectAttempt), 30000);
      state.chatReconnectAttempt++;
      state.chatReconnectTimer = setTimeout(() => {
        if (state.chatPartnerId === partnerId) openChat(partnerId, partnerName, true);
      }, delay);
    }
  };
}

document.getElementById("chatForm").addEventListener("submit", (e) => {
  e.preventDefault();
  const input = document.getElementById("chatInput");
  const text = input.value.trim();
  if (!text || !state.chatWs || state.chatWs.readyState !== WebSocket.OPEN) return;
  state.chatWs.send(JSON.stringify({ message: text }));
  input.value = "";
});

/* ================= Маркетплейс ================= */

async function loadMarketplace() {
  const box = document.getElementById("marketplaceListings");
  const kg = esc(t("common.kg"));
  try {
    const listings = await api("/marketplace/listings");
    box.innerHTML = listings.length
      ? listings.map((l) => `
          <article class="market-card">
            <div class="head">
              <span class="type">${esc(wasteLabel(l.waste_type))}</span>
              <span class="price">${esc(l.price_per_kg)} ₸/${kg}</span>
            </div>
            <p class="desc">${esc(l.description || t("market.noDesc"))}</p>
            <p class="meta">${esc(t("market.minLot"))}: ${esc(l.min_kg)} ${kg}${l.available_kg != null ? ` · ${esc(t("market.available"))}: ${esc(l.available_kg)} ${kg}` : ""}</p>
            ${l.user_id !== state.user.id
              ? `<button class="btn btn-wine btn-sm" data-order="${l.id}" data-min="${esc(l.min_kg)}">${esc(t("market.order"))}</button>`
              : `<p class="meta">${esc(t("market.yourListing"))}</p>`}
          </article>`).join("")
      : `<p class="meta">${esc(t("market.noListings"))}</p>`;
    box.querySelectorAll("[data-order]").forEach((btn) =>
      btn.addEventListener("click", () => openOrderModal(parseInt(btn.dataset.order, 10), parseFloat(btn.dataset.min)))
    );
  } catch (err) { box.innerHTML = `<p class="meta">${esc(err.message)}</p>`; }
}

function openOrderModal(listingId, minKg) {
  openModal(`
    <h3>${esc(t("modal.orderTitle"))}</h3>
    <form id="orderForm">
      <label for="orderQty">${esc(t("modal.qty"))} (${esc(t("market.minLot"))} ${esc(minKg || 0)})</label>
      <input class="field" id="orderQty" type="number" min="${esc(minKg || 0.1)}" step="0.5" required />
      <p class="form-error" id="orderError"></p>
      <button class="btn btn-wine" type="submit">${esc(t("modal.sendOrder"))}</button>
    </form>`);
  document.getElementById("orderForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const res = await api("/marketplace/orders", "POST", {
        listing_id: listingId,
        quantity_kg: parseFloat(document.getElementById("orderQty").value),
      });
      closeModal();
      toast(`${t("toast.orderPlaced")} ${res.total} ₸`, "success");
      loadMarketplace();
      loadMyOrders();
    } catch (err) {
      document.getElementById("orderError").textContent = err.message;
    }
  });
}

document.getElementById("addListingBtn").addEventListener("click", () => {
  openModal(`
    <h3>${esc(t("modal.listingTitle"))}</h3>
    <form id="listingForm">
      <label for="lstType">${esc(t("cab.wasteType"))}</label>
      <select class="field" id="lstType">
        <option value="cardboard">${esc(t("waste.cardboard"))}</option>
        <option value="plastic">${esc(t("waste.plastic"))}</option>
        <option value="glass">${esc(t("waste.glass"))}</option>
        <option value="metal">${esc(t("waste.metal"))}</option>
      </select>
      <label for="lstPrice">${esc(t("modal.pricePerKg"))}</label>
      <input class="field" id="lstPrice" type="number" min="1" step="1" required />
      <label for="lstMin">${esc(t("modal.minLot"))}</label>
      <input class="field" id="lstMin" type="number" min="0" step="1" value="0" />
      <label for="lstAvail">${esc(t("modal.availVol"))}</label>
      <input class="field" id="lstAvail" type="number" min="1" step="1" />
      <label for="lstDesc">${esc(t("modal.description"))}</label>
      <input class="field" id="lstDesc" type="text" maxlength="2000" />
      <p class="form-error" id="lstError"></p>
      <button class="btn btn-wine" type="submit">${esc(t("modal.publish"))}</button>
    </form>`);
  document.getElementById("listingForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const avail = document.getElementById("lstAvail").value;
    try {
      await api("/marketplace/listings", "POST", {
        waste_type: document.getElementById("lstType").value,
        price_per_kg: parseFloat(document.getElementById("lstPrice").value),
        min_kg: parseFloat(document.getElementById("lstMin").value) || 0,
        available_kg: avail ? parseFloat(avail) : null,
        description: document.getElementById("lstDesc").value.trim() || null,
      });
      closeModal();
      toast(t("toast.listingPublished"), "success");
      loadMarketplace();
    } catch (err) {
      document.getElementById("lstError").textContent = err.message;
    }
  });
});

async function loadMyOrders() {
  const box = document.getElementById("myOrdersList");
  try {
    const orders = await api("/marketplace/orders/my");
    box.innerHTML = orders.length
      ? orders.map((o) => {
          const actions = [];
          if (o.is_seller && o.status === "pending") {
            actions.push(`<button class="btn btn-wine btn-sm" data-ostatus="accepted" data-oid="${o.id}">${esc(t("order.accept"))}</button>`);
            actions.push(`<button class="btn btn-outline btn-sm" data-ostatus="cancelled" data-oid="${o.id}">${esc(t("order.reject"))}</button>`);
          }
          if (o.is_seller && o.status === "accepted") {
            actions.push(`<button class="btn btn-wine btn-sm" data-ostatus="completed" data-oid="${o.id}">${esc(t("order.complete"))}</button>`);
          }
          if (!o.is_seller && o.status === "pending") {
            actions.push(`<button class="btn btn-outline btn-sm" data-ostatus="cancelled" data-oid="${o.id}">${esc(t("cab.cancel"))}</button>`);
          }
          return `
            <div class="list-item">
              <span><strong>#${o.id}</strong> · ${esc(wasteLabel(o.waste_type))} · ${esc(o.quantity_kg)} ${esc(t("common.kg"))} · ${esc(o.total_price)} ₸
                <br /><span class="meta">${o.is_seller ? esc(t("market.seller")) : esc(t("market.buyer"))} · ${esc((o.created_at || "").slice(0, 10))}</span></span>
              <span style="display:flex;gap:.4rem;align-items:center">
                <span class="status-chip ${o.status === "completed" ? "ok" : o.status === "cancelled" ? "warn" : ""}">${esc(orderStatusLabel(o.status))}</span>
                ${actions.join("")}
              </span>
            </div>`;
        }).join("")
      : `<p class="meta">${esc(t("market.noOrders"))}</p>`;
    box.querySelectorAll("[data-ostatus]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        try {
          await api(`/marketplace/orders/${btn.dataset.oid}/status`, "PUT", { status: btn.dataset.ostatus });
          toast(t("toast.orderUpdated"), "success");
          loadMyOrders();
          loadMarketplace();
        } catch (err) { toast(err.message, "error"); }
      })
    );
  } catch (err) { box.innerHTML = `<p class="meta">${esc(err.message)}</p>`; }
}

/* ================= AI-помощник ================= */

async function showAiSelection(action) {
  const sessionId = state.sessionId;
  if (action.type === "show_route") {
    await showZoneRoute(action.zone_id, action.start);
    return;
  }
  const kind = action.type === "show_requests" ? "requests" : "zones";
  const items = await api(`/ai/map/${kind}`, "POST", { ids: action.ids });
  if (sessionId !== state.sessionId) return;
  activateTab("map");
  await initMap();
  clearRoute();
  state.mapLoadId++;
  state.markersLayer.clearLayers();
  state.zonesLayer.clearLayers();
  const points = [];
  for (const item of items) {
    const point = kind === "requests" ? [item.latitude, item.longitude] : [item.centroid_lat, item.centroid_lon];
    points.push(point);
    const marker = L.circleMarker(point, { radius: 9, color: "#990011", fillOpacity: .8, bubblingMouseEvents: false });
    const box = document.createElement("div");
    box.textContent = kind === "requests"
      ? `#${item.id} · ${wasteLabel(item.waste_type)} · ${item.weight_kg} ${t("common.kg")} · ${statusLabel(item.status)}`
      : `#${item.id} · ${item.request_count} · ${item.total_weight_kg} ${t("common.kg")}`;
    if (kind === "zones") {
      const button = document.createElement("button");
      button.className = "btn btn-outline btn-sm";
      button.textContent = t("cab.route");
      button.onclick = () => showZoneRoute(item.id);
      box.appendChild(document.createElement("br"));
      box.appendChild(button);
    }
    marker.bindPopup(box).addTo(state.markersLayer);
  }
  if (points.length) state.map.fitBounds(L.latLngBounds(points), { padding: [45, 45], maxZoom: 15 });
}

function appendAssistantActions(actions, log) {
  if (!Array.isArray(actions)) return;
  const group = document.createElement("div");
  group.className = "assistant-actions";
  for (const action of actions.slice(0, 5)) {
    if (!["show_requests", "show_zones", "show_route"].includes(action.type)) continue;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn btn-outline btn-sm";
    button.textContent = action.type === "show_route" ? `${t("cab.route")} #${action.zone_id}`
      : `${t(action.type === "show_requests" ? "assistant.showRequests" : "assistant.showZones")} (${action.ids.length})`;
    button.onclick = async () => {
      button.disabled = true;
      try { await showAiSelection(action); }
      catch (err) { toast(err.message, "error"); }
      finally { button.disabled = false; }
    };
    group.appendChild(button);
  }
  if (group.children.length) log.appendChild(group);
}

let assistantReady = false;
async function initAssistant() {
  const log = document.getElementById("assistantLog");
  if (assistantReady) return;
  const sessionId = state.sessionId;
  try {
    const status = await api("/ai/status");
    if (sessionId !== state.sessionId) return;
    document.getElementById("assistantInput").disabled = !status.available;
    document.querySelector("#assistantForm button").disabled = !status.available;
    if (!status.available) {
      log.innerHTML = `<div class="assistant-msg bot">${esc(t(state.demo ? "demo.ai" : "assistant.setupNeeded"))}</div>`;
      document.getElementById("assistantInput").disabled = true;
      return;
    }
  } catch (err) { toast(err.message, "error"); return; }
  assistantReady = true;
  log.innerHTML = `<div class="assistant-msg bot">${esc(t("assistant.greeting"))}</div>`;
}

const assistantHistory = [];
document.getElementById("assistantForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const input = document.getElementById("assistantInput");
  const text = input.value.trim();
  if (!text || input.disabled) return;
  const sessionId = state.sessionId;
  const button = document.querySelector("#assistantForm button");
  input.disabled = true;
  button.disabled = true;
  const log = document.getElementById("assistantLog");
  log.insertAdjacentHTML("beforeend", `<div class="assistant-msg user">${esc(text)}</div>`);
  input.value = "";
  log.scrollTop = log.scrollHeight;
  const typing = document.createElement("div");
  typing.className = "assistant-msg bot typing";
  typing.textContent = "…";
  log.appendChild(typing);
  log.scrollTop = log.scrollHeight;
  try {
    const res = await api("/ai/assistant", "POST", {
      message: text, history: assistantHistory.slice(-8),
      map_start: state.selectedPoint ? { lat: state.selectedPoint.lat, lon: state.selectedPoint.lng } : null,
      selected_zone_id: state.currentRouteZoneId,
    });
    if (sessionId !== state.sessionId) return;
    typing.remove();
    log.insertAdjacentHTML("beforeend", `<div class="assistant-msg bot">${esc(res.reply)}</div>`);
    appendAssistantActions(res.actions, log);
    assistantHistory.push({ role: "user", content: text }, { role: "assistant", content: res.reply });
  } catch (err) {
    if (sessionId !== state.sessionId) return;
    typing.remove();
    log.insertAdjacentHTML("beforeend", `<div class="assistant-msg bot">${esc(err.message)}</div>`);
  } finally {
    if (sessionId === state.sessionId) { input.disabled = false; button.disabled = false; }
  }
  log.scrollTop = log.scrollHeight;
});

/* ================= Админ-панель ================= */

function barChart(items, valueKey, labelKey, unit) {
  const max = Math.max(...items.map((i) => i[valueKey]), 1);
  return `<div class="bar-chart">${items
    .map((i) => {
      const pct = Math.round((i[valueKey] / max) * 100);
      return `<div class="bar-row" title="${esc(i[labelKey])}: ${esc(i[valueKey])}${unit}">
        <span class="bar-label">${esc(i[labelKey])}</span>
        <span class="bar-track"><span class="bar-fill" style="width:${pct}%"></span></span>
        <span class="bar-val">${esc(i[valueKey])}</span>
      </div>`;
    })
    .join("")}</div>`;
}

async function loadAdmin() {
  try {
    const s = await api("/admin/stats");
    document.getElementById("adminStats").innerHTML = `
      <div class="admin-tile"><span class="tile-num">${s.users.total}</span><span class="tile-cap">${esc(t("admin.users"))}</span></div>
      <div class="admin-tile"><span class="tile-num">${s.users.recycler}</span><span class="tile-cap">${esc(t("admin.recyclers"))}</span></div>
      <div class="admin-tile"><span class="tile-num">${s.requests.total}</span><span class="tile-cap">${esc(t("admin.requestsTotal"))}</span></div>
      <div class="admin-tile"><span class="tile-num">${s.esg.collected_kg}</span><span class="tile-cap">${esc(t("admin.collected"))}</span></div>
      <div class="admin-tile"><span class="tile-num">${new Intl.NumberFormat(getLang()).format(s.esg.co2_saved_kg)}</span><span class="tile-cap">${esc(t("admin.co2"))}</span><small class="meta">${esc(t("co2.formula"))}</small></div>
      <div class="admin-tile"><span class="tile-num">${s.zones.open}</span><span class="tile-cap">${esc(t("admin.openZones"))}</span></div>`;

    // Серия за 14 дней — SVG-линия
    document.getElementById("adminChartSeries").innerHTML = lineChartSVG(s.requests_series_14d);
    // Распределение по типам — бары
    const waste = s.waste_distribution.map((w) => ({ label: wasteLabel(w.waste_type), value: w.weight_kg }));
    document.getElementById("adminChartWaste").innerHTML = waste.length
      ? barChart(waste, "value", "label", ` ${t("common.kg")}`)
      : `<p class="meta">—</p>`;

    const insights = await api("/ai/insights");
    document.getElementById("adminInsights").innerHTML = insights.recommendations
      .map((r) => `<li>${esc(r)}</li>`)
      .join("");
  } catch (err) { toast(err.message, "error"); }
  loadAdminUsers();
  loadAdminPilots();
  loadAdminRequests();
  loadAdminRoutingRuns();
  loadAdminPilotMetrics();
}

async function loadAdminPilotMetrics() {
  const box = document.getElementById("adminPilotMetrics");
  if (!box) return;
  try {
    const m = await api("/admin/pilot-metrics?days=30");
    const show = (value, suffix = "") => value == null ? "—" : `${new Intl.NumberFormat(getLang()).format(value)}${suffix}`;
    const tiles = [
      [m.requests.created, "metrics.requests"],
      [m.requests.collected, "metrics.collected"],
      [m.requests.confirmation_rate_pct, "metrics.confirmed", "%"],
      [m.kg_collected, "metrics.kg"],
      [m.trips.count, "metrics.trips"],
      [m.trips.kg_mean, "metrics.kgPerTrip"],
      [m.trips.km_mean, "metrics.kmPerTrip"],
      [m.trips.kg_per_km, "metrics.kgPerKm"],
      [m.wait_hours.to_pickup.median, "metrics.waitPickup"],
      [m.businesses.repeat_rate_pct, "metrics.repeat", "%"],
      [m.routing.saved_vs_b1_pct, "metrics.savingB1", "%"],
      [m.routing.saved_vs_b0_pct, "metrics.savingB0", "%"],
    ];
    box.innerHTML = `<div class="admin-tiles">${tiles.map(([value, key, suffix]) =>
      `<div class="admin-tile"><span class="tile-num">${esc(show(value, suffix))}</span><span class="tile-cap">${esc(t(key))}</span></div>`).join("")}</div>
      <p class="meta">${esc(t("metrics.note"))} ${esc(m.routing_model)}</p>`;
  } catch (err) { box.textContent = err.message; }
}

document.getElementById("pilotCsvBtn")?.addEventListener("click", async event => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    const response = await fetch(`${API_BASE}/admin/pilot-metrics?days=30&format=csv`, {
      headers: { Authorization: `Bearer ${state.token}` },
    });
    if (!response.ok) throw new Error(`Error ${response.status}`);
    const link = document.createElement("a");
    link.href = URL.createObjectURL(await response.blob());
    link.download = "qosyu_pilot_30d.csv";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  } catch (err) { toast(err.message, "error"); }
  finally { button.disabled = false; }
});

async function loadAdminRoutingRuns() {
  const box = document.getElementById("adminRoutingRuns");
  try {
    const s = await api("/admin/routing-stats?limit=1");
    if (!s.runs) { box.textContent = t("admin.routingEmpty"); return; }
    const pct = name => s.savings_vs[name]?.distance_m?.saved_pct ?? "—";
    box.textContent = t("admin.routingSummary").replace(/\{(\w+)\}/g, (_, key) => ({
      runs: s.runs, model: s.model_runs, fallback: s.fallback_runs, b1: pct("B1"), b0: pct("B0"),
      median: s.runtime_ms?.median ?? "—",
    })[key]);
  } catch (err) { box.textContent = err.message; }
}

// The export needs the bearer token, so it is fetched and saved as a blob.
document.getElementById("routingCsvBtn")?.addEventListener("click", async event => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    const response = await fetch(`${API_BASE}/admin/routing-stats?format=csv`, {
      headers: { Authorization: `Bearer ${state.token}` },
    });
    if (!response.ok) throw new Error(`Error ${response.status}`);
    const link = document.createElement("a");
    link.href = URL.createObjectURL(await response.blob());
    link.download = "routing_runs.csv";
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  } catch (err) { toast(err.message, "error"); }
  finally { button.disabled = false; }
});

function lineChartSVG(series) {
  const w = 560, h = 160, pad = 24;
  const counts = series.map((d) => d.count);
  const max = Math.max(...counts, 1);
  const stepX = (w - pad * 2) / Math.max(series.length - 1, 1);
  const points = series.map((d, i) => {
    const x = pad + i * stepX;
    const y = h - pad - (d.count / max) * (h - pad * 2);
    return [x, y];
  });
  const path = points.map(([x, y], i) => `${i === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const area = `${path} L${points[points.length - 1][0].toFixed(1)},${h - pad} L${pad},${h - pad} Z`;
  const dots = points.map(([x, y]) => `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="3" fill="#990011" />`).join("");
  const labels = series
    .map((d, i) => (i % 2 === 0 ? `<text x="${(pad + i * stepX).toFixed(1)}" y="${h - 6}" font-size="9" fill="#706A6B" text-anchor="middle">${d.date.slice(5)}</text>` : ""))
    .join("");
  return `<svg viewBox="0 0 ${w} ${h}" class="line-chart" role="img">
    <path d="${area}" fill="#FBEEEE" />
    <path d="${path}" fill="none" stroke="#990011" stroke-width="2" />
    ${dots}${labels}
  </svg>`;
}

let adminSearchTimer = null;
document.getElementById("adminUserSearch").addEventListener("input", (e) => {
  clearTimeout(adminSearchTimer);
  const q = e.target.value.trim();
  adminSearchTimer = setTimeout(() => loadAdminUsers(q), 300);
});

async function loadAdminUsers(search = "") {
  const box = document.getElementById("adminUsersList");
  try {
    const users = await api(`/admin/users?limit=50${search ? `&search=${encodeURIComponent(search)}` : ""}`);
    box.innerHTML = users
      .map((u) => `
        <div class="list-item">
          <span><strong>${esc(u.company_name || u.email)}</strong> <span class="role-chip">${esc(u.role)}</span>
            ${u.telegram_linked ? "✈️" : ""}
            <br /><span class="meta">${esc(u.email)} · ${esc((u.created_at || "").slice(0, 10))}</span>
            ${!u.is_active ? `<br /><span class="status-chip warn">${esc(t("admin.blocked"))}</span>` : ""}</span>
          <span class="item-actions">
          ${u.role === "recycler"
            ? `<button class="btn btn-sm ${u.is_approved ? "btn-outline" : "btn-wine"}" data-approve="${u.id}" data-value="${u.is_approved ? "0" : "1"}">${esc(t(u.is_approved ? "admin.revoke" : "admin.approve"))}</button>`
            : ""}
          ${u.role !== "admin"
            ? `<button class="btn btn-sm ${u.is_active ? "btn-outline" : "btn-wine"}" data-toggle="${u.id}" data-active="${u.is_active ? "0" : "1"}">${u.is_active ? esc(t("admin.block")) : esc(t("admin.unblock"))}</button>`
            : ""}
          </span>
        </div>`)
      .join("");
    box.querySelectorAll("[data-approve]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        try {
          await api(`/admin/users/${btn.dataset.approve}`, "PATCH", { is_approved: btn.dataset.value === "1" });
          loadAdminUsers(search);
        } catch (err) { toast(err.message, "error"); }
      })
    );
    box.querySelectorAll("[data-toggle]").forEach((btn) =>
      btn.addEventListener("click", async () => {
        try {
          const activate = btn.dataset.active === "1";
          await api(`/admin/users/${btn.dataset.toggle}`, "PATCH", { is_active: activate });
          toast(activate ? t("toast.userUnblocked") : t("toast.userBlocked"), "success");
          loadAdminUsers(search);
        } catch (err) { toast(err.message, "error"); }
      })
    );
  } catch (err) { box.innerHTML = `<p class="meta">${esc(err.message)}</p>`; }
}

async function loadAdminPilots() {
  const box = document.getElementById("adminPilotList");
  if (!box) return;
  try {
    const items = await api("/admin/pilot-applications?limit=50");
    box.innerHTML = items.length
      ? items.map((p) => `
          <div class="list-item">
            <span><strong>${esc(p.company_name)}</strong> <span class="role-chip">${esc((p.language || "ru").toUpperCase())}</span>
              <br /><span class="meta">${esc(p.contact)} · ${esc((p.created_at || "").slice(0, 10))}</span>
              ${p.comment ? `<br /><span class="meta pickup-note">${esc(p.comment)}</span>` : ""}</span>
          </div>`).join("")
      : `<p class="meta">${esc(t("admin.noPilots"))}</p>`;
  } catch (err) { box.innerHTML = `<p class="meta">${esc(err.message)}</p>`; }
}

async function loadAdminRequests() {
  const box = document.getElementById("adminRequestsList");
  if (!box) return;
  const kg = esc(t("common.kg"));
  try {
    const items = await api("/admin/requests?limit=30");
    box.innerHTML = items.length
      ? items.map((r) => `
          <div class="list-item">
            <span><strong>#${esc(r.id)}</strong> · ${esc(r.company || "—")} · ${esc(wasteLabel(r.waste_type))} · ${esc(r.weight_kg)} ${kg}
              <br /><span class="meta">${esc((r.created_at || "").slice(0, 10))}</span></span>
            <span class="status-chip ${r.status === "collected" || r.status === "verified" ? "ok" : ""}">${esc(statusLabel(r.status))}</span>
          </div>`).join("")
      : `<p class="meta">${esc(t("admin.noRequests"))}</p>`;
  } catch (err) { box.innerHTML = `<p class="meta">${esc(err.message)}</p>`; }
}

/* ================= Старт ================= */

(async function init() {
  applyTranslations();
  markActiveLang();
  renderHeader();
  updateRoleTabs();
  if (state.token) {
    try {
      state.user = await api("/auth/me");
      setSession(state.token, state.user);
    } catch (_) {
      setSession(null, null);
    }
  }
  // The installed app opens straight into the cabinet when the user is logged in.
  if (APP_MODE && state.user) showCabinet();
})();

/* ================= Installed app (Android / PWA) ================= */

if (typeof navigator !== "undefined" && "serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}

// Android's back button walks the browser history. While a modal or a tab other than
// the map is open, one history entry is kept in reserve, so "back" closes it instead
// of leaving the app.
function guardBackButton() {
  if (!APP_MODE || backGuarded) return;
  history.pushState({ qosyuBack: true }, "");
  backGuarded = true;
}
window.addEventListener("popstate", () => {
  if (!backGuarded) return;
  backGuarded = false;
  const activeTab = document.querySelector(".tab-btn.tab-active")?.dataset.tab;
  if (!modalBackdrop.classList.contains("hidden")) closeModal();
  else if (!cabinetPage.classList.contains("hidden") && activeTab && activeTab !== "map") activateTab("map");
  const stillOpen = !modalBackdrop.classList.contains("hidden")
    || (document.querySelector(".tab-btn.tab-active")?.dataset.tab ?? "map") !== "map";
  if (stillOpen && !cabinetPage.classList.contains("hidden")) guardBackButton();
});

// 2GIS route to a stop by car. 2GIS expects LONGITUDE first: /to/<lon>,<lat>.
function dgisRouteUrl(lat, lon) {
  const coordinate = v => (typeof v === "number" || (typeof v === "string" && v.trim() !== "") ? Number(v) : NaN);
  lat = coordinate(lat);
  lon = coordinate(lon);
  if (!Number.isFinite(lat) || !Number.isFinite(lon) || Math.abs(lat) > 90 || Math.abs(lon) > 180) return null;
  return `https://2gis.kz/routeSearch/rsType/car/to/${lon},${lat}`;
}

function dgisLink(stop) {
  const url = dgisRouteUrl(stop.lat, stop.lon);
  if (!url) return "";
  const label = t("route.open2gis");
  return `<a class="route-2gis" href="${esc(url)}" target="_blank" rel="noopener noreferrer" aria-label="${esc(`${label} — ${t("route.stop")} ${stop.order}`)}">${esc(label)}<span aria-hidden="true">↗</span></a>`;
}

function pickupDetails(item) {
  const slot = item.pickup_from && item.pickup_to ? `<br><span class="meta">${esc(t("cab.pickupWindow"))}: ${esc(item.pickup_from)}–${esc(item.pickup_to)}</span>` : "";
  return `${item.address ? `<br><span class="pickup-address">${esc(item.address)}</span>` : ""}${slot}${item.pickup_note ? `<br><span class="meta pickup-note">${esc(item.pickup_note)}</span>` : ""}`;
}

function setMapSheet(expanded) {
  document.getElementById("pane-map").classList.toggle("sheet-collapsed", !expanded);
  const toggle = document.getElementById("mapSheetToggle");
  toggle.setAttribute("aria-expanded", String(expanded));
  toggle.textContent = t(expanded ? "map.hidePanel" : "map.showPanel");
}
document.getElementById("mapSheetToggle").addEventListener("click", () => {
  setMapSheet(document.getElementById("pane-map").classList.contains("sheet-collapsed"));
});
