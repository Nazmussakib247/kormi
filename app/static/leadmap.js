/* The world at night. A country lights up when it has leads, and every lead is a lamp. */

const STREETS = 7;
const SEARCH_ZOOM = 11;
const LAND = "#274c6e";
const LIGHTS = ["#a3864a", "#c79f4e", "#ecc266"];

const leadMap = {
  box: null, map: null, data: null, hunt: null, chosen: null, shops: [], ticked: new Set(), kind: "",

  show(data, hunt) {
    this.data = data;
    this.hunt = hunt;
    if (!this.box) this.build();
    this.draw();
    // The page around the map is made again after every change. The map itself stays, with its place and zoom.
    requestAnimationFrame(() => this.map.invalidateSize());
    return this.box;
  },

  build() {
    this.screen = h("div", { className: "lead-map", role: "application", "aria-label": "Map of your leads" });
    this.bar = h("div", { className: "map-bar" });
    this.box = h("section", { className: "map-box dark" }, this.screen, this.bar);
    const map = L.map(this.screen, { center: [28, 15], zoom: innerWidth < 640 ? 1 : 2, minZoom: 1, maxZoom: 18, zoomSnap: 0.5, worldCopyJump: true, maxBounds: [[-75, -300], [85, 300]], zoomControl: false });
    this.map = map;
    map.attributionControl.setPrefix('<a href="https://leafletjs.com" target="_blank" rel="noopener">Leaflet</a>').addAttribution("Natural Earth");
    L.control.zoom({ position: "topright" }).addTo(map);
    this.addSizeButton();
    if (this.data.tiles) {
      L.tileLayer(this.data.tiles, {
        minZoom: STREETS, maxZoom: 19, className: "streets", attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap contributors</a>',
      }).addTo(map);
    }
    this.lights = L.layerGroup().addTo(map);
    this.pins = L.markerClusterGroup({
      showCoverageOnHover: false, maxClusterRadius: 44, spiderfyDistanceMultiplier: 1.5,
      iconCreateFunction: (c) => L.divIcon({ className: "pin-group", html: `<b>${c.getChildCount()}</b>`, iconSize: [44, 44] }),
    }).addTo(map);
    this.shopPins = L.layerGroup().addTo(map);
    map.on("zoomend", () => { this.paint(); if (!this.chosen && !this.shops.length) this.drawBar(); });
    fetch("/static/map/countries.json").then((r) => r.json()).then((shapes) => {
      this.countries = L.geoJSON(shapes, {
        style: (f) => this.style(f.properties.code),
        onEachFeature: (f, layer) => {
          // On a phone the bar below already says the name.
          if (!matchMedia("(hover: none)").matches) layer.bindTooltip(() => this.countryText(f.properties.code) || f.properties.name, { sticky: true, className: "map-tip" });
          layer.on({
            click: () => this.choose({ country: f.properties.code, layer }),
            mouseover: () => layer.setStyle({ fillColor: "#3f7099" }),
            mouseout: () => layer.setStyle(this.style(f.properties.code)),
          });
        },
      }).addTo(map);
      this.countries.bringToBack();
      this.paint();
    }).catch(() => toast("The map could not be loaded. Open the page again."));
  },

  addSizeButton() {
    const control = L.control({ position: "topright" });
    control.onAdd = () => {
      const button = h("button", { className: "map-size", type: "button", "aria-pressed": "false" }, "Bigger");
      L.DomEvent.disableClickPropagation(button);
      button.addEventListener("click", () => {
        const big = this.box.classList.toggle("big");
        document.body.classList.toggle("map-open", big);
        button.textContent = big ? "Smaller" : "Bigger";
        button.setAttribute("aria-pressed", String(big));
        this.map.invalidateSize();
      });
      return button;
    };
    control.addTo(this.map);
  },

  count(code) {
    const mine = this.data.leads.filter((l) => l.country === code);
    return { all: mine.length, found: mine.filter((l) => l.status === "found").length, cities: this.data.searched.filter((s) => s.country === code).length };
  },

  countryText(code) {
    const name = this.data.countries[code];
    const n = code ? this.count(code).all : 0;
    return name && (n ? `${name}, ${n} ${n === 1 ? "lead" : "leads"}` : name);
  },

  wanted(code) {
    return Boolean(this.hunt?.active && this.hunt.countries.includes(code));
  },

  style(code) {
    const n = code ? this.count(code).all : 0;
    const streets = this.map.getZoom() >= STREETS && this.data.tiles;
    const picked = this.chosen?.country === code && code;
    return {
      fillColor: n ? LIGHTS[n > 9 ? 2 : n > 2 ? 1 : 0] : LAND, fillOpacity: streets ? 0 : 1,
      color: picked ? "#ffffff" : this.wanted(code) ? "#ffc857" : "#12283f", weight: picked ? 2.5 : this.wanted(code) ? 2 : 0.7, opacity: streets ? 0.35 : 1, smoothFactor: 1.4,
    };
  },

  paint() {
    if (!this.countries) return;
    // Between the streets a country is no longer something to click.
    this.screen.classList.toggle("near", this.map.getZoom() >= STREETS);
    this.countries.eachLayer((layer) => {
      const code = layer.feature.properties.code;
      layer.setStyle(this.style(code));
      if (this.wanted(code) || this.chosen?.country === code) layer.bringToFront();
    });
  },

  pin(place, name, words) {
    return L.marker([place.lat, place.lon], { icon: L.divIcon({ className: `pin ${name}`, html: "<i></i>", iconSize: [34, 34] }), title: words, alt: words, riseOnHover: true });
  },

  draw() {
    // A lead that was just accepted or deleted may still be the chosen one.
    if (this.chosen?.lead) {
      const now = this.data.leads.find((l) => l.id === this.chosen.lead.id);
      this.chosen = now ? { lead: now } : null;
    }
    this.lights.clearLayers();
    for (const s of this.data.searched) {
      L.circleMarker([s.lat, s.lon], { radius: 2.5, stroke: false, fillColor: "#dfeaf3", fillOpacity: 0.75, interactive: false }).addTo(this.lights);
    }
    if (this.data.next) {
      L.marker([this.data.next.lat, this.data.next.lon], { interactive: false, keyboard: false, icon: L.divIcon({ className: "next-stop", html: "<i></i>", iconSize: [34, 34] }) }).addTo(this.lights);
    }
    this.pins.clearLayers();
    this.pins.addLayers(this.data.leads.map((lead) => {
      const look = lead.status === "found" ? "waiting" : lead.status === "contacted" || lead.blocked ? "cool" : "accepted";
      return this.pin(lead, look, lead.name).on("click", () => this.choose({ lead }));
    }));
    this.paint();
    this.drawBar();
  },

  choose(what) {
    this.chosen = what;
    this.paint();
    this.drawBar();
  },

  drawBar() {
    const c = this.chosen;
    const view = c?.lead ? this.leadBar(c.lead) : c?.country ? this.countryBar(c) : this.shops.length ? this.shopsBar() : this.startBar();
    this.bar.replaceChildren(...view.filter(Boolean));
  },

  closeButton() {
    return h("button", { className: "plain", onclick: () => this.choose(null) }, "Close");
  },

  startBar() {
    const near = this.map.getZoom() >= SEARCH_ZOOM;
    const city = h("input", { id: "city", required: true, minLength: 2, placeholder: "Go to a city, like Leeds", "aria-label": "Go to a city" });
    const jump = h("form", {
      className: "row stay",
      onsubmit: (e) => {
        e.preventDefault();
        act(e.submitter, async () => {
          const spot = await api("GET", `/map/city?name=${encodeURIComponent(city.value)}`);
          this.map.flyTo([spot.lat, spot.lon], 13, { duration: 1.6 });
        });
      },
    }, city, h("button", {}, "Go"));
    const guest = state.overview.guest;
    const kind = h("select", { id: "area-kind", "aria-label": "Kind of business", onchange: (e) => { this.kind = e.target.value; } }, this.data.kinds.map((k) => h("option", { value: k }, k)));
    kind.value = this.kind || this.data.kinds[0];
    this.kind = kind.value;
    const search = near && !guest && h("div", { className: "row stay" }, kind, h("button", { className: "main", onclick: (e) => act(e.target, () => this.searchArea()) }, "Search this area"));
    const legend = h("p", { className: "legend" }, h("span", { className: "key waiting" }, "Waits for you"), h("span", { className: "key accepted" }, "Accepted"), h("span", { className: "key cool" }, "Contacted"),
      this.data.searched.length > 0 && h("span", { className: "key seen" }, "City searched"), this.data.next && h("span", { className: "key soon" }, `Next: ${this.data.next.kind} in ${this.data.next.name}`));
    return [search || h("p", {}, guest ? "Click a country or a lamp." : "Click a country or a lamp. Go close to a city to search its streets."), jump, legend];
  },

  countryBar({ country, layer }) {
    const name = this.data.countries[country] || layer.feature.properties.name;
    const n = country ? this.count(country) : { all: 0, found: 0, cities: 0 };
    const facts = [n.all ? `${n.all} ${n.all === 1 ? "lead" : "leads"}${n.found ? `, ${n.found} waiting for you` : ""}` : "No leads yet", n.cities > 0 && `${n.cities} ${n.cities === 1 ? "city" : "cities"} searched`].filter(Boolean).join(". ");
    return [
      h("div", { className: "what" }, h("h3", {}, name), h("p", {}, facts)),
      h("div", { className: "row" }, country && this.hunt && this.data.countries[country] && this.huntButton(country), h("button", { onclick: () => this.zoomTo(layer) }, "Zoom in"), this.closeButton()),
    ];
  },

  huntButton(country) {
    const hunt = this.hunt;
    const save = (active, countries, words) => (e) => act(e.target, async () => {
      await api("PUT", "/hunt", { active, countries, kinds: hunt.kinds, per_day: hunt.per_day });
      await showLeads();
      toast(words);
    });
    const name = this.data.countries[country];
    if (!hunt.active) return h("button", { className: "main", onclick: save(true, [country], `Searching ${name} from now on`) }, "Search here by itself");
    if (!hunt.countries.length) return h("button", { className: "main", onclick: save(true, [country], `Searching only ${name} now`) }, "Search only here");
    if (!hunt.countries.includes(country)) return h("button", { className: "main", onclick: save(true, [...hunt.countries, country], `${name} is added to the search`) }, "Add to the search");
    const rest = hunt.countries.filter((c) => c !== country);
    // An empty list would mean the whole world, so taking out the last country stops the search.
    return h("button", { onclick: save(rest.length > 0, rest.length ? rest : hunt.countries, rest.length ? `${name} is taken out of the search` : "The automatic search is off") }, rest.length ? "Take out of the search" : "Stop the search");
  },

  zoomTo(layer) {
    // The biggest piece of land, so France does not include its islands on the other side of the world.
    const size = (part) => { const b = L.latLngBounds(part[0]); return (b.getNorth() - b.getSouth()) * (b.getEast() - b.getWest()); };
    const biggest = layer.getLatLngs().reduce((a, b) => (size(b) > size(a) ? b : a));
    this.map.flyToBounds(L.latLngBounds(biggest[0]), { maxZoom: STREETS + 1, duration: 1.2 });
  },

  leadBar(lead) {
    const change = (work) => (e) => act(e.target, async () => { await work(); await showLeads(); });
    return [
      h("div", { className: "what" }, h("h3", {}, lead.name, lead.score !== null && h("span", { className: "mark" }, ` ${lead.score}/100`)),
        h("p", {}, [lead.phone, lead.email, this.data.countries[lead.country]].filter(Boolean).join(", ")), h("p", {}, lead.notes.slice(0, 160))),
      h("div", { className: "row" },
        lead.status === "found" && h("button", { className: "main", onclick: change(() => api("POST", "/leads/found", { ids: [lead.id], accept: true })) }, "Accept"),
        this.map.getZoom() < 15 && this.data.tiles && h("button", { onclick: () => this.map.flyTo([lead.lat, lead.lon], 16, { duration: 1.6 }) }, "See the street"),
        /^(node|way|relation)\//.test(lead.place) && h("a", { className: "map-link", href: `https://www.openstreetmap.org/${lead.place}`, target: "_blank", rel: "noopener" }, "OpenStreetMap"),
        lead.status === "found" && h("button", { className: "danger", onclick: change(() => api("POST", "/leads/found", { ids: [lead.id], accept: false })) }, "Delete"),
        this.closeButton()),
    ];
  },

  focus(id) {
    const lead = this.data.leads.find((l) => l.id === id);
    if (!lead) return;
    this.box.scrollIntoView({ behavior: "smooth", block: "start" });
    this.map.flyTo([lead.lat, lead.lon], 12, { duration: 1.6 });
    this.choose({ lead });
  },

  async searchArea() {
    const centre = this.map.getCenter().wrap();
    const edge = this.map.getBounds();
    const across = Math.min(this.map.distance([centre.lat, edge.getWest()], [centre.lat, edge.getEast()]), this.map.distance([edge.getNorth(), centre.lng], [edge.getSouth(), centre.lng]));
    const radius = Math.round(Math.max(300, Math.min(8000, across / 2)));
    toast("Searching. A busy map server can take a minute.");
    const shops = await api("POST", "/map/around", { kind: this.kind, lat: centre.lat, lon: centre.lng, radius });
    if (!shops.length) return toast(`The map lists no ${this.kind} here. Try another kind or a wider view.`);
    toast(`${shops.length} found`);
    this.shops = shops;
    this.ticked = new Set();
    this.chosen = null;
    this.drawShops();
  },

  drawShops() {
    this.shopPins.clearLayers();
    for (const shop of this.shops) {
      if (shop.is_lead) continue;
      const on = this.ticked.has(shop.id);
      this.pin(shop, `shop${on ? " ticked" : ""}${shop.website ? " has-site" : ""}`, `${shop.name}${shop.website ? ", has a website" : ""}`)
        .bindTooltip(h("span", {}, h("b", {}, shop.name), h("br"), [shop.phone || shop.email || "No phone or email", shop.website ? "has a website" : "no website on the map"].join(", ")), { className: "map-tip", direction: "top", offset: [0, -12] })
        .on("click", () => { if (on) this.ticked.delete(shop.id); else this.ticked.add(shop.id); this.drawShops(); })
        .addTo(this.shopPins);
    }
    this.drawBar();
  },

  shopsBar() {
    const open = this.shops.filter((s) => !s.is_lead);
    const best = open.filter((s) => !s.website && (s.phone || s.email));
    const n = this.ticked.size;
    const done = () => { this.shops = []; this.ticked = new Set(); this.shopPins.clearLayers(); this.drawBar(); };
    return [
      h("div", { className: "what" }, h("h3", {}, `${this.shops.length} found${n ? `, ${n} chosen` : ""}`),
        h("p", {}, `${best.length} can be reached and show no website. Click the rings you want.${open.length < this.shops.length ? ` ${this.shops.length - open.length} are leads already.` : ""}`)),
      h("div", { className: "row" },
        n > 0 && h("button", {
          className: "main",
          onclick: (e) => act(e.target, async () => {
            const { added } = await api("POST", "/map/add", { place_ids: [...this.ticked] });
            done();
            await showLeads();
            toast(added === 1 ? "1 lead added" : `${added} leads added`);
          }),
        }, n === 1 ? "Add 1 lead" : `Add ${n} leads`),
        best.length > 0 && n < best.length && h("button", { onclick: () => { this.ticked = new Set(best.map((s) => s.id)); this.drawShops(); } }, `Choose these ${best.length}`),
        h("button", { className: "plain", onclick: done }, "Close")),
    ];
  },
};
