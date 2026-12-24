// Draws a small person for every agent. The same agent always gets the same face.
const SKIN = ["#f0c9a0", "#d9a273", "#b97f52", "#8f5c3a"];
const HAIR = ["#1d1a1c", "#33241d", "#4a3024", "#6b6a70"];
const SHIRTS = {
  management: "#2c3e64", hr: "#c25b7a", finance: "#2f7d5b", audit: "#6b6f2a", sales: "#d0662b", marketing: "#b0408f",
  support: "#2b86a8", operations: "#8a5a2c", quality: "#4f7f2f", supply: "#a8482f", it: "#3a64b8", product: "#7357a8",
  legal: "#4c5663", facilities: "#c08a1e",
};
const HAIRCUTS = [
  "M10 17c-1-9 4-13 10-13s11 4 10 13c-2-5-4-7-10-7s-8 2-10 7z",
  "M9 27c-3-15 2-23 11-23s14 8 11 23l-3-1c1-9 0-14-8-14s-9 5-8 14z",
  "M10 16c0-8 4-12 11-12 6 0 10 4 9 11-4 0-9-1-12-4-2 3-5 4-8 5z",
  "M9 18C7 7 14 3 20 3s13 4 11 15c-2-4-3-6-5-8-5 2-10 2-12 0-2 2-4 4-5 8z",
];

function svg(tag, attributes, ...children) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attributes)) el.setAttribute(key, value);
  el.append(...children.filter(Boolean));
  return el;
}

function face(key, department) {
  let n = 7;
  for (const letter of key) n = (n * 31 + letter.charCodeAt(0)) % 99991;
  const skin = SKIN[n % 4];
  const hair = HAIR[(n >> 2) % 4];
  const scarf = n % 7 === 3;
  const shirt = SHIRTS[department] || "#4c5663";
  const line = { stroke: "#1b1b22", "stroke-width": 1.2, fill: "none", "stroke-linecap": "round" };
  return svg("svg", { viewBox: "0 0 40 40", class: "face", "aria-hidden": "true" },
    scarf && svg("path", { d: "M8 36C4 14 11 3 20 3s16 11 12 33z", fill: hair }),
    svg("path", { d: "M3 41c1-9 8-12 17-12s16 3 17 12z", fill: shirt }),
    svg("path", { d: "M16 24h8v6c0 3-8 3-8 0z", fill: skin }),
    svg("ellipse", { cx: 20, cy: 18, rx: 8.6, ry: 9.8, fill: skin }),
    !scarf && svg("path", { d: HAIRCUTS[(n >> 4) % 4], fill: hair }),
    svg("circle", { cx: 16.8, cy: 18.4, r: 1.1, fill: "#1b1b22" }),
    svg("circle", { cx: 23.2, cy: 18.4, r: 1.1, fill: "#1b1b22" }),
    svg("path", { d: "M17 22.6c2 1.7 4 1.7 6 0", ...line }),
    n % 5 === 0 && svg("path", { d: "M13.4 18.4a3.3 3.3 0 1 0 6.6 0a3.3 3.3 0 1 0-6.6 0m6.6 0a3.3 3.3 0 1 0 6.6 0a3.3 3.3 0 1 0-6.6 0", ...line, "stroke-width": 0.9 }),
    department === "management" && svg("path", { d: "M20 30l-2 3 2 8 2-8z", fill: "#d8442f" }),
  );
}

const ICONS = {
  office: "M4 21V5l8-3 8 3v16M2 21h20M9 21v-4h6v4M8 8h2M14 8h2M8 12h2M14 12h2",
  leads: "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM2 21c0-5 3-7 7-7s7 2 7 7M17 4a4 4 0 0 1 0 7M18 14c3 .6 4 3 4 7",
  support: "M4 12a8 8 0 0 1 16 0M3 12h3v6H4a1 1 0 0 1-1-1zM18 12h3v5a1 1 0 0 1-1 1h-2zM20 18c0 2-2 3-5 3",
  records: "M5 3h11l3 3v15H5zM9 9h6M9 13h6M9 17h4",
  company: "M4 6h10M18 6h2M4 12h2M10 12h10M4 18h8M16 18h4M16 4v4M8 10v4M14 16v4",
};

function icon(name) {
  return svg("svg", { viewBox: "0 0 24 24", class: "icon", "aria-hidden": "true" },
    svg("path", { d: ICONS[name], fill: "none", stroke: "currentColor", "stroke-width": 1.8, "stroke-linecap": "round", "stroke-linejoin": "round" }));
}
