const page = document.getElementById("page");
const dialog = document.getElementById("dialog");
const state = {
  page: "office", overview: null, runId: null, run: null, seen: "", writing: false, active: null,
  goal: "", feedback: {}, showing: null, building: null,
};
const OPEN = ["planning", "running", "waiting_owner", "paused"];
const TASK_STATE = {
  queued: "Waiting for its turn", revising: "Being improved", in_review: "Being checked", waiting_owner: "Needs you",
  approved: "Approved", rejected: "Rejected", skipped: "Skipped",
};
const RUN_STATE = {
  planning: "Planning", running: "Working", waiting_owner: "Needs you", paused: "Paused", done: "Finished", stopped: "Stopped",
};
const EMAIL_STATE = { queued: "Waiting to be sent", sending: "Sending", sent: "Sent", failed: "Not sent", not_sent: "Not sent" };
const TOOL_NAMES = {
  calculator: "used the calculator", search_memory: "searched the memory", read_task: "read another file",
  list_leads: "looked through the leads", read_lead: "read one lead", remember: "noted a lesson", find_businesses: "searched the map",
  book_summary: "added up the books", read_records: "read the records", run_code: "ran some code",
};
const IDEAS = [
  "Find dental clinics in Khulna that show no website on the map, and prepare an offer for them",
  "Plan a booking website for a dental clinic, with scope, design, test plan and cost",
  "Prepare a job post, interview questions and salary budget for a junior developer",
];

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

const agent = (key) => state.overview.agents.find((a) => a.key === key);
const departmentOf = (key) => state.overview.departments.find((d) => d.agents.includes(key));
const faceOf = (key) => face(key, departmentOf(key)?.key);
const agentName = (key) => {
  if (key === "owner") return "You";
  if (key === "system") return "Office";
  return agent(key)?.name || key;
};
async function loadOverview() {
  state.overview = await api("GET", "/overview");
  document.title = state.overview.app;
  document.getElementById("brand").textContent = state.overview.app;
  document.querySelector('[data-page="support"] .dot')?.remove();
  if (state.overview.open_tickets) document.querySelector('[data-page="support"]').append(h("span", { className: "dot" }, state.overview.open_tickets));
}

