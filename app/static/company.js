const COMPANY_TABS = {
  about: ["About", () => aboutView()], services: ["AI services", () => servicesView()], routines: ["Routines", () => routinesView()],
  connections: ["Connections", () => connectionsView()], results: ["Results", () => resultsView()],
};

async function showCompany(tab = state.companyTab || "about") {
  // Keys and connections belong to the owner, so a visitor of the demo does not get those tabs.
  const tabs = state.overview.guest ? ["about", "results"] : Object.keys(COMPANY_TABS);
  if (!tabs.includes(tab)) tab = "about";
  state.companyTab = tab;
  const body = await COMPANY_TABS[tab][1]();
  if (state.page !== "company" || state.companyTab !== tab) return;
  page.replaceChildren(h("div", { className: "content" }, h("h1", {}, "Company"), tabRow(tabs.map((t) => [t, COMPANY_TABS[t][0]]), tab, showCompany), body));
  showTab();
}

function tabRow(tabs, current, open) {
  return h("div", { className: "tabs", role: "tablist" }, tabs.map(([key, name]) => h("button", {
    role: "tab", "aria-selected": key === current ? "true" : "false", onclick: () => open(key).catch((e) => toast(e.message)),
  }, name)));
}
const showTab = () => page.querySelector('[aria-selected="true"]').scrollIntoView({ block: "nearest", inline: "center" });

/* About the company */

async function aboutView() {
  const memories = await api("GET", "/memories");
  const company = state.overview.company;
  const area = (name, label, hint) => h("div", { className: "field" },
    h("label", { htmlFor: name }, label), h("textarea", { id: name, name, value: company[name] }), h("p", { className: "hint" }, hint));
  const language = h("select", { id: "language", name: "language" }, ["English", "Bangla"].map((l) => h("option", { value: l }, l)));
  language.value = company.language;

  return h("div", { className: "columns" },
    h("section", {},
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
      h("p", { className: "intro" }, "Lessons from approved work, what reviewers asked for, and your notes on work you sent back or rejected."),
      memories.length === 0 && h("p", {}, "Nothing yet."),
      memories.map((m) => h("div", { className: "memory" }, h("p", {}, m.text),
        h("p", { className: "hint" }, m.from_owner ? `Your note to ${agentName(m.agent)}` : m.from_reviewer ? `Feedback ${agentName(m.agent)} got from a reviewer` : `Learned by ${agentName(m.agent)}`),
        h("button", {
          className: "plain danger",
          onclick: (e) => act(e.target, async () => { await api("DELETE", `/memories/${m.id}`); e.target.closest(".memory").remove(); }),
        }, "Forget")))));
}

/* Routines */

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const WHEN = { daily: "Every day", weekly: "Every week", monthly: "Every month", ticket: "When a ticket comes in", lead: "When someone fills in the contact form" };
const clock = (hour) => `${String(hour).padStart(2, "0")}:00`;

function whenText(r) {
  if (r.when === "daily") return `Every day at ${clock(r.hour)}`;
  if (r.when === "weekly") return `Every ${DAYS[r.weekday]} at ${clock(r.hour)}`;
  if (r.when === "monthly") return `Every month on day ${r.day} at ${clock(r.hour)}`;
  return WHEN[r.when];
}

const routineData = ({ name, goal, when, hour, weekday, day, active }) => ({ name, goal, when, hour, weekday, day, active });

