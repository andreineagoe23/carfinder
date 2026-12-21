// Shortlist: star cars, add notes, and share the list (link or WhatsApp) with whoever goes
// to see them. Stored in this browser; a shared link carries the cars inside the URL itself.

import { placeLine, specsLine } from "./cards.js";
import { FLAGS, el, euro, store } from "./dom.js";

const KEY = "shortlist";

export const shortlist = {
  items() {
    return store.get(KEY, []);
  },
  has(key) {
    return this.items().some((item) => item.key === key);
  },
  toggle(listing) {
    const items = this.items();
    const key = keyOf(listing);
    const next = items.some((i) => i.key === key)
      ? items.filter((i) => i.key !== key)
      : [...items, { key, listing: slim(listing), note: "", added_at: new Date().toISOString() }];
    store.set(KEY, next);
    return next;
  },
  setNote(key, note) {
    store.set(KEY, this.items().map((i) => (i.key === key ? { ...i, note } : i)));
  },
  remove(key) {
    store.set(KEY, this.items().filter((i) => i.key !== key));
  },
};

export function keyOf(listing) {
  return `${listing.source}:${listing.source_id}`;
}

// What a shortlisted car keeps: enough to show a card without the original search.
function slim(l) {
  const keep = [
    "source", "source_id", "country", "url", "title", "model", "price_eur", "listed_price", "listed_currency",
    "old_price_eur", "negotiable", "price_label", "mileage_km", "year", "first_registration", "fuel", "gearbox",
    "power_hp", "zip", "city", "distance_km", "seller_type", "seller_name", "images", "flags", "score", "score_parts",
    "summary", "vin", "registered",
  ];
  return Object.fromEntries(keep.filter((k) => l[k] != null).map((k) => [k, l[k]]));
}

// ---------- sharing

const SHORT = {
  source: "s", source_id: "id", country: "co", url: "u", title: "t", model: "m", price_eur: "p",
  mileage_km: "k", year: "y", first_registration: "r", fuel: "f", gearbox: "g", power_hp: "h",
  zip: "z", city: "c", seller_type: "st", images: "i", note: "n", vin: "v",
};
const LONG = Object.fromEntries(Object.entries(SHORT).map(([k, v]) => [v, k]));

async function pipe(bytes, stream) {
  const body = new Blob([bytes]).stream().pipeThrough(stream);
  return new Uint8Array(await new Response(body).arrayBuffer());
}

function toBase64Url(bytes) {
  let binary = "";
  for (const b of bytes) binary += String.fromCharCode(b);
  return btoa(binary).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
}

function fromBase64Url(text) {
  const binary = atob(text.replaceAll("-", "+").replaceAll("_", "/"));
  return Uint8Array.from(binary, (c) => c.charCodeAt(0));
}

export async function shareLink(items) {
  const compact = items.map(({ listing, note }) => {
    const out = {};
    for (const [long, short] of Object.entries(SHORT)) {
      const value = long === "note" ? note : long === "images" ? listing.images?.slice(0, 1) : listing[long];
      if (value != null && value !== "" && !(Array.isArray(value) && !value.length)) out[short] = value;
    }
    return out;
  });
  const packed = await pipe(new TextEncoder().encode(JSON.stringify(compact)), new CompressionStream("deflate-raw"));
  return `${location.origin}${location.pathname}#list=${toBase64Url(packed)}`;
}

export async function readShared(encoded) {
  const bytes = await pipe(fromBase64Url(encoded), new DecompressionStream("deflate-raw"));
  const compact = JSON.parse(new TextDecoder().decode(bytes));
  return compact.map((entry) => {
    const listing = {};
    let note = "";
    for (const [short, value] of Object.entries(entry)) {
      if (LONG[short] === "note") note = String(value);
      else if (LONG[short]) listing[LONG[short]] = value;
    }
    return { key: keyOf(listing), listing, note };
  });
}

export function whatsappText(items, link) {
  const lines = [`🚗 Cars to look at (${items.length})`, ""];
  items.forEach(({ listing: l, note }, i) => {
    lines.push(`${i + 1}. ${l.title} — ${euro.format(l.price_eur)}`);
    lines.push(`   ${specsLine(l)}`);
    const place = placeLine(l);
    if (place) lines.push(`   📍 ${FLAGS[l.country || "DE"]} ${place}`);
    if (note) lines.push(`   📝 ${note}`);
    lines.push(`   ${l.url}`, "");
  });
  if (link) lines.push(`All of them with photos and a viewing checklist: ${link}`);
  return lines.join("\n");
}

// ---------- viewing checklists (one per country the shortlisted cars are in)