async function show(name) {
  state.page = name;
  state.seen = "";
  for (const button of document.querySelectorAll("[data-page]")) {
    if (button.dataset.page === name) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  await loadOverview();
  if (name === "office") {
    const open = state.overview.runs.find((r) => OPEN.includes(r.status));
    if (open) state.runId = open.id;
    buildOffice();
    await loadRun();
  }
  if (name === "leads") await showLeads();
  if (name === "support") await showSupport();
  if (name === "records") await showRecords();
  if (name === "company") await showCompany();
  scrollTo(0, 0);
}

async function loadRun() {
  const run = state.runId ? await api("GET", `/runs/${state.runId}`) : null;
  const text = JSON.stringify([run, state.overview.runs]);
  if (text === state.seen || state.page !== "office") return;
  state.seen = text;
  state.run = run;
  drawOffice();
  if (state.showing) showFile(state.showing);
}

async function refresh() {
  await loadOverview();
  await loadRun();
}

/* Office */

function buildOffice() {
  const { departments, company, app } = state.overview;
  const rooms = departments.map((d) => h("button", { className: "room", id: `room-${d.key}`, onclick: () => showDepartment(d) },
    h("span", {}, d.name, testedLine(d)),
    h("span", { className: "desk" }, d.agents.map((key) => {
      const el = face(key, d.key);
      el.dataset.agent = key;
      return el;
    }))));
  const lobby = h("button", {
    className: "room lobby", id: "room-owner",
    onclick: () => {
      const task = !state.writing && state.run?.status !== "stopped" && state.run?.tasks.find((t) => t.status === "waiting_owner");
      if (task) showFile(task.id);
      else toast("Files that need your decision land here.");
    },
  }, h("span", {}, "Your desk"), h("span", { className: "count" }));
  state.building = h("div", { className: "building" }, h("div", { className: "sign" }, company.name || app), h("div", { className: "floors" }, rooms, lobby));
  state.active = null;
  page.replaceChildren(
    h("section", { className: "scene dark" }, h("div", { className: "scene-inner" },
      h("div", { className: "status", id: "status" }), state.building, h("div", { className: "feed", id: "feed", tabIndex: 0 }))),
    h("div", { className: "content", id: "below" }));
}

function testedLine(d) {
  const results = d.agents.map((key) => state.overview.exams[key]).filter(Boolean);
  if (!results.length) return null;
  return h("small", {}, `${results.filter((r) => r.passed).length} of ${d.agents.length} passed the test`);
}

function drawOffice() {
  const run = state.writing ? null : state.run;
  drawStatus(run);
  drawRooms(run);
  drawFeed(run);
  drawBelow(run);
}

function drawStatus(run) {
  const box = document.getElementById("status");
  if (!run) {
    if (box.querySelector("textarea")) return;
    const text = h("textarea", { id: "goal", value: state.goal, maxLength: 2000, oninput: (e) => { state.goal = e.target.value; } });
    box.replaceChildren(
      ...(state.overview.demo ? [h("p", { className: "demo" }, "Demo mode: the agents give canned answers. Add an AI service on the Company page for real work.")] : []),
      h("h1", {}, "What should the company get done?"),
      h("form", {
        onsubmit: (e) => {
          e.preventDefault();
          act(e.submitter, async () => {
            const { id } = await api("POST", "/runs", { goal: text.value });
            state.goal = "";
            state.runId = id;
            state.writing = false;
            await refresh();
            scrollTo(0, 0);
          });
        },
      }, h("label", { htmlFor: "goal" }, "Your goal"), text, h("button", { className: "main" }, "Give it to the team")),
      h("div", { className: "ideas" }, h("p", {}, "Or start from one of these"),
        IDEAS.map((idea) => h("button", { type: "button", onclick: () => { state.goal = text.value = idea; text.focus(); } }, idea))));
    return;
  }

  const open = OPEN.includes(run.status);
  const finished = run.tasks.filter((t) => ["approved", "rejected", "skipped"].includes(t.status)).length;
  const waiting = run.tasks.filter((t) => t.status === "waiting_owner").length;
  let now = run.activity || RUN_STATE[run.status];
  if (run.status === "waiting_owner") now = waiting === 1 ? "The team is waiting for your decision on 1 file" : `The team is waiting for your decision on ${waiting} files`;
  const bar = h("div", {});
  bar.style.width = `${run.tasks.length ? (finished / run.tasks.length) * 100 : 0}%`;
  box.replaceChildren(...[
    state.overview.demo && h("p", { className: "demo" }, "Demo mode: these are canned answers."),
    h("h1", { className: "goal" }, run.goal),
    h("div", { className: "meter" }, bar),
    h("p", {}, run.tasks.length ? `${finished} of ${run.tasks.length} files finished` : "The CEO is splitting the goal into files"),
    h("p", { className: "now" }, now),
    run.error && h("p", { className: "problem" }, run.error),
    h("div", { className: "row" },
      open && waiting > 0 && h("button", { className: "main", onclick: () => showFile(run.tasks.find((t) => t.status === "waiting_owner").id) }, "Decide now"),
      run.status === "paused" && h("button", { className: "main", onclick: (e) => act(e.target, async () => { await api("POST", `/runs/${run.id}/resume`); await refresh(); }) }, "Continue"),
      open && h("button", { className: "danger", onclick: (e) => act(e.target, async () => { await api("POST", `/runs/${run.id}/stop`); await refresh(); }) }, "Stop"),
      !open && !state.overview.runs.some((r) => OPEN.includes(r.status)) && h("button", { className: "main", onclick: () => { state.writing = true; drawOffice(); } }, "Give a new goal")),
  ].filter(Boolean));
}

function drawRooms(run) {
  const took = new Set(run ? run.tasks.flatMap((t) => [t.output && t.agent, t.score !== null && t.reviewer]).filter(Boolean) : []);
  if (run && run.plan) took.add("ceo");
  const active = run?.active_agent || null;
  for (const d of state.overview.departments) {
    const room = document.getElementById(`room-${d.key}`);
    room.classList.toggle("used", d.agents.some((key) => took.has(key)));
    room.classList.toggle("busy", d.agents.includes(active));
    for (const el of room.querySelectorAll(".face")) {
      el.classList.toggle("took-part", took.has(el.dataset.agent));
      el.classList.toggle("working", el.dataset.agent === active);
    }
  }
  const waiting = run ? run.tasks.filter((t) => t.status === "waiting_owner").length : 0;
  const desk = document.getElementById("room-owner");
  desk.classList.toggle("busy", waiting > 0);
  desk.querySelector(".count").textContent = waiting ? `${waiting} to decide` : "Nothing waiting";

  const place = active ? departmentOf(active).key : run?.status === "waiting_owner" ? "owner" : null;
  if (place && state.active && place !== state.active) flyPaper(state.active, place);
  if (place) state.active = place;
}

function flyPaper(from, to) {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const box = state.building.getBoundingClientRect();
  const middle = (key) => {
    const r = document.getElementById(`room-${key}`).getBoundingClientRect();
    return [r.left - box.left + r.width / 2, r.top - box.top + r.height / 2];
  };
  const [x1, y1] = middle(from);
  const [x2, y2] = middle(to);
  const paper = h("div", { className: "paper-plane" });
  state.building.append(paper);
  paper.animate([
    { transform: `translate(${x1}px, ${y1}px) scale(0.6)` },
    { transform: `translate(${(x1 + x2) / 2}px, ${Math.min(y1, y2) - 20}px) scale(1.15) rotate(8deg)`, offset: 0.5 },
    { transform: `translate(${x2}px, ${y2}px) scale(0.6)` },
  ], { duration: 1100, easing: "ease-in-out" }).onfinish = () => paper.remove();
}

function drawFeed(run) {
  const feed = document.getElementById("feed");
  feed.hidden = !run;
  if (!run) return;
  const atEnd = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 60 || !feed.childElementCount;
  const events = run.tasks.flatMap((t) => [...t.tools, ...t.notes].map((e) => ({ ...e, title: t.title })));
  feed.replaceChildren(...[
    run.plan ? message("ceo", "made the plan", run.plan) : h("p", { className: "office-note" }, "The CEO is reading your goal."),
    ...talk(events),
    run.report && message("ceo", "finished the report", "The report is ready. You can read it below."),
  ].filter(Boolean));
  if (atEnd) feed.scrollTop = feed.scrollHeight;
}

function talk(events) {
  return [...events].sort((a, b) => (a.created_at < b.created_at ? -1 : 1)).map((e) => {
    if (e.tool) return h("p", { className: "step" }, `${agentName(e.agent)} ${TOOL_NAMES[e.tool] || e.tool}${toolDetail(e)}`);
    if (e.author === "system") return h("p", { className: "office-note" }, e.text);
    const what = { submitted: "handed in", sent_back: `sent it back, ${e.score}/10`, approved: `approved it, ${e.score}/10`, owner: "answered" }[e.kind];
    return message(e.author, what, e.text, e.kind);
  });
}

function toolDetail(use) {
  if (!use.ok) return ", but it did not work and is trying again";
  if (use.tool === "calculator") return `: ${use.result}`;
  if (use.tool === "remember") return `: ${use.arguments.text}`;
  if (use.tool === "find_businesses") return ` for ${use.arguments.kind} in ${use.arguments.place}${use.result.startsWith("{") ? `, ${JSON.parse(use.result).total} found` : ""}`;
  if (use.tool === "read_records") return `: ${use.arguments.table}`;
  if (use.tool === "search_memory") return ` for "${use.arguments.query}"`;
  return "";
}

function message(author, what, text, kind = "") {
  return h("div", { className: `message ${kind}` },
    author === "owner" ? face("owner", "management") : faceOf(author),
    h("p", {}, h("b", {}, agentName(author)), " ", h("span", { className: "mark" }, what)),
    h("p", { className: "words" }, text));
}

function drawBelow(run) {
  const others = state.overview.runs.filter((r) => !run || r.id !== run.id);
  const waiting = run && run.status !== "stopped" ? run.tasks.filter((t) => t.status === "waiting_owner") : [];
  document.getElementById("below").replaceChildren(...[
    waiting.length > 0 && h("section", { className: "block" }, h("h2", {}, "Waiting for your decision"),
      waiting.map((t) => h("div", { className: "decision" }, faceOf(t.agent),
        h("div", {}, h("h3", {}, t.title), h("p", {}, t.owner_reason)),
        h("button", { className: "main", onclick: () => showFile(t.id) }, "Read and decide")))),
    run?.report && h("section", { className: "block" }, h("h2", {}, "Report from the CEO"), h("div", { className: "report" }, markdown(run.report))),
    run?.tasks.length > 0 && h("section", { className: "block" }, h("h2", {}, "Files"), h("div", { className: "files" }, run.tasks.map(fileCard))),
    others.length > 0 && h("section", { className: "block" }, h("h2", {}, run ? "Other goals" : "Earlier goals"),
      h("div", { className: "list" }, others.map((r) => h("button", {
        onclick: () => {
          state.runId = r.id;
          state.writing = false;
          state.active = null;
          state.seen = "";
          document.getElementById("feed").replaceChildren();
          loadRun().then(() => scrollTo(0, 0)).catch((e) => toast(e.message));
        },
      }, r.goal, h("span", {}, RUN_STATE[r.status]))))),
  ].filter(Boolean));
}

function fileCard(task) {
  const back = task.status === "revising" || task.status === "rejected";
  const steps = [task.version > 0, task.score !== null, task.status === "approved"];
  return h("button", { className: "file", onclick: () => showFile(task.id) },
    h("h3", {}, task.title),
    h("div", { className: "pair" }, faceOf(task.agent), faceOf(task.reviewer), h("span", {}, `${agentName(task.agent)}, checked by ${agentName(task.reviewer)}`)),
    h("div", { className: "track" }, steps.map((done, i) => h("i", { className: done ? (back && i === 1 ? "back" : "done") : "" }))),
    h("div", { className: "row spread" }, h("span", { className: `state ${task.status}` }, TASK_STATE[task.status]),
      task.version > 1 && h("span", { className: "hint" }, `Version ${task.version}`)));
}

/* Dialogs */

function openDialog(title, small, ...body) {
  const scroll = dialog.querySelector(".scroll")?.scrollTop || 0;
  const same = dialog.open && dialog.dataset.title === title;
  dialog.className = small ? "small" : "";
  dialog.dataset.title = title;
  dialog.setAttribute("aria-label", title);
  dialog.replaceChildren(
    h("div", { className: "top" }, h("h2", {}, title), h("button", { className: "plain", onclick: closeDialog }, "Close")),
    ...body.filter(Boolean));
  if (!dialog.open) dialog.showModal();
  if (same) dialog.querySelector(".scroll").scrollTop = scroll;
}
// Forget the file first. A refresh that lands while the dialog closes would open it again.
function closeDialog() {
  state.showing = null;
  dialog.close();
}
dialog.addEventListener("close", () => { state.showing = null; });
dialog.addEventListener("click", (e) => { if (e.target === dialog) closeDialog(); });

function showDepartment(d) {
  openDialog(d.name, true, h("div", { className: "scroll padded" },
    d.agents.map((key) => h("div", { className: "person" }, faceOf(key), h("h3", {}, agentName(key)), h("p", {}, agent(key).job),
      h("div", {}, h("p", { className: "hint" }, agent(key).reviewer === "owner" ? "Reports to you" : `Checked by ${agentName(agent(key).reviewer)}`), examView(key)))),
    d.people.map((name) => h("div", { className: "person" }, h("div", { className: "nobody" }), h("h3", {}, name),
      h("p", { className: "hint" }, "Stays with a person. An agent can only write the plan or the work order.")))));
}

function examView(key) {
  const exam = state.overview.exams[key];
  if (!exam) return h("p", { className: "exam" }, "Not tested with a real task yet");
  const score = exam.score ? `, ${exam.score}/10` : "";
  if (exam.passed) return h("p", { className: "exam passed" }, `Passed its test${score}`);
  return h("details", { className: "exam failed" }, h("summary", {}, `Failed its test${score}`),
    exam.problems.map((p) => h("p", {}, p)), h("p", {}, exam.feedback));
}

function showFile(id) {
  const run = state.run;
  const task = run.tasks.find((t) => t.id === id);
  if (!task) return;
  if (dialog.open && dialog.contains(document.activeElement) && document.activeElement.tagName === "TEXTAREA") return;
  state.showing = id;
  openDialog(task.title, false,
    h("div", { className: "scroll" }, h("div", { className: "inside" }, documentView(task, run),
      h("aside", { className: "talk" }, h("h3", {}, "How it went"),
        task.notes.length + task.tools.length === 0 ? h("p", { className: "hint" }, "Nobody has started on this file yet.") : talk([...task.tools, ...task.notes])))),
    task.status === "waiting_owner" && run.status !== "stopped" && decideBox(task));
}

function documentView(task, run) {
  const out = task.output;
  const pair = h("div", { className: "pair" }, faceOf(task.agent), faceOf(task.reviewer), h("span", {}, `${agentName(task.agent)}, checked by ${agentName(task.reviewer)}`));
  if (!out) return h("div", { className: "document" }, pair, h("p", { className: "hint" }, task.brief), h("p", {}, "Nothing written yet."));
  const drafts = out.actions.filter((a) => a.type === "send_email");
  const scores = out.actions.filter((a) => a.type === "score_lead");
  const messages = out.actions.filter((a) => a.type === "write_message");
  const added = out.actions.filter((a) => a.type === "add_lead");
  const leadName = (id) => run.leads[id]?.company || run.leads[id]?.person || "Deleted lead";
  const mails = task.emails.length
    ? task.emails.map((m) => mailView(m.to_address, m.subject, m.body, `${EMAIL_STATE[m.status]}${m.detail ? `. ${m.detail}` : ""}`))
    : drafts.map((a) => mailView(run.leads[a.lead_id]?.email || leadName(a.lead_id), a.subject, a.body, "Draft"));
  return h("div", { className: "document" }, pair,
    h("p", { className: "hint" }, task.brief),
    markdown(out.document),
    mails.length > 0 && h("div", { className: "extra" }, h("h3", {}, "Emails"), mails),
    out.actions.filter((a) => a.type === "reply_ticket").map((a) => h("div", { className: "mail" },
      h("strong", {}, `Reply to ${run.tickets[a.ticket_id]?.person || "a deleted ticket"}`), h("p", { className: "hint" }, run.tickets[a.ticket_id]?.message || ""), h("pre", {}, a.body))),
    out.actions.filter((a) => a.type === "publish_post").map((a) => h("div", { className: "mail" }, h("strong", {}, "Post"),
      a.picture && pictureView(a.picture), a.body && h("pre", {}, a.body), h("p", { className: "hint" }, task.status === "approved" ? "Ready on the Records page, under Posts." : "Draft"))),
    out.actions.filter((a) => a.type === "make_invoice").map((a) => h("div", { className: "mail" }, h("strong", {}, `Invoice for ${a.invoice.customer}`),
      h("table", {}, h("tbody", {}, a.invoice.lines.map((l) => h("tr", {}, h("td", {}, l.name), h("td", {}, `${Number(l.quantity)} x ${taka(l.price)}`), h("td", {}, taka(l.quantity * l.price)))))),
      h("p", { className: "hint" }, task.status === "approved" ? "Saved as a draft on the Records page, under Invoices." : "Draft"))),
    messages.length > 0 && h("div", { className: "extra" }, h("h3", {}, "WhatsApp messages"), messages.map((a) => messageView(a, run.leads[a.lead_id], task))),
    added.length > 0 && h("div", { className: "extra" }, h("h3", {}, "New leads from the map"),
      h("table", {}, h("tbody", {}, added.map((a) => h("tr", {}, h("td", {}, run.places[a.place_id] || a.place_id), h("td", {}, h("b", {}, a.score)), h("td", {}, a.reason))))),
      task.status === "approved" && h("p", { className: "hint" }, "They wait on the Leads page for you to accept.")),
    scores.length > 0 && h("div", { className: "extra" }, h("h3", {}, "Lead scores"),
      h("table", {}, h("tbody", {}, scores.map((a) => h("tr", {}, h("td", {}, leadName(a.lead_id)), h("td", {}, h("b", {}, a.score)), h("td", {}, a.reason)))))),
    out.assumptions.length > 0 && h("div", { className: "extra" }, h("h3", {}, "Assumptions"), h("ul", {}, out.assumptions.map((a) => h("li", {}, a)))));
}

function mailView(to, subject, body, status) {
  return h("div", { className: "mail" },
    h("div", { className: "row spread" }, h("strong", {}, subject),
      h("button", {
        className: "plain",
        onclick: async () => {
          try {
            await navigator.clipboard.writeText(`${subject}\n\n${body}`);
            toast("Copied");
          } catch {
            toast("Copying is blocked here. Select the text instead.");
          }
        },
      }, "Copy")),
    h("p", { className: "hint" }, `To ${to}`), h("pre", {}, body), h("p", { className: "hint" }, status));
}

function messageView(action, lead, task) {
  const ready = task.status === "approved" && lead?.whatsapp && !lead.do_not_contact;
  return h("div", { className: "mail" },
    h("strong", {}, lead ? lead.company || lead.person : "Deleted lead"),
    h("p", { className: "hint" }, lead?.phone || ""),
    h("pre", {}, action.body),
    ready
      ? h("div", { className: "row" },
        h("a", { className: "button", href: `https://wa.me/${lead.whatsapp}?text=${encodeURIComponent(action.body)}`, target: "_blank", rel: "noopener" }, "Open in WhatsApp"),
        lead.status !== "contacted" && h("button", {
          onclick: (e) => act(e.target, async () => { await api("PATCH", `/leads/${action.lead_id}`, { contacted: true }); await refresh(); toast("Marked as contacted"); }),
        }, "I sent it"))
      : h("p", { className: "hint" }, task.status === "approved" ? "This lead cannot get a WhatsApp message." : "Draft"));
}

function decideBox(task) {
  const id = `feedback${task.id}`;
  const text = h("textarea", { id, value: state.feedback[id] || "", maxLength: 2000, oninput: (e) => { state.feedback[id] = e.target.value; } });
  const decide = (decision) => (e) => act(e.target, async () => {
    await api("POST", `/tasks/${task.id}/decision`, { decision, feedback: text.value });
    delete state.feedback[id];
    closeDialog();
    await refresh();
  });
  const sends = task.output?.actions.some((a) => a.type === "send_email") && state.overview.email_ready && !state.run.demo;
  return h("div", { className: "decide" },
    h("label", { htmlFor: id }, "Your note to the team"), text,
    h("div", { className: "row" },
      h("button", { className: "main", onclick: decide("approve") }, sends ? "Approve and send" : "Approve"),
      h("button", { onclick: decide("revise") }, "Send back with my note"),
      h("button", { className: "danger", onclick: decide("reject") }, "Reject")));
}

/* Leads */

function input(name, label, props = {}) {
  return h("div", { className: "field" }, h("label", { htmlFor: name }, label), h("input", { id: name, name, ...props }));
}

async function showLeads() {
  const leads = await api("GET", "/leads");
  if (state.page !== "leads") return;
  const found = leads.filter((l) => l.status === "found");
  const list = leads.filter((l) => l.status !== "found");
  page.replaceChildren(h("div", { className: "content" },
    h("div", { className: "row spread" }, h("h1", {}, "Leads"),
      h("div", { className: "row" },
        h("button", { onclick: importDialog }, "Import a list"), h("button", { onclick: addDialog }, "Add lead"),
        h("button", { className: "main", onclick: () => mapDialog().catch((e) => toast(e.message)) }, "Find on the map"))),
    h("p", { className: "intro" }, "People who may become customers. They come from the map, from your public ", h("a", { href: "/contact", target: "_blank" }, "contact form"), " or from what you add here."),
    found.length > 0 && h("section", { className: "block" }, h("h2", {}, "Found by your team"),
      h("p", { className: "intro" }, "Nobody writes to these until you accept them."), h("div", { className: "leads" }, found.map(leadCard))),
    list.length === 0 ? h("p", {}, "No leads yet. Search the map to find the first ones.") : h("div", { className: "leads" }, list.map(leadCard)),
    leads.some((l) => l.place_id) && h("p", { className: "hint credit" }, "Map data © ", h("a", { href: "https://www.openstreetmap.org/copyright", target: "_blank", rel: "noopener" }, "OpenStreetMap contributors"))));
}

async function mapDialog() {
  const { kinds } = await api("GET", "/map");
  const kind = h("select", { id: "kind" }, kinds.map((k) => h("option", { value: k }, k[0].toUpperCase() + k.slice(1))));
  const place = h("input", { id: "place", required: true, minLength: 2, placeholder: "Khulna" });
  const results = h("div", { className: "results", role: "status" });
  openDialog("Find on the map", true, h("div", { className: "scroll padded" },
    h("form", {
      onsubmit: (e) => {
        e.preventDefault();
        results.replaceChildren(h("p", { className: "hint" }, "Searching. A busy map server can take a minute."));
        act(e.submitter, async () => {
          try {
            showResults(results, await api("POST", "/map/search", { kind: kind.value, place: place.value }));
          } catch (error) {
            results.replaceChildren(h("p", { className: "problem" }, error.message));
          }
        });
      },
    },
    h("div", { className: "two" },
      h("div", { className: "field" }, h("label", { htmlFor: "kind" }, "Kind of business"), kind),
      h("div", { className: "field" }, h("label", { htmlFor: "place" }, "Town or area"), place)),
    h("button", { className: "main" }, "Search")), results));
}

function showResults(box, places) {
  if (!places.length) {
    box.replaceChildren(h("p", {}, "The map lists none of these there. Try a bigger town or another kind."));
    return;
  }
  const without = places.filter((p) => !p.website).length;
  const form = h("form", {
    onsubmit: (e) => {
      e.preventDefault();
      const chosen = new FormData(form).getAll("place");
      if (!chosen.length) return toast("Tick at least one business.");
      act(e.submitter, async () => {
        const { added } = await api("POST", "/map/add", { place_ids: chosen });
        closeDialog();
        await showLeads();
        toast(added === 1 ? "1 lead added" : `${added} leads added`);
      });
    },
  },
  h("p", {}, `${places.length} found. ${without} show no website on the map. Check before you say they have none, because the map can be out of date.`),
  places.map((p) => h("label", { className: "place" },
    h("input", { type: "checkbox", name: "place", value: p.id, disabled: p.is_lead }),
    h("span", {}, h("b", {}, p.name), h("br"),
      h("span", { className: "hint" }, [p.is_lead && "Already a lead", p.phone || "No phone number", p.address, p.website ? "Has a website" : "No website on the map"].filter(Boolean).join(". "))))),
  h("p", { className: "hint" }, "Map data © OpenStreetMap contributors"),
  h("button", { className: "main" }, "Add the ticked ones"));
  box.replaceChildren(form);
}

function leadCard(lead) {
  const change = (work) => (e) => act(e.target, async () => { await work(); await showLeads(); });
  return h("article", { className: "lead" },
    h("div", { className: "row spread" }, h("h3", {}, lead.company || lead.person),
      lead.score !== null && h("span", { className: `score ${lead.score >= 60 ? "good" : ""}`, title: "Fit score out of 100" }, lead.score)),
    h("p", { className: "hint" }, [lead.company && lead.person, lead.phone, lead.email, lead.address].filter(Boolean).join(", ")),
    h("div", { className: "grow" }, h("p", {}, lead.notes), lead.reason && h("p", { className: "hint" }, lead.reason)),
    h("p", { className: "state" }, lead.do_not_contact ? "Do not contact" : { found: "Waiting for you", new: "New", good: "Good fit", weak: "Weak fit", contacted: "Contacted" }[lead.status]),
    h("div", { className: "row" },
      lead.place_id && h("a", { className: "map-link", href: `https://www.openstreetmap.org/${lead.place_id}`, target: "_blank", rel: "noopener" }, "See on the map"),
      lead.status === "found" && h("button", { className: "main", onclick: change(() => api("PATCH", `/leads/${lead.id}`, { accepted: true })) }, "Accept"),
      lead.status !== "found" && h("button", { className: "plain", onclick: change(() => api("PATCH", `/leads/${lead.id}`, { do_not_contact: !lead.do_not_contact })) }, lead.do_not_contact ? "Allow contact" : "Do not contact"),
      h("button", {
        className: "plain danger",
        onclick: (e) => {
          if (e.target.dataset.sure) change(() => api("DELETE", `/leads/${lead.id}`))(e);
          else { e.target.dataset.sure = "1"; e.target.textContent = "Delete for good?"; }
        },
      }, "Delete")));
}

function addDialog() {
  openDialog("Add lead", true, h("form", {
    className: "scroll padded",
    onsubmit: (e) => {
      e.preventDefault();
      const data = Object.fromEntries(new FormData(e.target));
      act(e.submitter, async () => { await api("POST", "/leads", data); closeDialog(); await showLeads(); toast("Lead added"); });
    },
  }, input("company", "Company"), input("person", "Person"), input("email", "Email", { type: "email" }), input("phone", "Phone", { type: "tel" }),
  h("div", { className: "field" }, h("label", { htmlFor: "notes" }, "What you know about them"), h("textarea", { id: "notes", name: "notes" })),
  h("button", { className: "main" }, "Add lead")));
}

function importDialog() {
  const csv = h("textarea", { id: "csv", rows: 8, placeholder: "company,person,email,phone,notes\nRina Fashion,Rina,rina@example.com,01700000000,Takes orders by phone" });
  openDialog("Import a list", true, h("form", {
    className: "scroll padded",
    onsubmit: (e) => {
      e.preventDefault();
      act(e.submitter, async () => {
        const result = await api("POST", "/leads/import", { text: csv.value });
        closeDialog();
        await showLeads();
        toast(`Added ${result.added}. ${result.skipped.length ? `Skipped ${result.skipped.length}: ${result.skipped[0]}` : ""}`);
      });
    },
  }, h("div", { className: "field" }, h("label", { htmlFor: "csv" }, "Paste rows from a spreadsheet, saved as CSV"), csv), h("button", { className: "main" }, "Import")));
}

/* Company */

async function showCompany() {
  const memories = await api("GET", "/memories");
  if (state.page !== "company") return;
  const company = state.overview.company;
  const area = (name, label, hint) => h("div", { className: "field" },
    h("label", { htmlFor: name }, label), h("textarea", { id: name, name, value: company[name] }), h("p", { className: "hint" }, hint));
  const language = h("select", { id: "language", name: "language" }, ["English", "Bangla"].map((l) => h("option", { value: l }, l)));
  language.value = company.language;

  page.replaceChildren(await servicesView(), h("div", { className: "content columns" },
    h("section", {},
      h("h1", {}, "Company"),
      h("p", { className: "intro" }, "Every agent reads this before working. What is not written here, they must not claim."),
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
    h("section", {},
      h("h2", {}, "What the team remembers"),
      h("p", { className: "intro" }, "Lessons from approved work, and your notes on work you sent back."),
      memories.length === 0 && h("p", {}, "Nothing yet."),
      memories.map((m) => h("div", { className: "memory" }, h("p", {}, m.text),
        h("p", { className: "hint" }, m.from_owner ? `Your note to ${agentName(m.agent)}` : `Learned by ${agentName(m.agent)}`),
        h("button", {
          className: "plain danger",
          onclick: (e) => act(e.target, async () => { await api("DELETE", `/memories/${m.id}`); e.target.closest(".memory").remove(); }),
        }, "Forget"))))));
}

for (const button of document.querySelectorAll("[data-page]")) {
  button.prepend(icon(button.dataset.page));
  button.addEventListener("click", () => show(button.dataset.page).catch((e) => toast(e.message)));
}
document.getElementById("logout").addEventListener("click", async () => {
  await api("POST", "/logout").catch(() => {});
  location.href = "/login";
});

show("office").catch((e) => toast(e.message));
setInterval(() => {
  if (document.hidden || state.page !== "office" || !state.run || !OPEN.includes(state.run.status)) return;
  refresh().catch(() => {});
}, 1500);