async function routinesView() {
  const { timezone, routines } = await api("GET", "/routines");
  const flip = (r) => (e) => act(e.target, async () => {
    const on = e.target.checked;
    try {
      await api("PUT", `/routines/${r.id}`, { ...routineData(r), active: on });
      r.active = on;
      toast(`${r.name}: ${on ? "on" : "off"}`);
    } catch (error) {
      e.target.checked = !on;
      throw error;
    }
  });
  return h("section", {},
    h("div", { className: "row spread" }, h("h2", {}, "Work that starts by itself"), h("button", { className: "main", onclick: () => routineDialog() }, "Add routine")),
    h("p", { className: "intro" }, `The team starts these without you. Emails and replies still wait for your approval unless you switched that off. Times are for ${timezone.replace("_", " ")}.`),
    state.overview.demo && h("p", { className: "intro" }, "Routines wait until you add an AI service. Until then, Start now shows one with canned answers."),
    h("div", { className: "lines" }, routines.map((r) => h("div", { className: "line still" },
      h("div", { className: "switch" }, h("input", { type: "checkbox", id: `routine${r.id}`, checked: r.active, onchange: flip(r) }), h("label", { htmlFor: `routine${r.id}` }, r.name)),
      h("span", { className: "side row" },
        h("button", {
          className: "plain",
          onclick: (e) => act(e.target, async () => {
            const run = await api("POST", `/routines/${r.id}/start`);
            state.runId = run.id;
            state.writing = false;
            await show("office");
          }),
        }, "Start now"),
        h("button", { className: "plain", onclick: () => routineDialog(r) }, "Change")),
      h("span", { className: "hint" }, `${whenText(r)}. ${r.goal}`)))));
}

function routineDialog(r) {
  const pick = (id, options, value) => {
    const el = h("select", { id }, options.map(([k, v]) => h("option", { value: k }, v)));
    el.value = value;
    return el;
  };
  const numbers = (from, to, text = (n) => n) => Array.from({ length: to - from + 1 }, (_, i) => [from + i, text(from + i)]);
  const when = pick("when", Object.entries(WHEN), r?.when || "daily");
  const hour = pick("hour", numbers(0, 23, clock), r?.hour ?? 9);
  const weekday = pick("weekday", DAYS.map((d, n) => [n, d]), r?.weekday ?? 6);
  const date = pick("date", numbers(1, 28), r?.day ?? 1);
  const name = h("input", { id: "routine-name", required: true, minLength: 2, maxLength: 80, value: r?.name || "" });
  const goal = h("textarea", { id: "routine-goal", required: true, minLength: 10, maxLength: 2000, value: r?.goal || "" });
  const field = (label, el) => h("div", { className: "field" }, h("label", { htmlFor: el.id }, label), el);
  const [atHour, onWeekday, onDate] = [field("Time", hour), field("Day of the week", weekday), field("Day of the month", date)];
  const fit = () => {
    atHour.hidden = !["daily", "weekly", "monthly"].includes(when.value);
    onWeekday.hidden = when.value !== "weekly";
    onDate.hidden = when.value !== "monthly";
  };
  when.addEventListener("change", fit);
  fit();
  openDialog(r ? "Change routine" : "Add routine", true, h("form", {
    className: "scroll padded",
    onsubmit: (e) => {
      e.preventDefault();
      const data = { name: name.value, goal: goal.value, when: when.value, hour: Number(hour.value), weekday: Number(weekday.value), day: Number(date.value), active: r ? r.active : true };
      act(e.submitter, async () => { await api(r ? "PUT" : "POST", r ? `/routines/${r.id}` : "/routines", data); closeDialog(); await showCompany(); toast("Saved"); });
    },
  }, field("Name", name), field("What the team should do", goal), field("When", when), onWeekday, onDate, atHour,
  h("div", { className: "row" }, h("button", { className: "main" }, "Save"),
    r?.key.startsWith("own-") && h("button", { type: "button", className: "danger", onclick: (e) => sure(e.target, async () => { await api("DELETE", `/routines/${r.id}`); closeDialog(); await showCompany(); }) }, "Delete"))));
}

/* Connections */

async function connectionsView() {
  const { telegram, github, calls } = await api("GET", "/connections");
  return h("section", { className: "connections" }, telegramBox(telegram), githubBox(github), phoneBox(calls));
}

