const page = document.getElementById("page");
const state = { page: "work", overview: null, runId: null, run: null, seen: "", open: new Set(), drafts: {} };
const OPEN = ["planning", "running", "waiting_owner", "paused"];

const TASK_STATE = {
  queued: "Waiting for its turn",
  revising: "Being revised",
  in_review: "In review",
  waiting_owner: "Needs you",
  approved: "Approved",
  rejected: "Rejected",
  skipped: "Skipped",
};
const RUN_STATE = {
  planning: "Planning", running: "Working", waiting_owner: "Needs you",
  paused: "Paused", done: "Finished", stopped: "Stopped",
};
const EMAIL_STATE = { queued: "Waiting to be sent", sending: "Sending", sent: "Sent", failed: "Not sent", not_sent: "Not sent" };

function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (key in el && key !== "list") el[key] = value;
    else el.setAttribute(key, value === true ? "" : value);
  }
  el.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return el;
}

function markdown(text) {
  const el = h("div", { className: "md" });
  el.innerHTML = DOMPurify.sanitize(marked.parse(text || ""), { FORBID_TAGS: ["img", "style", "form", "input"] });
  for (const link of el.querySelectorAll("a")) {
    link.target = "_blank";
    link.rel = "noopener noreferrer";
  }
  return el;
}

let toastTimer;
function toast(text) {
  const el = document.getElementById("toast");
  el.textContent = text;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 5000);
}

