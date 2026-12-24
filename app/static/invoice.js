const bill = document.getElementById("bill");
const taka = (value) => Number(value).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const day = (value) => new Date(`${value}T00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });

function add(parent, tag, text, className) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (className) el.className = className;
  parent.append(el);
  return el;
}

async function load() {
  const response = await fetch(`/api/invoices/${location.pathname.split("/").pop()}`);
  if (!response.ok) {
    add(bill, "p", "This invoice was not found.");
    return;
  }
  const i = await response.json();
  document.title = `${i.number} ${i.customer}`;
  const button = add(bill, "button", "Print or save as PDF", "main no-print");
  button.addEventListener("click", () => print());
  add(bill, "h1", i.from);
  add(bill, "h2", `Invoice ${i.number}`);
  if (i.status === "cancelled") add(bill, "p", "Cancelled", "minus");
  add(bill, "p", `To: ${i.customer}${i.email ? `, ${i.email}` : ""}`);
  add(bill, "p", `Date: ${day(i.day)}. Please pay by ${day(i.due)}.`);
  const table = add(bill, "table");
  const head = add(add(table, "thead"), "tr");
  for (const title of ["Item", "Quantity", "Price each", "Amount"]) add(head, "th", title);
  const body = add(table, "tbody");
  for (const line of i.lines) {
    const row = add(body, "tr");
    for (const cell of [line.name, Number(line.quantity), taka(line.price), taka(line.quantity * line.price)]) add(row, "td", cell);
  }
  for (const [label, value] of [["Total", i.total], ...(i.paid ? [["Paid", i.paid], ["Still due", i.total - i.paid]] : [])]) {
    const row = add(body, "tr", undefined, "sum-row");
    for (const cell of [label, "", "", `${taka(value)} taka`]) add(row, "td", cell);
  }
  if (i.note) add(bill, "p", i.note);
}

load();
