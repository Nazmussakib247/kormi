const taka = (value) => `${Number(value).toLocaleString("en-IN", { minimumFractionDigits: Number.isInteger(Number(value)) ? 0 : 2, maximumFractionDigits: 2 })} taka`;
const day = (value) => (value ? new Date(`${value}T00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }) : "");
const localDay = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

const FORMS = {
  money: {
    title: "Money", one: "money entry",
    fields: [
      ["day", "Day", "date", { required: true }], ["direction", "Direction", { out: "Money went out", in: "Money came in" }],
      ["category", "Category", "text", { required: true, placeholder: "Hosting, salary, tea" }], ["amount", "Amount in taka", "number", { required: true, min: 0.01, step: 0.01 }],
      ["receipt", "I have the receipt", "checkbox"], ["note", "Note", "text"],
    ],
    show: (r) => [r.category, `${r.direction === "in" ? "+" : "-"}${taka(r.amount)}`, `${day(r.day)}${r.note ? `. ${r.note}` : ""}${r.direction === "out" && !r.receipt ? ". No receipt" : ""}`],
  },
  projects: {
    title: "Projects", one: "project",
    fields: [
      ["name", "Name", "text", { required: true }], ["customer", "Customer", "text"],
      ["status", "Status", { planned: "Planned", running: "Running", waiting: "Waiting for the customer", done: "Done" }], ["due", "Due", "date"], ["note", "Scope and notes", "textarea"],
    ],
    show: (r) => [r.name, { planned: "Planned", running: "Running", waiting: "Waiting", done: "Done" }[r.status], [r.customer, r.due && `Due ${day(r.due)}`, r.note].filter(Boolean).join(". ")],
  },
  staff: {
    title: "Staff", one: "person",
    fields: [
      ["name", "Name", "text", { required: true }], ["job", "Job", "text", { required: true }], ["pay", "Pay per month in taka", "number", { min: 0, step: 0.01, required: true }],
      ["joined", "Joined", "date"], ["leave_left", "Leave days left", "number", { min: 0, step: 1 }], ["active", "Works here now", "checkbox"], ["note", "Note", "text"],
    ],
    show: (r) => [r.name, taka(r.pay), [r.job, r.active ? `${r.leave_left} leave days left` : "Has left", r.note].filter(Boolean).join(". ")],
  },
  things: {
    title: "Things", one: "thing",
    fields: [
      ["name", "Name", "text", { required: true }], ["kind", "Kind", { device: "Device", licence: "Licence", hosting: "Hosting or domain", supply: "Supply", other: "Other" }],
      ["quantity", "Quantity", "number", { min: 0, step: 1, required: true }], ["reorder_at", "Buy again when this many are left", "number", { min: 0, step: 1 }],
      ["renews_on", "Renews on", "date"], ["cost", "Cost in taka", "number", { min: 0, step: 0.01 }], ["supplier", "Supplier", "text"], ["note", "Note", "text"],
    ],
    show: (r) => [r.name, `${r.quantity}`, [r.supplier, r.renews_on && `Renews ${day(r.renews_on)}`, r.cost !== null && taka(r.cost), r.reorder_at !== null && r.quantity <= r.reorder_at && "Buy again now", r.note].filter(Boolean).join(". ")],
  },
};
const OTHER_TABS = {
  invoices: ["Invoices", () => invoicesView()], posts: ["Posts", () => postsView()], documents: ["Documents", () => documentsView()], hiring: ["Hiring", () => hiringView()],
};
const TABS = ["money", "invoices", "projects", "staff", "things", "documents", "hiring", "posts"];

async function showRecords(tab = state.tab || "money") {
  state.tab = tab;
  const body = await (OTHER_TABS[tab] ? OTHER_TABS[tab][1]() : tableView(tab));
  if (state.page !== "records" || state.tab !== tab) return;
  page.replaceChildren(h("div", { className: "content" },
    h("h1", {}, "Records"),
    h("p", { className: "intro" }, "Your agents read these to do their work. They can add invoice drafts and posts, but they never change what you wrote."),
    tabRow(TABS.map((t) => [t, FORMS[t]?.title || OTHER_TABS[t][0]]), tab, showRecords),
    body));
  showTab();
}

async function tableView(name) {
  const form = FORMS[name];
  const [rows, sums] = await Promise.all([api("GET", `/records/${name}`), name === "money" ? api("GET", "/books/summary") : null]);
  return h("section", {},
    sums && moneyView(sums),
    h("div", { className: "row spread" }, h("h2", {}, sums ? "Entries" : form.title), h("button", { className: "main", onclick: () => recordDialog(name) }, `Add ${form.one}`)),
    rows.length === 0 ? h("p", { className: "intro empty" }, "Nothing here yet.") : h("div", { className: "lines" }, rows.map((r) => {
      const [title, side, more] = form.show(r);
      return h("button", { className: "line", onclick: () => (r.invoice_id ? toast("This entry belongs to an invoice.") : recordDialog(name, r)) },
        h("strong", {}, title), h("span", { className: r.direction === "in" ? "side plus" : "side" }, side), h("span", { className: "hint" }, more));
    })));
}

function moneyView(s) {
  const facts = [
    s.unpaid_invoices.length && `${s.unpaid_invoices.length} unpaid ${s.unpaid_invoices.length === 1 ? "invoice" : "invoices"}, ${taka(s.still_to_receive)} still to come.`,
    s.spent_without_receipt > 0 && `${taka(s.spent_without_receipt)} was spent without a receipt.`,
    ...s.renewals_in_45_days.map((r) => `${r.name} renews on ${day(r.renews_on)}${r.cost === null ? "" : ` for ${taka(r.cost)}`}.`),
    ...s.low_stock.map((t) => `Only ${t.quantity} left of ${t.name}.`),
  ].filter(Boolean);
  return h("div", { className: "month" },
    h("p", {}, `This month ${taka(s.came_in)} came in and ${taka(s.went_out)} went out. `, h("b", { className: s.result < 0 ? "minus" : "plus" }, s.result < 0 ? `That is ${taka(-s.result)} less.` : `That leaves ${taka(s.result)}.`)),
    h("p", {}, `Balance of all entries: ${taka(s.balance_at_end_of_month)}`),
    facts.length > 0 && h("ul", {}, facts.map((f) => h("li", {}, f))));
}

function fieldView([name, label, type, props = {}], value) {
  const id = `f_${name}`;
  if (type === "checkbox") {
    return h("div", { className: "field switch" }, h("input", { type, id, name, checked: value ?? name === "active" }), h("label", { htmlFor: id }, label));
  }
  let control;
  if (type === "textarea") control = h("textarea", { id, name, value: value ?? "" });
  else if (typeof type === "object") {
    control = h("select", { id, name }, Object.entries(type).map(([k, v]) => h("option", { value: k }, v)));
    if (value) control.value = value;
  } else control = h("input", { id, name, type, value: value ?? (name === "day" ? localDay() : name === "quantity" ? 1 : ""), ...props });
  return h("div", { className: "field" }, h("label", { htmlFor: id }, label), control);
}

function readForm(form, fields) {
  const data = {};
  for (const [name, , type] of fields) {
    const el = form.elements[name];
    if (type === "checkbox") data[name] = el.checked;
    else if (el.value !== "") data[name] = el.value;
  }
  return data;
}

function sure(button, work) {
  if (button.dataset.sure) act(button, work);
  else { button.dataset.sure = "1"; button.textContent = "Delete for good?"; }
}

function recordDialog(name, record) {
  const form = FORMS[name];
  openDialog(record ? `Change ${form.one}` : `Add ${form.one}`, true, h("form", {
    className: "scroll padded",
    onsubmit: (e) => {
      e.preventDefault();
      act(e.submitter, async () => {
        await api(record ? "PUT" : "POST", `/records/${name}${record ? `/${record.id}` : ""}`, readForm(e.target, form.fields));
        closeDialog();
        await showRecords(name);
        toast("Saved");
      });
    },
  }, form.fields.map((f) => fieldView(f, record?.[f[0]])),
  h("div", { className: "row" }, h("button", { className: "main" }, "Save"),
    record && h("button", { type: "button", className: "danger", onclick: (e) => sure(e.target, async () => { await api("DELETE", `/records/${name}/${record.id}`); closeDialog(); await showRecords(name); }) }, "Delete"))));
}

/* Invoices */

async function invoicesView() {
  const list = await api("GET", "/invoices");
  const words = { draft: "Draft", sent: "Sent", paid: "Paid", cancelled: "Cancelled" };
  return h("section", {},
    h("div", { className: "row spread" }, h("h2", {}, "Invoices"), h("button", { className: "main", onclick: () => invoiceDialog() }, "New invoice")),
    list.length === 0 ? h("p", { className: "intro empty" }, "No invoices yet. Make one here, or give the team a goal that needs one.") : h("div", { className: "leads" }, list.map((i) => h("article", { className: "lead" },
      h("div", { className: "row spread" }, h("h3", {}, i.customer), h("strong", {}, taka(i.total))),
      h("p", { className: "hint grow" }, `${i.number}, ${day(i.day)}. ${i.lines.map((l) => l.name).join(", ")}`),
      h("p", { className: `state ${i.late ? "rejected" : i.status === "paid" ? "approved" : ""}` }, i.late ? `Late since ${day(i.due)}` : words[i.status], i.still_due > 0 && i.still_due !== i.total ? `, ${taka(i.still_due)} still due` : ""),
      h("div", { className: "row" },
        h("a", { className: "map-link", href: `/invoice/${i.id}`, target: "_blank" }, "Open to print"),
        i.status === "draft" && h("button", { className: "plain", onclick: (e) => act(e.target, async () => { await api("PATCH", `/invoices/${i.id}`, { status: "sent" }); await showRecords("invoices"); }) }, "I sent it"),
        i.still_due > 0 && h("button", { className: "plain", onclick: () => paymentDialog(i) }, "Money came in"),
        ["draft", "sent"].includes(i.status) && i.paid === 0 && h("button", { className: "plain danger", onclick: (e) => act(e.target, async () => { await api("PATCH", `/invoices/${i.id}`, { status: "cancelled" }); await showRecords("invoices"); }) }, "Cancel it")))))); 
}

function paymentDialog(invoice) {
  const fields = [["amount", "Amount in taka", "number", { min: 0.01, step: 0.01, required: true, max: invoice.still_due }], ["day", "Day", "date", { required: true }]];
  openDialog(`Payment for ${invoice.number}`, true, h("form", {
    className: "scroll padded",
    onsubmit: (e) => {
      e.preventDefault();
      act(e.submitter, async () => { await api("POST", `/invoices/${invoice.id}/payment`, readForm(e.target, fields)); closeDialog(); await showRecords("invoices"); toast("Written in the money book"); });
    },
  }, fieldView(fields[0], invoice.still_due), fieldView(fields[1]), h("button", { className: "main" }, "Save payment")));
}

function invoiceDialog() {
  const lines = h("div", {});
  const sum = h("p", { className: "sum" });
  const count = () => {
    const total = [...lines.children].reduce((all, r) => all + (r.querySelector(".q").value || 0) * (r.querySelector(".p").value || 0), 0);
    sum.textContent = `Total: ${taka(total)}`;
  };
  const addLine = () => {
    lines.append(h("div", { className: "bill" },
      h("input", { className: "n", required: true, "aria-label": "What it is for", placeholder: "Website, 5 pages" }),
      h("input", { className: "q", type: "number", min: 0.01, step: 0.01, value: 1, required: true, "aria-label": "Quantity", oninput: count }),
      h("input", { className: "p", type: "number", min: 0, step: 0.01, required: true, "aria-label": "Price each", placeholder: "Price", oninput: count })));
    count();
  };
  addLine();
  openDialog("New invoice", true, h("form", {
    className: "scroll padded",
    onsubmit: (e) => {
      e.preventDefault();
      const f = e.target.elements;
      const data = {
        customer: f.customer.value, email: f.email.value, due_days: Number(f.due_days.value), note: f.note.value,
        lines: [...lines.children].map((r) => ({ name: r.querySelector(".n").value, quantity: r.querySelector(".q").value, price: r.querySelector(".p").value })),
      };
      act(e.submitter, async () => { await api("POST", "/invoices", data); closeDialog(); await showRecords("invoices"); toast("Invoice saved as a draft"); });
    },
  }, input("customer", "Customer", { required: true }), input("email", "Email", { type: "email" }),
  h("div", { className: "field" }, h("label", {}, "What it is for, how many and the price of one"), lines, h("button", { type: "button", className: "plain", onclick: addLine }, "Add a line"), sum),
  input("due_days", "Days to pay", { type: "number", min: 0, max: 365, value: 14 }), input("note", "Note on the invoice"),
  h("button", { className: "main" }, "Save invoice")));
}

/* Posts */

const pictureUrl = (p) => `/api/picture?${new URLSearchParams({ headline: p.headline, line: p.line || "", button: p.button || "", style: p.style })}`;
const pictureView = (p) => h("img", { className: "picture", src: pictureUrl(p), alt: `Picture with the text: ${[p.headline, p.line, p.button].filter(Boolean).join(". ")}` });

async function pngOf(picture) {
  const image = new Image();
  image.src = pictureUrl(picture);
  await image.decode();
  // The letters inside the picture need a moment before the first copy.
  await new Promise((done) => setTimeout(done, 150));
  const canvas = h("canvas", { width: 1080, height: 1080 });
  canvas.getContext("2d").drawImage(image, 0, 0);
  return canvas.toDataURL("image/png");
}

async function postsView() {
  const { webhook, posts } = await api("GET", "/posts");
  const again = () => showRecords("posts");
  return h("section", {}, h("h2", {}, "Posts"),
    h("p", { className: "intro" }, webhook ? "Publish sends the text and the picture to your webhook." : "Copy the text and save the picture to post them yourself. To publish from here, add PUBLISH_WEBHOOK in .env, for example an n8n or Make address."),
    posts.length === 0 ? h("p", { className: "empty" }, "No posts yet. Give the team a goal that needs one.") : h("div", { className: "leads" }, posts.map((p) => h("article", { className: "lead" },
      p.picture && pictureView(p.picture),
      h("p", { className: "grow words" }, p.text),
      h("p", { className: `state ${p.status === "published" ? "approved" : ""}` }, p.status === "published" ? "Published" : `Ready, by ${agentName(p.author)}`),
      h("div", { className: "row" },
        p.status === "ready" && webhook && h("button", { className: "main", onclick: (e) => act(e.target, async () => { await api("POST", `/posts/${p.id}/publish`, { png: p.picture ? (await pngOf(p.picture)).split(",")[1] : "" }); await again(); toast("Published"); }) }, "Publish"),
        p.text && h("button", { className: "plain", onclick: async () => { try { await navigator.clipboard.writeText(p.text); toast("Copied"); } catch { toast("Copying is blocked here. Select the text instead."); } } }, "Copy text"),
        p.picture && h("button", { className: "plain", onclick: (e) => act(e.target, async () => { h("a", { href: await pngOf(p.picture), download: `post-${p.id}.png` }).click(); }) }, "Save picture"),
        p.status === "ready" && h("button", { className: "plain", onclick: (e) => act(e.target, async () => { await api("POST", `/posts/${p.id}/publish`, { by_hand: true }); await again(); }) }, "I posted it"),
        h("button", { className: "plain danger", onclick: (e) => sure(e.target, async () => { await api("DELETE", `/posts/${p.id}`); await again(); }) }, "Delete"))))));
}

/* Support */

async function showSupport(tab = state.supportTab || "tickets") {
  state.supportTab = tab;
  const body = await (tab === "calls" ? callsView() : ticketsView());
  if (state.page !== "support" || state.supportTab !== tab) return;
  page.replaceChildren(h("div", { className: "content" }, h("h1", {}, "Support"), tabRow([["tickets", "Tickets"], ["calls", "Calls"]], tab, showSupport), body));
}

async function ticketsView() {
  const tickets = await api("GET", "/tickets");
  const open = tickets.filter((t) => ["open", "ready"].includes(t.status));
  const closed = tickets.filter((t) => !open.includes(t));
  const busy = state.overview.runs.some((r) => OPEN.includes(r.status));
  return h("section", {},
    h("div", { className: "row spread" }, h("h2", {}, "Tickets"),
      h("div", { className: "row" }, h("button", { onclick: ticketDialog }, "Add ticket"),
        open.some((t) => t.status === "open") && !busy && !state.overview.demo && h("button", {
          className: "main",
          onclick: (e) => act(e.target, async () => {
            const { id } = await api("POST", "/runs", { goal: "Answer every open support ticket. Read each one in the records first. If a ticket needs a decision from the owner, say so in the reply and promise nothing." });
            state.runId = id;
            state.writing = false;
            await show("office");
          }),
        }, "Let the team answer"))),
    h("p", { className: "intro" }, "Questions from customers. They come in through your ", h("a", { href: "/contact", target: "_blank" }, "contact form"), " when someone picks \"I need help\", and from ", h("a", { href: "/call", target: "_blank" }, "phone calls"), ".", state.overview.demo && !state.overview.guest && open.length > 0 && " Add an AI service on the Company page, and the team can answer them."),
    open.length === 0 ? h("p", { className: "empty" }, "No open tickets.") : h("div", { className: "leads block" }, open.map(ticketCard)),
    closed.length > 0 && h("section", {}, h("h2", {}, "Done"), h("div", { className: "leads" }, closed.map(ticketCard))));
}

function ticketCard(t) {
  const set = (status) => (e) => act(e.target, async () => { await api("PATCH", `/tickets/${t.id}`, { status }); await loadOverview(); await showSupport(); });
  return h("article", { className: "lead" }, h("h3", {}, t.person), h("p", { className: "hint" }, [t.company, t.email].filter(Boolean).join(", ")),
    h("p", { className: "words grow" }, t.message),
    t.reply && h("div", { className: "reply" }, h("p", { className: "words" }, t.reply)),
    h("p", { className: `state ${t.status === "open" ? "rejected" : t.status === "answered" ? "approved" : ""}` }, { open: "Needs an answer", ready: "Reply is ready, not sent yet", answered: "Answered", closed: "Closed" }[t.status]),
    t.status === "ready" && t.detail && h("p", { className: "hint" }, t.detail),
    h("div", { className: "row" },
      t.reply && h("button", { className: "plain", onclick: async () => { try { await navigator.clipboard.writeText(t.reply); toast("Copied"); } catch { toast("Copying is blocked here. Select the text instead."); } } }, "Copy reply"),
      t.status === "ready" && h("button", { className: "plain", onclick: set("answered") }, "I sent it"),
      t.status !== "closed" ? h("button", { className: "plain", onclick: set("closed") }, "Close") : null,
      ["answered", "closed", "ready"].includes(t.status) && h("button", { className: "plain", onclick: set("open") }, "Open again")));
}

function ticketDialog() {
  openDialog("Add ticket", true, h("form", {
    className: "scroll padded",
    onsubmit: (e) => {
      e.preventDefault();
      const data = Object.fromEntries(new FormData(e.target));
      act(e.submitter, async () => { await api("POST", "/tickets", data); closeDialog(); await loadOverview(); await showSupport(); });
    },
  }, input("person", "Name", { required: true }), input("company", "Company"), input("email", "Email", { type: "email" }),
  h("div", { className: "field" }, h("label", { htmlFor: "message" }, "Question or problem"), h("textarea", { id: "message", name: "message", required: true, minLength: 5 })),
  h("button", { className: "main" }, "Add ticket")));
}