async function api(method, path, body) {
  const response = await fetch(`/api${path}`, {
    method,
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  if (response.status === 401) {
    location.href = "/login";
    throw new Error("Sign in first.");
  }
  if (response.status === 204) return null;
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = Array.isArray(data.detail)
      ? data.detail.map((d) => `${d.loc[d.loc.length - 1]}: ${d.msg}`).join(". ")
      : data.detail;
    throw new Error(detail || "Something went wrong on the server. Try again.");
  }
  return data;
}

async function act(button, work) {
  button.disabled = true;
  try {
    await work();
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
  }
}

const agentName = (key) => {
  if (key === "owner") return "You";
  if (key === "system") return "Office";
  return state.overview.agents.find((a) => a.key === key)?.name || key;
};
const time = (value) => new Date(`${value}Z`).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

async function loadOverview() {
  state.overview = await api("GET", "/overview");
  document.title = state.overview.app;
  document.getElementById("brand").textContent = state.overview.app;
  const notice = document.getElementById("notice");
  notice.hidden = !state.overview.demo;
  notice.textContent = "Demo mode: the agents give canned answers. Add an API key in .env for real work.";
}

async function show(name) {
  state.page = name;
  state.seen = "";
  for (const button of document.querySelectorAll("[data-page]")) {
    if (button.dataset.page === name) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  await loadOverview();
  if (name === "work") {
    const open = state.overview.runs.find((r) => OPEN.includes(r.status));
    if (open) state.runId = open.id;
    await loadRun();
  }
  if (name === "leads") await showLeads();
  if (name === "team") showTeam();
  if (name === "company") await showCompany();
}

async function loadRun() {
  const run = state.runId ? await api("GET", `/runs/${state.runId}`) : null;
  const text = JSON.stringify([run, state.overview.runs]);
  if (text === state.seen || state.page !== "work") return;
  state.seen = text;
  state.run = run;
  for (const task of run?.tasks || []) if (task.status === "waiting_owner" && !state.drafts[`seen${task.id}`]) {
    state.drafts[`seen${task.id}`] = true;
    state.open.add(task.id);
  }
  drawWork();
}

function drawWork() {
  const focus = document.activeElement?.id;
  const run = state.run;
  const busy = state.overview.runs.some((r) => OPEN.includes(r.status));
  page.replaceChildren(...[
    run && runView(run),
    !busy && goalForm(),
    pastRuns(),
  ].filter(Boolean));
  if (focus) document.getElementById(focus)?.focus();
}

function goalForm() {
  const text = h("textarea", {
    id: "goal", value: state.drafts.goal || "", maxLength: 2000,
    placeholder: "Find small shops that need a website and prepare a first offer for them",
    oninput: (e) => { state.drafts.goal = e.target.value; },
  });
  return h("section", { className: "block form" },
    h("h1", {}, "What should the company get done?"),
    h("p", { className: "lead-text" }, "The CEO splits your goal into tasks for the right departments. Each agent does its part, a different agent checks it, and work that is not good enough goes back with feedback."),
    h("form", {
      onsubmit: (e) => {
        e.preventDefault();
        act(e.submitter, async () => {
          const { id } = await api("POST", "/runs", { goal: text.value });
          state.drafts.goal = "";
          state.runId = id;
          await show("work");
        });
      },
    },
    h("div", { className: "field" }, h("label", { htmlFor: "goal" }, "Goal"), text),
    h("button", { className: "main" }, "Give it to the team")));
}

function runView(run) {
  const open = OPEN.includes(run.status);
  const waiting = run.tasks.filter((t) => t.status === "waiting_owner").length;
  let line = run.activity;
  if (run.status === "waiting_owner") line = waiting === 1 ? "1 file needs you" : `${waiting} files need you`;
  else if (run.status === "paused") line = "Paused";
  else if (!open) line = RUN_STATE[run.status];
  else if (!line) line = "Working";
  const working = run.status === "planning" || run.status === "running";

  return h("section", { className: "block" },
    h("h1", { className: "goal" }, run.goal),
    h("div", { className: "row spread" },
      h("p", { className: `activity${working ? " working" : ""}` }, line),
      h("div", { className: "row" },
        run.status === "paused" && h("button", {
          className: "main",
          onclick: (e) => act(e.target, async () => { await api("POST", `/runs/${run.id}/resume`); await refresh(); }),
        }, "Continue"),
        open && h("button", {
          className: "danger",
          onclick: (e) => act(e.target, async () => { await api("POST", `/runs/${run.id}/stop`); await refresh(); }),
        }, "Stop"))),
    run.error && h("p", { className: "problem" }, run.error),
    run.plan && h("p", { className: "lead-text" }, run.plan),
    run.report && h("div", { className: "report block" }, markdown(run.report)),
    run.tasks.map((task) => fileView(task, run)));
}

function fileView(task, run) {
  const el = h("details", { className: `file ${task.status}`, open: state.open.has(task.id) },
    h("summary", {},
      h("h3", {}, task.title),
      h("p", { className: "who" }, `${agentName(task.agent)}, checked by ${agentName(task.reviewer)}`),
      h("p", { className: "state" }, TASK_STATE[task.status])),
    h("div", { className: "inside" }, documentView(task, run), sheetView(task)),
    task.status === "waiting_owner" && run.status !== "stopped" && ownerBox(task));
  el.addEventListener("toggle", () => { state.open[el.open ? "add" : "delete"](task.id); });
  return el;
}

function documentView(task, run) {
  const out = task.output;
  if (!out) return h("div", { className: "document" }, h("p", { className: "brief" }, task.brief), h("p", {}, "Nothing written yet."));
  const drafts = out.actions.filter((a) => a.type === "send_email");
  const scores = out.actions.filter((a) => a.type === "score_lead");
  const leadName = (id) => run.leads[id]?.company || run.leads[id]?.person || "Deleted lead";
  const mails = task.emails.length
    ? task.emails.map((m) => mailView(m.to_address, m.subject, m.body, `${EMAIL_STATE[m.status]}${m.detail ? `. ${m.detail}` : ""}`))
    : drafts.map((a) => mailView(run.leads[a.lead_id]?.email || leadName(a.lead_id), a.subject, a.body, "Draft"));
  return h("div", { className: "document" },
    h("p", { className: "brief" }, task.brief),
    markdown(out.document),
    mails.length > 0 && h("div", { className: "extra" }, h("h3", {}, "Emails"), mails),
    scores.length > 0 && h("div", { className: "extra scroll" }, h("h3", {}, "Lead scores"),
      h("table", {}, h("tbody", {}, scores.map((a) => h("tr", {}, h("td", {}, leadName(a.lead_id)), h("td", {}, a.score), h("td", {}, a.reason)))))),
    out.assumptions.length > 0 && h("div", { className: "extra" }, h("h3", {}, "Assumptions"), h("ul", {}, out.assumptions.map((a) => h("li", {}, a)))));
}

function mailView(to, subject, body, status) {
  return h("div", { className: "mail" },
    h("div", { className: "row spread" },
      h("strong", {}, subject),
      h("button", { className: "plain", onclick: async () => {
        try { await navigator.clipboard.writeText(`${subject}\n\n${body}`); toast("Copied"); } catch { toast("Copying is blocked here. Select the text instead."); }
      } }, "Copy")),
    h("p", { className: "hint" }, `To ${to}`),
    h("pre", {}, body),
    h("p", { className: "hint" }, status));
}

function sheetView(task) {
  const last = [...task.notes].reverse().find((n) => n.kind === "approved" || n.author === "owner");
  return h("aside", { className: "sheet" },
    h("h3", {}, "Note sheet"),
    task.notes.length + task.tools.length === 0 && h("p", { className: "hint" }, "Comments, tools used and approvals appear here."),
    [...task.tools, ...task.notes].sort((a, b) => (a.created_at < b.created_at ? -1 : 1)).map((n) => n.tool ? toolView(n) : h("div", { className: `entry ${n.kind}` },
      h("p", {}, n.text),
      h("p", { className: "sign" }, agentName(n.author), " ",
        h("span", {}, { sent_back: "sent it back", approved: "approved it", submitted: "handed it in" }[n.kind] || "",
          n.score ? `, ${n.score}/10` : "", ` at ${time(n.created_at)}`)))),
    task.status === "approved" && last && h("div", { className: "stamp" }, `Approved by ${last.author === "owner" ? "owner" : agentName(last.author)}`));
}

const TOOL_NAMES = {
  calculator: "used the calculator", search_memory: "searched the memory", read_task: "read another file",
  list_leads: "looked at the leads", remember: "noted a lesson",
};

function toolView(use) {
  const id = `tool${use.id}`;
  let text = use.result;
  if (use.tool === "remember" && use.ok) text = use.arguments.text;
  if (use.tool === "list_leads" && text.startsWith("{")) {
    text = JSON.parse(text).leads.map((l) => `${l.company || l.person}${l.score === null ? "" : `, ${l.score}/100`}`).join("\n");
  }
  const el = h("details", { className: "entry tool", open: state.open.has(id) },
    h("summary", {}, h("strong", {}, agentName(use.agent)), ` ${TOOL_NAMES[use.tool] || use.tool}${use.ok ? "" : ", with a mistake"}`),
    use.why && h("p", {}, use.why),
    h("pre", {}, text));
  el.addEventListener("toggle", () => { state.open[el.open ? "add" : "delete"](id); });
  return el;
}

function ownerBox(task) {
  const id = `feedback${task.id}`;
  const feedback = h("textarea", { id, value: state.drafts[id] || "", maxLength: 2000, oninput: (e) => { state.drafts[id] = e.target.value; } });
  const decide = (decision) => (e) => act(e.target, async () => {
    await api("POST", `/tasks/${task.id}/decision`, { decision, feedback: feedback.value });
    delete state.drafts[id];
    delete state.drafts[`seen${task.id}`];
    state.open.delete(task.id);
    await refresh();
  });
  const sends = task.output?.actions.some((a) => a.type === "send_email") && state.overview.email_ready && !state.run.demo;
  return h("div", { className: "owner-box" },
    h("p", {}, task.owner_reason),
    h("label", { htmlFor: id }, "Your note"),
    feedback,
    h("div", { className: "row" },
      h("button", { className: "main", onclick: decide("approve") }, sends ? "Approve and send" : "Approve"),
      h("button", { onclick: decide("revise") }, "Send back with my note"),
      h("button", { className: "danger", onclick: decide("reject") }, "Reject")));
}

function pastRuns() {
  const others = state.overview.runs.filter((r) => r.id !== state.runId);
  if (!others.length) return null;
  return h("section", { className: "block" }, h("h2", {}, "Other goals"),
    h("div", { className: "list" }, others.map((r) => h("button", {
      onclick: () => { state.runId = r.id; state.seen = ""; loadRun().catch((e) => toast(e.message)); scrollTo(0, 0); },
    }, r.goal, h("span", {}, RUN_STATE[r.status])))));
}

function showTeam() {
  const { departments, agents } = state.overview;
  const people = departments.flatMap((d) => d.people).length;
  page.replaceChildren(h("section", { className: "block" },
    h("h1", {}, "Team"),
    h("p", { className: "lead-text" }, `${agents.length} agents in ${departments.length} departments. ${people} jobs stay with people, because software cannot do them. For those, an agent can only write the plan or the work order.`)),
  h("div", { className: "departments" }, departments.map((d) => h("section", { className: "department" },
    h("h2", {}, d.name),
    h("ul", {},
      d.agents.map((key) => {
        const a = agents.find((x) => x.key === key);
        return h("li", {}, h("strong", {}, a.name), h("p", {}, a.job),
          h("p", { className: "hint" }, a.reviewer === "owner" ? "Reports to you" : `Checked by ${agentName(a.reviewer)}`));
      }),
      d.people.map((name) => h("li", { className: "person" }, h("strong", {}, name), h("p", { className: "hint" }, "Needs a person"))))))));
}

function input(name, label, props = {}) {
  return h("div", { className: "field" }, h("label", { htmlFor: name }, label), h("input", { id: name, name, ...props }));
}

async function showLeads() {
  const leads = await api("GET", "/leads");
  if (state.page !== "leads") return;
  const add = h("form", {
    onsubmit: (e) => {
      e.preventDefault();
      const data = Object.fromEntries(new FormData(e.target));
      act(e.submitter, async () => { await api("POST", "/leads", data); await showLeads(); toast("Lead added"); });
    },
  },
  input("company", "Company"), input("person", "Person"), input("email", "Email", { type: "email" }),
  h("div", { className: "field" }, h("label", { htmlFor: "notes" }, "What you know about them"), h("textarea", { id: "notes", name: "notes" })),
  h("button", { className: "main" }, "Add lead"));

  const csv = h("textarea", { id: "csv", placeholder: "company,person,email,notes\nRina Fashion,Rina,rina@example.com,Takes orders by phone" });
  const importer = h("form", {
    onsubmit: (e) => {
      e.preventDefault();
      act(e.submitter, async () => {
        const result = await api("POST", "/leads/import", { text: csv.value });
        await showLeads();
        toast(`Added ${result.added}. ${result.skipped.length ? `Skipped ${result.skipped.length}: ${result.skipped[0]}` : ""}`);
      });
    },
  }, h("div", { className: "field" }, h("label", { htmlFor: "csv" }, "Paste rows from a spreadsheet, saved as CSV"), csv), h("button", {}, "Import"));

  page.replaceChildren(
    h("section", { className: "block" },
      h("h1", {}, "Leads"),
      h("p", { className: "lead-text" }, "People who may become customers. They come from your public ", h("a", { href: "/contact", target: "_blank" }, "contact form"), " or from what you add below. Agents never make up a lead."),
      leads.length === 0 ? h("p", {}, "No leads yet. Add one below, or share your contact form.") :
        h("div", { className: "paper scroll" }, h("table", { className: "leads" },
          h("thead", {}, h("tr", {}, ["Lead", "Score", "Notes", "Status", ""].map((t) => h("th", {}, t)))),
          h("tbody", {}, leads.map(leadRow))))),
    h("section", { className: "block form" }, h("h2", {}, "Add a lead"), add),
    h("section", { className: "block form" }, h("h2", {}, "Import many"), importer));
}

function leadRow(lead) {
  return h("tr", {},
    h("td", {}, h("strong", {}, lead.company || lead.person), h("br"), lead.company && lead.person ? `${lead.person} ` : "", lead.email),
    h("td", {}, lead.score === null ? "" : `${lead.score}/100`),
    h("td", {}, lead.notes, lead.reason && h("p", { className: "hint" }, lead.reason)),
    h("td", {}, lead.do_not_contact ? "Do not contact" : { new: "New", good: "Good fit", weak: "Weak fit", contacted: "Contacted" }[lead.status]),
    h("td", {}, h("button", {
      className: "plain",
      onclick: (e) => act(e.target, async () => { await api("PATCH", `/leads/${lead.id}`, { do_not_contact: !lead.do_not_contact }); await showLeads(); }),
    }, lead.do_not_contact ? "Allow contact" : "Do not contact"),
    h("button", {
      className: "plain danger",
      onclick: (e) => {
        if (e.target.dataset.sure) act(e.target, async () => { await api("DELETE", `/leads/${lead.id}`); await showLeads(); });
        else { e.target.dataset.sure = "1"; e.target.textContent = "Delete for good?"; }
      },
    }, "Delete")));
}

async function showCompany() {
  const memories = await api("GET", "/memories");
  if (state.page !== "company") return;
  const company = state.overview.company;
  const area = (name, label, hint) => h("div", { className: "field" },
    h("label", { htmlFor: name }, label), h("textarea", { id: name, name, value: company[name] }), h("p", { className: "hint" }, hint));
  const language = h("select", { id: "language", name: "language" }, ["English", "Bangla"].map((l) => h("option", { value: l }, l)));
  language.value = company.language;

  page.replaceChildren(h("section", { className: "block form" },
    h("h1", {}, "Company"),
    h("p", { className: "lead-text" }, "Every agent reads this before working. What is not written here, they must not claim."),
    h("form", {
      onsubmit: (e) => {
        e.preventDefault();
        const data = Object.fromEntries(new FormData(e.target));
        data.auto_send = e.target.auto_send.checked;
        act(e.submitter, async () => { await api("PUT", "/company", data); await loadOverview(); toast("Company saved"); });
      },
    },
    input("name", "Company name", { value: company.name, required: true, maxLength: 120 }),
    area("services", "Services", "For example: business websites, online shops, mobile apps."),
    area("customers", "Target customers", "Who should the team look for?"),
    area("facts", "Facts the agents may use", "Prices, delivery times, finished projects, what you do not do."),
    h("div", { className: "field" }, h("label", { htmlFor: "language" }, "Agents write in"), language),
    h("div", { className: "field switch" },
      h("input", { type: "checkbox", id: "auto_send", name: "auto_send", checked: company.auto_send }),
      h("div", {}, h("label", { htmlFor: "auto_send" }, "Send emails without asking me"),
        h("p", { className: "hint" }, state.overview.email_ready
          ? "When this is off, an email the agents approved waits for your approval."
          : "Email is not set up yet, so approved emails are saved for you to copy. Add the SMTP settings in .env to send them."))),
    h("button", { className: "main" }, "Save company"))),
  h("section", { className: "block form" },
    h("h2", {}, "What the team remembers"),
    memories.length === 0 && h("p", { className: "lead-text" }, "Nothing yet. Lessons from approved work and your notes on sent back work appear here."),
    h("div", { className: "paper" }, memories.map((m) => h("div", { className: "memory" },
      h("div", {}, h("p", {}, m.text), h("p", { className: "hint" }, m.from_owner ? `Your note to ${agentName(m.agent)}` : `Learned by ${agentName(m.agent)}`)),
      h("button", { className: "plain danger", onclick: (e) => act(e.target, async () => {
        await api("DELETE", `/memories/${m.id}`);
        e.target.closest(".memory").remove();
      }) }, "Forget"))))));
}

async function refresh() {
  await loadOverview();
  await loadRun();
}

document.querySelectorAll("[data-page]").forEach((b) => b.addEventListener("click", () => show(b.dataset.page).catch((e) => toast(e.message))));
document.getElementById("logout").addEventListener("click", async () => {
  await api("POST", "/logout").catch(() => {});
  location.href = "/login";
});

show("work").catch((e) => toast(e.message));
setInterval(() => {
  if (document.hidden || state.page !== "work" || !state.run || !OPEN.includes(state.run.status)) return;
  refresh().catch(() => {});
}, 3000);
