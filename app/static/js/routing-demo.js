/* Public demo of routing model P: fixed fictional Atyrau scenarios, P vs B1 and B0.
   Uses loadLeaflet(), api(), t(), esc() from app.js and i18n.js. No login needed. */
(() => {
  const section = document.getElementById("model");
  if (!section) return;
  const COLORS = ["#990011", "#1f6f8b", "#2e7d32", "#b26a00", "#6a3d9a", "#00838f", "#5d4037"];
  const B0_COLOR = "#7d8490";
  const demo = { scenario: "atyrau-12", method: "P", data: {}, map: null, layer: null, fitted: null, request: 0 };
  const body = document.getElementById("modelDemoBody");
  const openButton = document.getElementById("modelDemoBtn");
  const status = document.getElementById("modelDemoStatus");

  const locale = () => (getLang() === "en" ? "en-US" : "ru-RU");
  const number = (value, digits = 1) =>
    new Intl.NumberFormat(locale(), { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value);
  const km = meters => `${number(meters / 1000)} ${t("common.km")}`;
  function duration(seconds) {
    const minutes = Math.round(Math.abs(seconds) / 60);
    const hours = Math.floor(minutes / 60);
    return hours ? `${hours} ${t("modelDemo.hours")} ${minutes % 60} ${t("common.min")}` : `${minutes} ${t("common.min")}`;
  }
  // Positive saving is shown as a reduction; a negative one honestly as an increase.
  const signed = (saved, text) => `${saved > 0 ? "−" : saved < 0 ? "+" : ""}${text}`;
  const plural = count => new Intl.PluralRules(locale()).select(count);
  const requestsWord = count => t(`modelDemo.requests.${plural(count) === "one" ? "one" : plural(count) === "few" ? "few" : "many"}`);
  const fill = (template, values) => template.replace(/\{(\w+)\}/g, (_, key) => values[key] ?? "");

  function setPressed(group, attribute, value) {
    group.querySelectorAll("button").forEach(button =>
      button.setAttribute("aria-pressed", String(button.dataset[attribute] === value)));
  }

  async function ensureMap() {
    await loadLeaflet();
    if (demo.map) return;
    demo.map = L.map("modelDemoMap", { scrollWheelZoom: false, dragging: !L.Browser.mobile, tap: false, zoomSnap: 0.25 })
      .setView([47.1167, 51.8833], 12);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors', maxZoom: 18,
    }).addTo(demo.map);
    demo.layer = L.layerGroup().addTo(demo.map);
  }

  async function load() {
    const scenario = demo.scenario;
    const ticket = ++demo.request;
    if (!demo.data[scenario]) {
      status.textContent = t("modelDemo.loading");
      status.classList.remove("hidden");
      try {
        demo.data[scenario] = await api("/public/routing-demo", "POST", { scenario });
      } catch (err) {
        if (ticket === demo.request) status.textContent = err.status === 429 || err.status === 503 ? err.message : t("modelDemo.error");
        return;
      }
    }
    if (ticket !== demo.request) return;
    status.classList.add("hidden");
    render();
  }

  function windowText(request) {
    return request.pickup_from ? `${t("cab.pickupWindow")}: ${request.pickup_from}–${request.pickup_to}` : t("modelDemo.defaultWindow");
  }

  // Precomputed street geometry (drawing only); otherwise schematic straight segments.
  const roads = data => data.methodology?.geometry === "PRECOMPUTED_ROAD_GEOMETRY";

  function drawMap(data) {
    const method = data.methods[demo.method];
    const alongRoads = roads(data);
    const depot = [data.scenario.depot.lat, data.scenario.depot.lon];
    const byId = Object.fromEntries(data.requests.map(r => [r.id, r]));
    demo.layer.clearLayers();
    const colorOf = {};
    (method?.trips || []).forEach((trip, index) => {
      const color = demo.method === "B0" ? B0_COLOR : COLORS[index % COLORS.length];
      trip.stops.forEach(id => { colorOf[id] = color; });
      const line = alongRoads && trip.path?.length > 1
        ? trip.path : [depot, ...trip.stops.map(id => [byId[id].lat, byId[id].lon]), depot];
      L.polyline(line, {
        color, weight: demo.method === "B0" ? 2 : 4, opacity: demo.method === "B0" ? 0.55 : 0.9,
        dashArray: alongRoads ? null : "8 6", interactive: false,
      }).addTo(demo.layer);
    });
    for (const request of data.requests) {
      L.circleMarker([request.lat, request.lon], {
        radius: 5 + Math.sqrt(request.weight_kg) / 2, color: "#fff", weight: 2,
        fillColor: colorOf[request.id] || B0_COLOR, fillOpacity: 1,
      }).bindPopup(`${esc(t("modelDemo.request"))} #${request.id} · ${esc(number(request.weight_kg, 0))} ${esc(t("common.kg"))}<br>${esc(windowText(request))}`)
        .addTo(demo.layer);
    }
    L.circleMarker(depot, { radius: 9, color: "#fff", weight: 3, fillColor: "#282b34", fillOpacity: 1 })
      .bindPopup(esc(t("modelDemo.depot"))).addTo(demo.layer);
    if (demo.fitted !== demo.scenario) {
      demo.map.invalidateSize();
      demo.map.fitBounds(L.latLngBounds([depot, ...data.requests.map(r => [r.lat, r.lon])]), { padding: [24, 24] });
      demo.fitted = demo.scenario;
    }
  }

  function legend(data) {
    const method = data.methods[demo.method];
    if (!method) return `<p class="meta">${esc(t("modelDemo.unavailable"))}</p>`;
    if (demo.method === "B0") {
      return `<span><i class="legend-swatch" style="background:${B0_COLOR}"></i>${esc(t("modelDemo.b0Legend"))} · ${method.trips.length} · ${esc(km(method.distance_m))}</span>`;
    }
    return method.trips.map((trip, index) => `<span><i class="legend-swatch" style="background:${COLORS[index % COLORS.length]}"></i>${esc(t("modelDemo.vehicle"))} ${trip.vehicle} · ${trip.stops.length} ${esc(requestsWord(trip.stops.length))} · ${esc(number(trip.load_kg, 0))} ${esc(t("common.kg"))} · ${esc(km(trip.distance_m))}</span>`).join("");
  }

  function savingCard(title, comparison, method) {
    if (!comparison) return `<article class="saving-card"><h3>${esc(title)}</h3><p>${esc(t("modelDemo.unavailable"))}</p></article>`;
    const distance = comparison.distance_m;
    const time = comparison.duration_s;
    return `<article class="saving-card${demo.method === method ? " is-shown" : ""}">
      <h3>${esc(title)}</h3>
      <p class="saving-main${distance.saved < 0 ? " worse" : ""}">${esc(signed(distance.saved, km(Math.abs(distance.saved))))}</p>
      <p>${esc(signed(distance.saved, `${number(Math.abs(distance.saved_pct))} %`))} ${esc(t("modelDemo.distanceShort"))}: ${esc(km(distance.baseline))} → ${esc(km(distance.model))}</p>
      <p>${esc(t("modelDemo.timeShort"))}: ${esc(signed(time.saved, duration(time.saved)))} (${esc(signed(time.saved, `${number(Math.abs(time.saved_pct))} %`))})</p>
      <p>${esc(t("modelDemo.trips"))}: ${comparison.trips.baseline} → ${comparison.trips.model}</p>
    </article>`;
  }

  function cards(data) {
    const p = data.methods.P;
    return `<article class="saving-card saving-model${demo.method === "P" ? " is-shown" : ""}">
        <h3>${esc(t("modelDemo.modelCard"))}</h3>
        <p class="saving-main">${esc(km(p.distance_m))}</p>
        <p>${esc(t("modelDemo.timeShort"))}: ${esc(duration(p.duration_s))}</p>
        <p>${esc(t("modelDemo.trips"))}: ${p.trips.length} · ${esc(number(data.scenario.total_weight_kg, 0))} ${esc(t("common.kg"))}</p>
        ${p.algorithm ? `<p class="meta">${esc(t("modelDemo.mode"))}: ${esc(p.algorithm)}</p>` : ""}
      </article>
      ${savingCard(t("modelDemo.vsB1"), data.comparison.vs_B1, "B1")}
      ${savingCard(t("modelDemo.vsB0"), data.comparison.vs_B0, "B0")}`;
  }

  function methodology(data) {
    const m = data.methodology;
    const control = m.control
      ? `<p>${esc(fill(t("modelDemo.controlResult"), { km: number(m.control.distance_m / 1000), pct: `${m.control.p_minus_c_distance_pct > 0 ? "+" : ""}${number(m.control.p_minus_c_distance_pct)}` }))}</p>`
      : "";
    const p = data.methods.P;
    const mode = m.algorithm
      ? `<p>${esc(t("modelDemo.noteMode"))}</p><p class="meta">${esc(fill(t("modelDemo.modeResult"), { ms: p.runtime_ms, moves: m.algorithm.local_search_moves, rr: m.algorithm.rr_events }))}</p>`
      : "";
    return `${mode}<p>${esc(t("modelDemo.noteControl"))}</p>${control}
      <p>${esc(t("modelDemo.noteB1"))}</p>
      <p>${esc(t("modelDemo.noteB0"))}</p>
      <p>${esc(t(roads(data) ? "modelDemo.noteDistancesRoads" : "modelDemo.noteDistances"))}</p>
      <p class="meta">${esc(fill(t("modelDemo.noteVersion"), { version: m.methodology_version, eps: m.epsilon, budget: number(m.budget_s.P, 0), hash: String(m.config_hash).slice(0, 12) }))}</p>`;
  }

  function render() {
    const data = demo.data[demo.scenario];
    if (!data || !demo.map) return;
    drawMap(data);
    document.getElementById("modelDemoLegend").innerHTML = legend(data);
    document.getElementById("modelDemoCards").innerHTML = cards(data);
    document.getElementById("modelDemoMethod").innerHTML = methodology(data);
    const caption = document.getElementById("modelDemoCaption");
    caption.dataset.i18n = roads(data) ? "modelDemo.roads" : "modelDemo.schematic";
    caption.textContent = t(caption.dataset.i18n);
  }

  async function open(scroll) {
    if (body.classList.contains("hidden")) {
      body.classList.remove("hidden");
      openButton.setAttribute("aria-expanded", "true");
      openButton.textContent = t("modelDemo.hide");
      openButton.dataset.i18n = "modelDemo.hide";
    }
    if (scroll) section.scrollIntoView({ behavior: "smooth", block: "start" });
    try {
      await ensureMap();
    } catch (err) {
      status.textContent = err.message;
      return;
    }
    await load();
  }

  function close() {
    body.classList.add("hidden");
    openButton.setAttribute("aria-expanded", "false");
    openButton.textContent = t("modelDemo.cta");
    openButton.dataset.i18n = "modelDemo.cta";
  }

  openButton.addEventListener("click", () => (body.classList.contains("hidden") ? open(false) : close()));
  document.querySelectorAll('[data-action="model-demo"]').forEach(button =>
    button.addEventListener("click", () => open(true)));
  document.getElementById("modelDemoScenarios").addEventListener("click", event => {
    const button = event.target.closest("[data-scenario]");
    if (!button || button.dataset.scenario === demo.scenario) return;
    demo.scenario = button.dataset.scenario;
    setPressed(event.currentTarget, "scenario", demo.scenario);
    load();
  });
  document.getElementById("modelDemoMethods").addEventListener("click", event => {
    const button = event.target.closest("[data-method]");
    if (!button) return;
    demo.method = button.dataset.method;
    setPressed(event.currentTarget, "method", demo.method);
    render();
  });
  document.addEventListener("langchange", render);
})();
