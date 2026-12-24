const at = (id) => document.getElementById(id);
const Listener = window.SpeechRecognition || window.webkitSpeechRecognition;
const CODES = { English: "en-US", Bangla: "bn-BD" };
let key = "";
let code = "en-US";
let ear = null;
let busy = false;
let over = false;

async function ask(path, data) {
  const response = await fetch(`/api/call${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data || {}) });
  const answer = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof answer.detail === "string" ? answer.detail : "The line is bad. Try again.");
  return answer;
}

function line(who, text) {
  const p = document.createElement("p");
  p.className = `said ${who}`;
  p.textContent = text;
  at("talk").append(p);
  at("talk").scrollTop = at("talk").scrollHeight;
  return p;
}

function speak(text) {
  if (!("speechSynthesis" in window)) return;
  speechSynthesis.cancel();
  const voice = speechSynthesis.getVoices().find((v) => v.lang.replace("_", "-").startsWith(code.slice(0, 2)));
  // Without a Bangla voice on the phone, an English voice would only read noise.
  if (!voice && code !== "en-US") return;
  const words = new SpeechSynthesisUtterance(text);
  words.lang = code;
  if (voice) words.voice = voice;
  speechSynthesis.speak(words);
}

function answer(text) {
  line("agent", text);
  speak(text);
}

async function say(text) {
  if (busy || over || !text.trim()) return;
  line("caller", text.trim());
  at("message").textContent = "";
  busy = at("mic").disabled = true;
  at("mic").textContent = "One moment";
  try {
    const { reply, finished } = await ask(`/${key}/say`, { text: text.trim().slice(0, 600) });
    answer(reply);
    if (finished) hangUp();
  } catch (error) {
    at("message").textContent = error.message;
  }
  busy = at("mic").disabled = false;
  at("mic").textContent = "Press and speak";
}

function hangUp() {
  over = true;
  ear?.abort();
  for (const id of ["mic", "typed", "end"]) at(id).hidden = true;
  at("ended").hidden = false;
}

function listen() {
  if (ear) return ear.stop();
  if ("speechSynthesis" in window) speechSynthesis.cancel();
  const heard = line("caller", "");
  let text = "";
  ear = new Listener();
  ear.lang = code;
  ear.interimResults = true;
  ear.onresult = (e) => {
    text = [...e.results].map((r) => r[0].transcript).join("");
    heard.textContent = text;
  };
  ear.onerror = (e) => {
    const words = {
      "not-allowed": "The microphone is blocked. Allow it in your browser, or type.", "service-not-allowed": "The microphone is blocked. Allow it in your browser, or type.",
      "no-speech": "I heard nothing. Try again, or type.", aborted: "",
    };
    at("message").textContent = words[e.error] ?? "Speaking does not work here. Please type.";
  };
  ear.onend = () => {
    ear = null;
    heard.remove();
    at("mic").classList.remove("on");
    at("mic").textContent = "Press and speak";
    say(text);
  };
  at("message").textContent = "";
  at("mic").textContent = "Listening. Press when you are done";
  at("mic").classList.add("on");
  ear.start();
}

fetch("/api/public").then((r) => r.json()).then((company) => {
  at("company").textContent = `Call ${company.name}`;
  at(company.calls ? "before" : "closed").hidden = false;
  at("how").textContent = `${Listener ? "You can speak or type. Your browser turns your voice into text, and Chrome uses Google for that." : "This browser cannot turn speech into text, so you type. Chrome can."} The text of the call is saved.`;
}).catch(() => { at("message").textContent = "The server could not be reached."; });

at("start").addEventListener("click", async (event) => {
  event.target.disabled = true;
  at("message").textContent = "";
  try {
    const language = at("language").value;
    const call = await ask("", { language });
    key = call.key;
    code = CODES[language];
    at("before").hidden = true;
    at("during").hidden = false;
    at("mic").hidden = !Listener;
    answer(call.reply);
  } catch (error) {
    at("message").textContent = error.message;
    event.target.disabled = false;
  }
});
at("mic").addEventListener("click", listen);
at("typed").addEventListener("submit", (event) => {
  event.preventDefault();
  if (busy) return;
  const text = at("text").value;
  at("text").value = "";
  say(text);
});
at("end").addEventListener("click", async (event) => {
  event.target.disabled = true;
  try {
    const { reply } = await ask(`/${key}/end`);
    answer(reply);
    hangUp();
  } catch (error) {
    at("message").textContent = error.message;
    event.target.disabled = false;
  }
});