const CHECKLISTS = {
  DE: {
    title: "Viewing checklist — Germany",
    intro: "General tips for buying a used car in Germany — not legal advice.",
    groups: [
      [
        "Before you go",
        [
          "Call and ask: is it still available (noch verfügbar?), accident-free (unfallfrei?), how many owners (Vorbesitzer), when is the next TÜV (HU)?",
          "Ask for the VIN (FIN) and run a vehicle history check on it.",
          "Never pay a deposit for a car you haven't seen.",
        ],
      ],
      [
        "Papers",
        [
          "Both registration papers: Zulassungsbescheinigung Teil I and Teil II (the “Fahrzeugbrief”). No Teil II, no deal.",
          "The seller's name on Teil II matches their ID card.",
          "The VIN on the papers matches the car (windscreen corner and door pillar).",
          "Service book (Serviceheft / Scheckheft) and invoices; latest TÜV report. Does the mileage add up across them?",
          "Ask for the COC (certificate of conformity) — it makes registration in Romania (RAR) easier.",
        ],
      ],
      ["The car", null],
      [
        "Buying",
        [
          "Written contract (Kaufvertrag) — the ADAC template is standard. Write in the km, “unfallfrei” if the seller confirms it, and the handover date and time.",
          "Pay by bank transfer at handover or at the seller's bank; avoid carrying large cash.",
          "To drive it to Romania: export plates (Ausfuhrkennzeichen, with insurance) from the local registration office — bring both registration papers, the contract and your ID.",
        ],
      ],
    ],
  },
  RO: {
    title: "Viewing checklist — Romania",
    intro: "General tips for buying a used car in Romania — not legal advice.",
    groups: [
      [
        "Before you go",
        [
          "Call and ask: is it still available, is it registered in Romania (înmatriculată în RO?), how many owners, accident-free (neaccidentată?), when does the ITP run out?",
          "Ask for the VIN (seria de șasiu) and check the car's history: RAR's online checks show the km recorded at each ITP; a paid history report (e.g. RAR Auto-Pass) adds more.",
          "If it was bought on leasing or credit, make sure it's paid off: ask the seller, or look it up in the movable-assets register (AEGRM).",
          "Never pay an advance (avans) for a car you haven't seen.",
        ],
      ],
      [
        "Papers",
        [
          "Registered car: the registration certificate (talon / certificat de înmatriculare) and the vehicle identity card (CIV), in the seller's name — it matches their ID.",
          "Not registered yet (an import): the foreign papers, the CIV issued by RAR (or the COC to get one) and proof of where it was bought. Registering it is on you — budget for it.",
          "The VIN on the papers matches the car (windscreen corner and door pillar).",
          "Service book and invoices; the ITP sticker and report. Does the mileage add up?",
          "A dealer (firmă) gives an invoice (factură) and a warranty certificate; get both.",
        ],
      ],
      ["The car", null],
      [
        "Buying",
        [
          "Sales contract (contract de vânzare-cumpărare), three copies: seller, buyer, tax office. Write in the km and the handover date.",
          "The seller gets a tax certificate (certificat fiscal) from their local tax office; you then declare the car at yours and transfer the registration at the registration office (DRPCIV) — both have deadlines, so do them in the first weeks.",
          "Take out RCA insurance before you drive it away; pay by bank transfer rather than large cash.",
        ],
      ],
    ],
  },
};

const THE_CAR = [
  "Rust: wheel arches, sills, door bottoms, boot floor.",
  "Accident signs: paint colour differences, uneven panel gaps, overspray on rubber seals.",
  "Tyres: even wear and enough tread; note the brake discs.",
  "Start it cold: no smoke, no rattles, all warning lights go out.",
  "Test drive: smooth gear changes, brakes pull straight, no steering pull, air conditioning cold.",
];

/** Checklists for the countries the cars are in (Germany if none is known). */
export function checklist(countries = ["DE"]) {
  const wanted = Object.keys(CHECKLISTS).filter((c) => countries.includes(c));
  return (wanted.length ? wanted : ["DE"]).map((country) => {
    const { title, intro, groups } = CHECKLISTS[country];
    return el(
      "section",
      { class: "card checklist" },
      el("h2", {}, `${FLAGS[country]} ${title}`),
      el("p", { class: "muted small" }, intro),
      groups.map(([heading, items]) =>
        el(
          "div",
          { class: "check-group" },
          el("h3", {}, heading),
          el("ul", {}, (items || THE_CAR).map((text) => el("li", {}, el("label", {}, el("input", { type: "checkbox" }), " ", text)))),
        ),
      ),
    );
  });
}
