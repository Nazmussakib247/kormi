/* Documents */

const LEVELS = { public: "Customers may hear it", team: "Every agent", management: "Only management, HR, finance, audit and legal" };

async function send(path, file) {
  const response = await fetch(`/api${path}`, { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "This file could not be sent. Try again.");
  return data;
}

async function sendAll(files, path, done) {
  const problems = [];
  for (const file of files) await send(`${path}?name=${encodeURIComponent(file.name)}`, file).catch((e) => problems.push(`${file.name}: ${e.message}`));
  await done();
  toast(problems.length ? problems.join(" ") : `${files.length} added`);
}

function filePicker(label, work) {
  const box = h("input", { type: "file", accept: ".pdf,.docx,.txt,.md", multiple: true, className: "quiet", tabIndex: -1, "aria-label": label });
  const button = h("button", { onclick: () => box.click() }, label);
  box.addEventListener("change", () => act(button, async () => {
    const files = [...box.files];
    box.value = "";
    if (files.length) await work(files);
  }));
  return h("span", {}, box, button);
}

async function documentsView() {
  const list = await api("GET", "/documents");
  return h("section", {},
    list.length > 0 && askView(),
    h("div", { className: "row spread" }, h("h2", {}, "Documents"),
      !state.overview.guest && filePicker("Add documents", (files) => sendAll(files, "/documents/upload", () => showRecords("documents")))),
    h("p", { className: "intro" }, "Price lists, policies, contracts. Agents look things up here and write the source behind each fact. PDF, Word and text files. In a PDF some Bangla words can be misread, so Word is safer for Bangla."),
    list.length === 0 ? h("p", { className: "empty" }, "No documents yet.") : h("div", { className: "lines" }, list.map((d) => h("button", { className: "line", onclick: () => documentDialog(d).catch((e) => toast(e.message)) },
      h("strong", {}, d.name), h("span", { className: "side" }, `${d.pages} ${d.kind === "pdf" ? "page" : "part"}${d.pages === 1 ? "" : "s"}`), h("span", { className: "hint" }, LEVELS[d.level])))));
}

function askView() {
  const answer = h("div", { role: "status" });
  const question = h("input", { id: "question", required: true, minLength: 3, maxLength: 500, placeholder: "How many days of leave do we give?" });
  return h("form", {
    className: "ask",
    onsubmit: (e) => {
      e.preventDefault();
      answer.replaceChildren(h("p", { className: "hint" }, "Looking in the documents"));
      act(e.submitter, async () => {
        try {
          const r = await api("POST", "/ask", { question: question.value });
          answer.replaceChildren(h("p", { className: "answer" }, r.answer),
            ...r.sources.map((s) => h("details", {}, h("summary", {}, s.mark.slice(1, -1)), h("p", { className: "words" }, s.text))),
            r.demo ? h("p", { className: "hint" }, "Without an AI service you get the one sentence that fits best.") : "");
        } catch (error) {
          answer.replaceChildren(h("p", { className: "problem" }, error.message));
        }
      });
    },
  }, h("label", { htmlFor: "question" }, "Ask your documents"), h("div", { className: "row stay" }, question, h("button", { className: "main" }, "Ask")), answer);
}

async function documentDialog(d) {
  const { text } = await api("GET", `/documents/${d.id}`);
  const level = h("select", {
    id: "level", onchange: (e) => act(e.target, async () => { await api("PATCH", `/documents/${d.id}`, { level: e.target.value }); await showRecords("documents"); toast("Saved"); }),
  }, Object.entries(LEVELS).map(([k, v]) => h("option", { value: k }, v)));
  level.value = d.level;
  openDialog(d.name, true, h("div", { className: "scroll padded" },
    h("div", { className: "field" }, h("label", { htmlFor: "level" }, "Who may use it"), level),
    h("h3", {}, "What the agents read"),
    text.map((p) => h("div", { className: "passage" }, h("p", { className: "hint" }, p.mark.slice(1, -1).split(", ").pop()), h("p", { className: "words" }, p.text))),
    h("button", { className: "danger", onclick: (e) => sure(e.target, async () => { await api("DELETE", `/documents/${d.id}`); closeDialog(); await showRecords("documents"); }) }, "Delete")));
}

/* Hiring */

const CANDIDATE = { new: "New", interview: "Interview", hired: "Hired", rejected: "Rejected" };
const MET = { yes: "Yes", partly: "Partly", no: "Not found" };

async function hiringView() {
  const jobs = await api("GET", "/jobs");
  const chosen = jobs.find((j) => j.id === state.jobId) || jobs[0];
  const job = chosen && await api("GET", `/jobs/${chosen.id}`);
  const again = () => showRecords("hiring");
  const pick = h("select", { id: "job", onchange: (e) => { state.jobId = Number(e.target.value); again().catch((x) => toast(x.message)); } }, jobs.map((j) => h("option", { value: j.id }, j.title)));
  if (job) pick.value = job.id;
  const compare = job?.waiting > 0 && h("button", {
    className: "main",
    onclick: (e) => act(e.target, async () => {
      const { run_id } = await api("POST", `/jobs/${job.id}/screen`);
      state.runId = run_id;
      state.writing = false;
      await show("office");
    }),
  }, job.waiting === 1 ? "Compare 1 new CV" : `Compare ${job.waiting} new CVs`);
  return h("section", {},
    h("div", { className: "row spread" }, h("h2", {}, "Hiring"), h("button", { className: job ? "" : "main", onclick: () => jobDialog() }, "Add job")),
    h("p", { className: "intro" }, "The recruiter compares each CV with what the job needs and quotes the words that prove it. Names, contact details, age, gender, religion and family are hidden from the agents. You decide who gets an interview."),
    jobs.length > 1 && h("div", { className: "field short" }, h("label", { htmlFor: "job" }, "Job"), pick),
    !job && h("p", { className: "empty" }, "No jobs yet. Add one with what it needs, then add the CVs."),
    job && h("div", { className: "row spread" }, h("h3", {}, job.title), h("div", { className: "row" },
      h("button", { className: "plain", onclick: () => jobDialog(job) }, "Change job"),
      !state.overview.guest && filePicker("Add CVs", (files) => sendAll(files, `/jobs/${job.id}/upload`, again)), compare)),
    job && (job.people.length === 0 ? h("p", { className: "empty" }, "No CVs yet.") : h("div", { className: "leads block" }, job.people.map((c) => candidateCard(c, job)))));
}

function marksList(points, needs) {
  return h("ul", { className: "marks" }, points.map((p) => h("li", { className: p.met }, h("b", {}, `${MET[p.met]}: `), needs[p.number - 1] || "", p.met !== "no" && h("q", {}, p.quote))));
}

function marksView(candidate, points) {
  return h("div", { className: "mail" }, h("strong", {}, candidate?.name || "Deleted candidate"), marksList(points, candidate ? [...candidate.must, ...candidate.nice] : []));
}

function candidateCard(c, job) {
  const set = (status) => (e) => act(e.target, async () => { await api("PATCH", `/candidates/${c.id}`, { status }); await showRecords("hiring"); });
  return h("article", { className: "lead" },
    h("div", { className: "row spread" }, h("h3", {}, c.name || `Candidate ${c.id}`), c.score !== null && h("span", { className: `score ${c.score >= 60 ? "good" : ""}`, title: "Out of 100" }, c.score)),
    h("p", { className: "hint" }, [c.phone, c.email].filter(Boolean).join(", ")),
    c.warning && h("p", { className: "problem" }, c.warning),
    h("div", { className: "grow" }, c.points ? marksList(c.points, [...job.must, ...job.nice]) : h("p", { className: "hint" }, "Not compared yet.")),
    h("p", { className: `state ${c.status === "rejected" ? "rejected" : c.status === "new" ? "" : "approved"}` }, CANDIDATE[c.status]),
    h("div", { className: "row" },
      c.status === "new" && h("button", { className: "plain", onclick: set("interview") }, "Invite to interview"),
      c.status === "interview" && h("button", { className: "plain", onclick: set("hired") }, "Hire"),
      ["new", "interview"].includes(c.status) ? h("button", { className: "plain", onclick: set("rejected") }, "Reject") : h("button", { className: "plain", onclick: set("new") }, "Undo"),
      h("button", { className: "plain", onclick: () => cvDialog(c.id).catch((e) => toast(e.message)) }, "Read CV")));
}

async function cvDialog(id) {
  const c = await api("GET", `/candidates/${id}`);
  const name = h("input", { id: "cv-name", value: c.name, required: true, maxLength: 80 });
  openDialog(c.name || `Candidate ${id}`, true, h("div", { className: "scroll padded" },
    h("form", {
      onsubmit: (e) => {
        e.preventDefault();
        act(e.submitter, async () => { await api("PATCH", `/candidates/${id}`, { name: name.value }); closeDialog(); await showRecords("hiring"); });
      },
    }, h("label", { htmlFor: "cv-name" }, "Name"), h("div", { className: "row stay" }, name, h("button", {}, "Save"))),
    h("details", { open: true }, h("summary", {}, "The CV"), h("p", { className: "words" }, c.text)),
    h("details", {}, h("summary", {}, "What the agents see"), h("p", { className: "words" }, c.shown)),
    h("button", { className: "danger", onclick: (e) => sure(e.target, async () => { await api("DELETE", `/candidates/${id}`); closeDialog(); await showRecords("hiring"); }) }, "Delete this CV")));
}

function jobDialog(job) {
  const lines = (id, label, value, hint, props = {}) => h("div", { className: "field" }, h("label", { htmlFor: id }, label),
    h("textarea", { id, name: id, value: (value || []).join("\n"), ...props }), h("p", { className: "hint" }, hint));
  openDialog(job ? "Change job" : "Add job", true, h("form", {
    className: "scroll padded",
    onsubmit: (e) => {
      e.preventDefault();
      const f = e.target.elements;
      const split = (el) => el.value.split("\n").map((l) => l.trim()).filter(Boolean);
      act(e.submitter, async () => {
        const saved = await api(job ? "PUT" : "POST", job ? `/jobs/${job.id}` : "/jobs", { title: f.title.value, must: split(f.must), nice: split(f.nice), status: "open" });
        state.jobId = saved.id;
        closeDialog();
        await showRecords("hiring");
      });
    },
  }, input("title", "Job title", { required: true, minLength: 3, maxLength: 120, value: job?.title || "" }),
  lines("must", "What it needs", job?.must, "One on each line, for example: Two years of Python. These count double.", { required: true }),
  lines("nice", "Nice to have", job?.nice, "One on each line."),
  job && h("p", { className: "hint lift" }, "If you change what the job needs, the CVs have to be compared again."),
  h("div", { className: "row" }, h("button", { className: "main" }, "Save"),
    job && h("button", { type: "button", className: "danger", onclick: (e) => sure(e.target, async () => { await api("DELETE", `/jobs/${job.id}`); closeDialog(); await showRecords("hiring"); }) }, "Delete job and CVs"))));
}

/* Calls */

async function callsView() {
  const calls = await api("GET", "/calls");
  return h("section", {},
    h("div", { className: "row spread" }, h("h2", {}, "Calls"), h("a", { className: "button", href: "/call", target: "_blank" }, "Try a call")),
    h("p", { className: "intro" }, "Calls from your web page and from your own voice agent. Each one is also a ticket.", !state.overview.guest && " Open the phone line on the Company page, under Connections."),
    calls.length === 0 ? h("p", { className: "empty" }, "No calls yet.") : h("div", { className: "leads" }, calls.map((c) => h("article", { className: "lead" },
      h("h3", {}, c.person || "Unknown caller"),
      h("p", { className: "hint" }, [c.phone, c.email, new Date(`${c.created_at}Z`).toLocaleString("en-GB", { dateStyle: "medium", timeStyle: "short" })].filter(Boolean).join(", ")),
      h("p", { className: "grow" }, c.summary || "The caller said nothing."),
      h("details", {}, h("summary", {}, "Read the call"), c.lines.map((l) => h("p", { className: "said" }, h("b", {}, l.who === "agent" ? "Agent: " : "Caller: "), l.text))),
      h("p", { className: "state" }, c.status === "open" ? "Going on now" : c.source === "web" ? "From the web page" : "From your voice agent"),
      h("div", { className: "row" }, h("button", { className: "plain danger", onclick: (e) => sure(e.target, async () => { await api("DELETE", `/calls/${c.id}`); await showSupport("calls"); }) }, "Delete"))))));
}

/* Pull requests */

const PULL = { queued: "On its way to GitHub", open: "Open on GitHub", merged: "Merged", closed: "Closed without merging", failed: "Not opened", not_sent: "Not sent" };

function pullView(pull, task) {
  const sent = task.pulls.at(-1);
  const press = (path) => (e) => act(e.target, async () => { await api("POST", `/pulls/${sent.id}/${path}`); await refresh(); });
  return h("div", { className: "mail" }, h("strong", {}, pull.title), markdown(pull.body),
    pull.files.map((f) => h("details", { open: pull.files.length < 3 }, h("summary", {}, `${f.path}${f.content !== null ? " (new file)" : ""}`),
      f.content !== null ? h("pre", { className: "change" }, h("span", { className: "new" }, f.content))
        : f.edits.map((e) => h("pre", { className: "change" }, h("span", { className: "old" }, e.find), "\n", h("span", { className: "new" }, e.replace))))),
    !sent && h("p", { className: "hint" }, "Draft. It goes to a new branch after you approve it. The app has not run your whole project with this change."),
    sent && h("p", { className: `state ${sent.status === "failed" ? "rejected" : "approved"}` }, `${PULL[sent.status]}${sent.number ? `, number ${sent.number}` : ""}`),
    sent?.detail && h("p", { className: "hint" }, sent.detail),
    sent && h("div", { className: "row" },
      sent.url.startsWith("https://") && h("a", { className: "button", href: sent.url, target: "_blank", rel: "noopener" }, "See it on GitHub"),
      sent.status === "open" && h("button", { className: "plain", onclick: press("refresh") }, "Is it merged?"),
      sent.status === "failed" && h("button", { className: "plain", onclick: press("retry") }, "Try again")));
}