const box = (title, ...body) => h("div", { className: "connection" }, h("h2", {}, title), body.flat());
const secret = (name, label) => input(name, label, { type: "password", autocomplete: "off", required: true, minLength: 10 });
const steps = (...lines) => h("ol", {}, lines.map((l) => h("li", {}, l)));
const connectForm = (button, fields, save) => h("form", {
  onsubmit: (e) => { e.preventDefault(); act(e.submitter, () => save(Object.fromEntries(new FormData(e.target)))); },
}, fields, h("button", { className: "main" }, button));
const drop = (label, path) => h("button", { className: "plain danger", onclick: (e) => act(e.target, async () => { await api("DELETE", path); await showCompany(); }) }, label);

function telegramBox(t) {
  if (t.linked) {
    return box("Telegram", h("p", { className: "state approved" }, `Connected to @${t.bot}`),
      h("p", {}, "The bot writes to you when a file needs your decision. Answer with its buttons, or send /goal and what the company should do."), drop("Disconnect", "/telegram"));
  }
  if (t.code) {
    return box("Telegram", h("p", {}, "Send this code to ", h("a", { href: `https://t.me/${t.bot}`, target: "_blank", rel: "noopener" }, `@${t.bot}`), " on Telegram within 20 minutes."),
      h("p", { className: "code" }, t.code), h("div", { className: "row" }, h("button", { className: "main", onclick: (e) => act(e.target, () => showCompany()) }, "I sent it"), drop("Cancel", "/telegram")));
  }
  return box("Telegram", h("p", {}, "Get a message when something needs you, and approve it from your phone."),
    steps("Open @BotFather in Telegram and send /newbot.", "Choose a name. BotFather gives you a token.", "Paste the token here."),
    connectForm("Connect Telegram", secret("token", "Bot token"), async (data) => { await api("PUT", "/telegram", data); await showCompany(); }));
}

function githubBox(g) {
  if (g.repo) {
    return box("GitHub", h("p", { className: "state approved" }, `Connected to ${g.repo}`),
      h("p", {}, `The software engineer reads this code and proposes changes on a new branch. Nothing goes into ${g.branch} until you merge it on GitHub.`), drop("Disconnect", "/github"));
  }
  return box("GitHub", h("p", {}, "Let the software engineer read one repository and open pull requests in it. You merge them."),
    steps("On GitHub, open Settings, Developer settings, Fine-grained tokens.", "Choose only this one repository.", "Give read and write access to Contents and to Pull requests, and nothing else."),
    h("p", { className: "hint" }, "The files an agent reads are sent to your AI service. Do not connect code that may not leave your company."),
    connectForm("Connect GitHub", [input("repo", "Repository", { required: true, placeholder: "owner/name" }), secret("token", "Token")], async (data) => {
      const done = await api("PUT", "/github", data);
      await showCompany();
      toast(`Connected. ${done.files} files found.`);
    }));
}

function phoneBox(c) {
  const made = h("div", {});
  const line = h("input", {
    type: "checkbox", id: "line", checked: c.on,
    onchange: (e) => act(e.target, async () => { await api("PUT", "/phone", { on: e.target.checked }); toast(e.target.checked ? "The phone line is open" : "The phone line is closed"); }),
  });
  const make = (e) => act(e.target, async () => {
    const { key } = await api("POST", "/phone/key");
    made.replaceChildren(h("p", { className: "hint" }, "Copy it now. It is not shown again."), h("p", { className: "code long" }, key),
      h("p", { className: "hint" }, "The file docs/guide.md shows how a voice agent uses it."));
  });
  return box("Phone", h("p", {}, "People can talk to your call center agent on a web page. Every call becomes a ticket."),
    h("div", { className: "switch" }, line, h("label", { htmlFor: "line" }, "Open the line to everyone")),
    h("p", { className: "hint" }, "Callers hear only the company facts and the documents marked for customers. ", h("a", { href: "/call", target: "_blank" }, "Try a call")),
    h("h3", {}, "Your own voice agent"),
    h("p", {}, "A voice agent on a real phone number can look up answers here and hand in its calls."),
    h("div", { className: "row" }, h("button", { onclick: make }, c.has_key ? "Make a new key" : "Make a key"), c.has_key && drop("Delete the key", "/phone/key")), made);
}

