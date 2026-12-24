/* The search for leads that runs by itself */

function huntView(hunt) {
  const where = hunt.countries.length === 0 ? "the whole world" : hunt.countries.length > 4 ? `${hunt.countries.length} countries` : hunt.countries.map((c) => hunt.all_countries[c]).join(", ");
  const last = hunt.steps.map((s) => h("li", {}, h("b", {}, `${s.city}, ${s.country}`), ` ${s.kind}, ${s.added === 0 ? "nothing new" : `${s.added} new`}`));
  return h("section", { className: "hunt" },
    h("div", { className: "row spread" }, h("h2", {}, "Automatic search"), h("button", { className: hunt.active ? "" : "main", onclick: () => huntDialog(hunt) }, hunt.active ? "Change" : "Set it up")),
    hunt.active
      ? h("p", {}, `Searching ${where}. ${hunt.today} of ${hunt.per_day} leads found in the last 24 hours. `, hunt.next && !hunt.note && h("span", { className: "hint" }, `Next: ${hunt.next}.`))
      : h("p", {}, "Let it look for businesses without a website, city after city, in any country. It runs day and night as long as the app runs, and needs no AI service."),
    hunt.active && hunt.note && h("p", { className: "note" }, hunt.note),
    hunt.active && last.length > 0 && h("details", {}, h("summary", {}, `Last places (${hunt.searches} searched so far)`), h("ul", {}, last)));
}

function huntDialog(hunt) {
  const chosen = new Set(hunt.countries);
  const picked = h("div", { className: "chips" });
  const names = Object.entries(hunt.all_countries);
  const options = h("datalist", { id: "countries" }, names.map(([, name]) => h("option", { value: name })));
  const box = h("input", { id: "country", placeholder: "Type a country", autocomplete: "off" });
  box.setAttribute("list", "countries");
  const draw = () => picked.replaceChildren(...[...chosen].map((c) => h("button", {
    type: "button", "aria-label": `Remove ${hunt.all_countries[c]}`, onclick: () => { chosen.delete(c); draw(); },
  }, `${hunt.all_countries[c]} ×`)));
  const add = () => {
    const found = names.find(([, name]) => name.toLowerCase() === box.value.trim().toLowerCase());
    if (!found) return false;
    chosen.add(found[0]);
    box.value = "";
    draw();
    return true;
  };
  box.addEventListener("input", add);
  draw();
  const some = h("div", { className: "field" }, h("label", { htmlFor: "country" }, "Countries"), box, options, picked);
  const place = (value, label) => h("label", { className: "choice" }, h("input", { type: "radio", name: "where", value, checked: (value === "all") === (chosen.size === 0), onchange: () => { some.hidden = value === "all"; } }), label);
  some.hidden = chosen.size === 0;
  const kinds = h("div", { className: "ticks" }, hunt.all_kinds.map((k) => h("label", { className: "choice" }, h("input", { type: "checkbox", name: "kind", value: k, checked: hunt.kinds.includes(k) }), k)));
  const perDay = h("select", { id: "per_day" }, [10, 20, 50, 100].map((n) => h("option", { value: n }, `${n} new leads a day`)));
  perDay.value = [10, 20, 50, 100].includes(hunt.per_day) ? hunt.per_day : 20;
  const active = h("input", { type: "checkbox", id: "hunting", checked: hunt.active || hunt.searches === 0 });

  openDialog("Automatic search", true, h("div", { className: "scroll padded" }, h("form", {
    onsubmit: (e) => {
      e.preventDefault();
      const f = new FormData(e.target);
      const all = f.get("where") === "all";
      if (!all && box.value && !add()) return toast("Pick the country from the list.");
      if (!all && !chosen.size) return toast("Choose at least one country, or the whole world.");
      if (!f.getAll("kind").length) return toast("Choose at least one kind of business.");
      act(e.submitter, async () => {
        await api("PUT", "/hunt", { active: active.checked, countries: all ? [] : [...chosen], kinds: f.getAll("kind"), per_day: Number(perDay.value) });
        closeDialog();
        await showLeads();
      });
    },
  },
  h("div", { className: "field switch" }, active, h("label", { htmlFor: "hunting" }, "Search by itself")),
  h("fieldset", {}, h("legend", {}, "Where"), place("all", "The whole world, country by country"), place("some", "Only some countries")), some,
  h("fieldset", {}, h("legend", {}, "Kinds of business"), kinds),
  h("div", { className: "field" }, h("label", { htmlFor: "per_day" }, "How many"), perDay, h("p", { className: "hint" }, "They wait here until you accept them. Nobody writes to them before that.")),
  h("p", { className: "hint lift" }, "Many countries have strict rules for writing to a business that does not know you. In some you need permission first. Check the rules of a country before you accept its leads."),
  h("button", { className: "main" }, "Save")),
  h("details", {}, h("summary", {}, "Use your own map server"), serverForm(hunt))));
}

function serverForm(hunt) {
  return h("div", {},
    h("p", { className: "hint" }, "The free public servers are often busy, and then the search waits and tries again. A service with your own key is steadier. Some have a free plan, for example overpass.ch and NextGIS. Paste the full address with your key in it."),
    hunt.own_server
      ? h("div", { className: "row" }, h("p", { className: "state approved" }, "Your own server is used first"), h("button", { type: "button", className: "plain danger", onclick: (e) => act(e.target, async () => { await api("DELETE", "/map-server"); closeDialog(); await showLeads(); }) }, "Remove"))
      : h("form", {
        onsubmit: (e) => {
          e.preventDefault();
          const url = new FormData(e.target).get("server");
          act(e.submitter, async () => { await api("PUT", "/map-server", { url }); closeDialog(); await showLeads(); toast("Saved"); });
        },
      }, input("server", "Address", { type: "password", required: true, autocomplete: "off", placeholder: "https://.../interpreter" }), h("button", {}, "Save server")));
}

function foundView(found, countryNames) {
  const ids = (list) => list.map((l) => l.id);
  const decide = (accept, list) => async () => {
    await api("POST", "/leads/found", { ids: ids(list), accept });
    await showLeads();
  };
  const good = found.filter((l) => l.score >= 60);
  const shown = found.slice(0, state.foundShown || 12);
  return h("section", { className: "block" }, h("h2", {}, `Found, waiting for you (${found.length})`),
    h("p", { className: "intro" }, "Nobody writes to these until you accept them."),
    h("div", { className: "row lift" },
      good.length > 0 && good.length < found.length && h("button", { onclick: (e) => act(e.target, decide(true, good)) }, `Accept the ${good.length} good ones`),
      found.length > 1 && h("button", { onclick: (e) => act(e.target, decide(true, found)) }, "Accept all"),
      found.length > 1 && h("button", { className: "danger", onclick: (e) => sure(e.target, decide(false, found)) }, "Delete all")),
    h("div", { className: "leads" }, shown.map((l) => leadCard(l, countryNames))),
    shown.length < found.length && h("button", { className: "more", onclick: () => { state.foundShown = (state.foundShown || 12) + 24; showLeads().catch((e) => toast(e.message)); } }, `Show more (${found.length - shown.length})`));
}
