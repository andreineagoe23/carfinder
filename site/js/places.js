// German search location: a city from data/de_cities.json or any 5-digit zip.
import { slugify } from "./links.js";

const ALIASES = { munich: "munchen", cologne: "koln", nuremberg: "nurnberg" };

const key = (text) => {
  const plain = slugify(text, " ");
  return ALIASES[plain] || plain;
};
// "Muenchen" for "München": how people type umlauts without a German keyboard.
const spelledOut = (name) =>
  slugify(name.toLowerCase().replace(/ä/g, "ae").replace(/ö/g, "oe").replace(/ü/g, "ue"), " ");

/** Zip for what was typed: a zip as is, a city's central zip, or null if it's neither. */
export function resolveZip(text, cities) {
  const typed = text.trim();
  if (/^\d{5}$/.test(typed)) return typed;
  const wanted = key(typed);
  if (!wanted) return null;
  const names = (c) => [slugify(c.name, " "), spelledOut(c.name)];
  const city =
    cities.find((c) => names(c).includes(wanted)) ||
    // "Frankfurt" is Frankfurt am Main, "Halle" is Halle (Saale): the list has the biggest first.
    cities.find((c) => names(c).some((n) => n.startsWith(`${wanted} `)));
  return city ? city.zip : null;
}

/** "48.1,11.6" that really lies in Germany; the zip lookup service mixes up some of its columns. */
export function inGermany(latLng) {
  const [lat, lng] = String(latLng).split(",").map(Number);
  return lat > 47 && lat < 55.2 && lng > 5.5 && lng < 15.5;
}
