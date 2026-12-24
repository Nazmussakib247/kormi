const ROLES = { both: "Works and reviews", worker: "Only works", reviewer: "Only reviews" };

async function servicesView() {
  const ai = await api("GET", "/ai");
  const reload = () => showCompany();
  return h("section", {},
    h("div", { className: "row spread" }, h("h2", {}, "AI services"), h("button", { className: "main", onclick: () => serviceDialog(ai) }, "Add AI service")),
    h("p", { className: "intro" }, "The models your agents think with. Add two or more, and one checks the work of the other. If one fails or runs out, the next takes over."),
    ai.providers.length + ai.from_env.length === 0 && h("p", { className: "empty" }, "None yet, so the agents only give demo answers."),
    h("div", { className: "lines" },
      ai.providers.map((p, i) => {
        const result = h("span", { className: "hint", role: "status" }, p.key_works ? `${p.model}. ${ROLES[p.role]}.${p.active ? "" : " Switched off."}` : "The saved key can no longer be read. Paste it again.");
        return h("div", { className: "line still" }, h("strong", {}, p.name), h("span", { className: "side row" },
          h("button", {
            className: "plain",
            onclick: (e) => act(e.target, async () => {
              result.textContent = "Asking it a question";
              const answer = await api("POST", `/ai/${p.id}/test`);
              result.textContent = answer.message;
              result.className = answer.ok ? "hint plus" : "hint minus";
            }),
          }, "Test"),
          i > 0 && h("button", { className: "plain", onclick: (e) => act(e.target, async () => { await api("POST", `/ai/${p.id}/first`); await reload(); }) }, "Use first"),
          h("button", { className: "plain", onclick: () => serviceDialog(ai, p) }, "Change")), result);
      }),
      ai.from_env.map((p) => h("div", { className: "line still" }, h("strong", {}, p.name), h("span", { className: "side" }, "From .env"), h("span", { className: "hint" }, p.model)))));
}

function serviceDialog(ai, saved) {
  const preset = h("select", { id: "preset" }, ai.presets.map((p) => h("option", { value: p.id }, p.name)));
  const start = saved ? ai.presets.find((p) => p.url === saved.url) || ai.presets.find((p) => p.id === "other") : ai.presets[0];
  preset.value = start.id;
  const kind = () => (saved && preset.value === start.id ? saved.kind : ai.presets.find((p) => p.id === preset.value).kind);
  const url = h("input", { id: "url", type: "url", required: true, value: saved?.url || start.url, placeholder: "https://api.example.com/v1" });
  const name = h("input", { id: "service", required: true, maxLength: 60, value: saved?.name || start.name });
  const key = h("input", { id: "key", type: "password", autocomplete: "off", placeholder: saved?.has_key ? "Saved. Leave empty to keep it" : "" });
  const names = h("datalist", { id: "models" });
  const model = h("input", { id: "model", required: true, value: saved?.model || "", autocomplete: "off" });
  model.setAttribute("list", "models");
  const found = h("p", { className: "hint", role: "status" }, "Paste the key, then load the list and pick one.");
  const role = h("select", { id: "role" }, Object.entries(ROLES).map(([k, v]) => h("option", { value: k }, v)));
  role.value = saved?.role || "both";
  const price = (id, value) => h("input", { id, type: "number", min: 0, step: "any", value: value || "", placeholder: "0" });
  const priceIn = price("price_in", saved?.price_in);
  const priceOut = price("price_out", saved?.price_out);
  const active = h("input", { type: "checkbox", id: "active", checked: saved ? saved.active : true });
  preset.addEventListener("change", () => {
    const p = ai.presets.find((x) => x.id === preset.value);
    url.value = p.url;
    name.value = p.id === "other" ? "" : p.name;
    model.value = "";
    names.replaceChildren();
  });

  openDialog(saved ? "Change AI service" : "Add AI service", true, h("form", {
    className: "scroll padded",
    onsubmit: (e) => {
      e.preventDefault();
      const data = { name: name.value, kind: kind(), url: url.value, key: key.value.trim(), model: model.value.trim(), role: role.value, active: active.checked, price_in: Number(priceIn.value) || 0, price_out: Number(priceOut.value) || 0 };
      act(e.submitter, async () => {
        await api(saved ? "PUT" : "POST", saved ? `/ai/${saved.id}` : "/ai", data);
        closeDialog();
        await loadOverview();
        await showCompany();
        toast("Saved. Press Test to try it.");
      });
    },
  },
  h("div", { className: "field" }, h("label", { htmlFor: "preset" }, "Service"), preset),
  h("div", { className: "field" }, h("label", { htmlFor: "service" }, "Name"), name),
  h("div", { className: "field" }, h("label", { htmlFor: "url" }, "Address"), url),
  h("div", { className: "field" }, h("label", { htmlFor: "key" }, "API key"), key, h("p", { className: "hint" }, "Kept encrypted and never shown again. Ollama on your own computer needs none.")),
  h("div", { className: "field" }, h("label", { htmlFor: "model" }, "Model"), model, names,
    h("button", {
      type: "button", className: "plain",
      onclick: (e) => act(e.target, async () => {
        found.textContent = "Loading";
        try {
          const { models } = await api("POST", "/ai/models", { kind: kind(), url: url.value, key: key.value.trim(), provider_id: saved?.id });
          names.replaceChildren(...models.map((m) => h("option", { value: m })));
          found.textContent = models.length ? `${models.length} models. Click the box and type to search, for example ${models.slice(0, 3).join(", ")}.` : "The list is empty. Type the model name.";
        } catch (error) {
          found.textContent = `${error.message} You can also type the model name yourself.`;
        }
      }),
    }, "Load the list of models"), found),
  h("div", { className: "field" }, h("label", { htmlFor: "role" }, "What it does"), role),
  h("div", { className: "two" },
    h("div", { className: "field" }, h("label", { htmlFor: "price_in" }, "Dollars for a million tokens read"), priceIn),
    h("div", { className: "field" }, h("label", { htmlFor: "price_out" }, "Dollars for a million tokens written"), priceOut)),
  h("p", { className: "hint lift" }, "Only used to show what your agents cost. Leave empty for a free service."),
  h("div", { className: "field switch" }, active, h("label", { htmlFor: "active" }, "Switched on")),
  h("div", { className: "row" }, h("button", { className: "main" }, "Save"),
    saved && h("button", { type: "button", className: "danger", onclick: (e) => sure(e.target, async () => { await api("DELETE", `/ai/${saved.id}`); closeDialog(); await loadOverview(); await showCompany(); }) }, "Delete"))));
}
