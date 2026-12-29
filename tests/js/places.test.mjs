import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { inGermany, resolveZip } from "../../site/js/places.js";

const cities = JSON.parse(readFileSync(new URL("../../site/data/de_cities.json", import.meta.url)));

test("a city or a zip gives a zip", () => {
  for (const [typed, zip] of [
    ["93339", "93339"],
    [" 80331 ", "80331"],
    ["München", "80331"],
    ["munchen", "80331"],
    ["Muenchen", "80331"],
    ["Munich", "80331"],
    ["köln", "50667"],
    ["Frankfurt", "60311"], // am Main, the bigger one
    ["Frankfurt (Oder)", "15230"],
    ["Halle", "06108"],
    ["Hamm", "59065"], // not Hamburg
  ]) {
    assert.equal(resolveZip(typed, cities), zip, typed);
  }
});

test("anything else is not a place", () => {
  for (const typed of ["", "  ", "Mün", "1234", "123456", "Atlantis"]) assert.equal(resolveZip(typed, cities), null, typed);
});

test("every city has a unique zip and coordinates in Germany", () => {
  assert.equal(new Set(cities.map((c) => c.zip)).size, cities.length);
  for (const c of cities) {
    assert.match(c.zip, /^\d{5}$/);
    assert.ok(inGermany(c.ll), c.name);
    assert.equal(resolveZip(c.name, cities), c.zip);
  }
});

test("mixed-up coordinates from the zip lookup are rejected", () => {
  assert.ok(!inGermany("05315,50.9384")); // what the service answers for 50667 Köln
  assert.ok(!inGermany("undefined,undefined"));
});