/* Results */

const dollars = (n) => (n > 0 && n < 0.01 ? "less than $0.01" : `$${n.toFixed(2)}`);
const amount = (n, one, many) => `${n.toLocaleString("en")} ${n === 1 ? one : many}`;

async function resultsView() {
  const days = state.resultDays || 30;
  const r = await api("GET", `/results?days=${days}`);
  const choose = h("select", { id: "days", onchange: (e) => { state.resultDays = Number(e.target.value); showCompany().catch((x) => toast(x.message)); } },
    [[7, "Last 7 days"], [30, "Last 30 days"], [365, "Last year"]].map(([v, t]) => h("option", { value: v }, t)));
  choose.value = days;
  const head = h("div", { className: "row spread" }, h("h2", {}, "How the team does"), h("div", { className: "short" }, h("label", { htmlFor: "days", className: "quiet" }, "Period"), choose));
  if (!r.files && !r.calls) return h("section", {}, head, h("p", { className: "empty" }, "No work in this period yet."));
  const priced = r.services.some((s) => s.cost > 0);
  return h("section", {}, head,
    h("div", { className: "month" },
      r.first_time !== null && h("p", {}, h("b", {}, `${r.first_time}% of the work was right the first time.`), ` First versions scored ${r.first_score} out of 10 on average. Reviewers sent work back ${amount(r.sent_back, "time", "times")}.`),
      h("p", {}, `${r.goals_finished} of ${amount(r.goals, "goal", "goals")} finished${r.started_alone ? `, ${r.started_alone} started without you` : ""}. ${r.files_approved} of ${amount(r.files, "file", "files")} approved.`),
      h("p", {}, r.calls ? `${amount(r.calls, "question", "questions")} to AI services, ${r.tokens.toLocaleString("en")} tokens${priced ? `, ${dollars(r.cost)}` : ""}.` : "No AI service was used."),
      r.calls > 0 && !priced && h("p", { className: "hint" }, "To see the cost, enter the price of your model under AI services.")),
    r.services.length > 0 && h("div", { className: "block" }, h("h3", {}, "AI services"), h("div", { className: "lines" }, r.services.map((s) => h("div", { className: "line" },
      h("strong", {}, s.name), h("span", { className: "side" }, s.cost ? dollars(s.cost) : `${s.tokens.toLocaleString("en")} tokens`),
      h("span", { className: "hint" }, `${amount(s.calls, "question", "questions")}, ${s.failed} without a usable answer`))))),
    h("h3", {}, "Agents"),
    h("div", { className: "lines" }, r.agents.map(resultLine)));
}

function resultLine(a) {
  const exam = state.overview.exams[a.agent];
  const facts = [
    a.files > 0 && amount(a.files, "file", "files"),
    a.first_time !== null && `${a.first_time}% right the first time`,
    a.sent_back > 0 && `sent back ${amount(a.sent_back, "time", "times")}`,
    a.owner_changes > 0 && `changed by you ${amount(a.owner_changes, "time", "times")}`,
    a.calls > 0 && `${amount(a.calls, "question", "questions")} with ${a.tokens.toLocaleString("en")} tokens${a.cost ? ` for ${dollars(a.cost)}` : ""}`,
    exam && (exam.passed ? "passed its test" : "failed its test"),
  ].filter(Boolean).join(", ");
  return h("div", { className: "line" }, h("div", { className: "pair" }, faceOf(a.agent), h("strong", {}, a.name)),
    h("span", { className: "side" }, a.first_score !== null ? `${a.first_score} / 10` : ""), h("span", { className: "hint" }, facts));
}
