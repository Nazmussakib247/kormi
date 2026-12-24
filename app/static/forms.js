const message = document.getElementById("message");

async function post(url, form) {
  const button = form.querySelector("button");
  button.disabled = true;
  message.textContent = "";
  try {
    const response = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(Object.fromEntries(new FormData(form))),
    });
    if (response.ok) return true;
    const data = await response.json().catch(() => ({}));
    message.textContent = typeof data.detail === "string" ? data.detail : "Check the form and try again.";
  } catch {
    message.textContent = "The server could not be reached. Try again in a moment.";
  } finally {
    button.disabled = false;
  }
  return false;
}

const login = document.getElementById("login");
if (login) {
  login.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (await post("/api/login", login)) location.href = "/";
  });
  fetch("/api/public").then((r) => r.json()).then((company) => { document.getElementById("visit").hidden = !company.demo; }).catch(() => {});
  document.getElementById("demo").addEventListener("click", async (event) => {
    event.target.disabled = true;
    const response = await fetch("/api/demo", { method: "POST" }).catch(() => null);
    if (response?.ok) location.href = "/";
    else {
      message.textContent = "The demo could not start. Try again in a minute.";
      event.target.disabled = false;
    }
  });
}

const contact = document.getElementById("contact");
if (contact) {
  fetch("/api/public").then((r) => r.json()).then((company) => {
    document.getElementById("company").textContent = `Write to ${company.name}`;
    document.getElementById("services").textContent = company.services;
  }).catch(() => {});
  contact.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (await post("/api/contact", contact)) {
      const thanks = document.createElement("p");
      thanks.textContent = "Message sent. We will answer by email.";
      contact.replaceWith(thanks);
    }
  });
}
