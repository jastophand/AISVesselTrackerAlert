"""Tests the map picker's JavaScript with a stand-in for Leaflet and the page (needs node).

It checks the logic: coordinates parsing, form sync, adding/moving/removing corners.
It cannot show that real Leaflet draws it nicely; open the Zones page for that.
"""
import os
import shutil
import subprocess
import sys
import tempfile

import zonemap

if not shutil.which("node"):
    print("ZONEMAP SKIPPED (node not installed)")
    sys.exit(0)

HARNESS = r"""
const assert = require("assert");
class Group { constructor(){ this.layers = []; } addTo(){ return this; } clearLayers(){ this.layers = []; } }
class Layer {
  constructor(kind, args){ this.kind = kind; this.args = args; this.h = {}; }
  on(t, f){ this.h[t] = f; return this; }
  addTo(g){ g.layers.push(this); return this; }
  getLatLng(){ return this.ll; }
}
const groups = [];
let lastMap;
global.L = {
  map: () => (lastMap = { clicks: null, on(t, f){ if (t === "click") this.clicks = f; }, fitBounds(b){ this.bounds = b; }, setView(){} }),
  tileLayer: () => ({ addTo(){ return this; } }),
  control: { layers: () => ({ addTo(){} }) },
  layerGroup: () => { const g = new Group(); groups.push(g); return g; },
  divIcon: (o) => o,
  marker: (ll, o) => { const m = new Layer("marker", [ll, o]); m.ll = { lat: ll[0], lng: ll[1] }; return m; },
  circle: (ll, o) => new Layer("circle", [ll, o]),
  polygon: (p, o) => new Layer("polygon", [p, o]),
  polyline: (p, o) => new Layer("polyline", [p, o]),
  rectangle: (p, o) => new Layer("rectangle", [p, o]),
};
const names = ["ps_lat","ps_lon","ps_radius","ps_in_lat","ps_in_lon","pl_points","pl_in_lat","pl_in_lon","bb_s","bb_w","bb_n","bb_e"];
const fields = {};
for (const n of names) fields[n] = { value: "", h: {}, addEventListener(t, f){ this.h[t] = f; } };
const radios = ["none","ps","psin","pl","plin"].map(v => ({ value: v, checked: false, h: {}, addEventListener(t, f){ this.h[t] = f; } }));
const els = { map: { className: "", style: {} }, "zm-msg": { textContent: "" } };
for (const id of ["zm-undo","zm-clear-psin","zm-clear-plin"]) els[id] = { h: {}, addEventListener(t, f){ this.h[t] = f; } };
global.document = {
  getElementById: (id) => els[id] || null,
  querySelector: (sel) => fields[sel.match(/name="(\w+)"/)[1]],
  querySelectorAll: () => radios,
};
const zm = require(process.argv[2]);

// ---- pure helpers
const near = (a, b) => Math.abs(a - b) < 1e-9;
assert(near(zm.parseCoord("33.62", "lat"), 33.62));
assert(near(zm.parseCoord("33 37.2 N", "lat"), 33.62));
assert(near(zm.parseCoord("118 15.6 W", "lon"), -118.26));
assert(near(zm.parseCoord("-118.26", "lon"), -118.26));
assert(near(zm.parseCoord("118.26", "lon"), 118.26));
for (const bad of ["", "abc", "33 37.2 W", "33 61 N", "91", "1 2 3 4"]) assert.strictEqual(zm.parseCoord(bad, "lat"), null, bad);
assert.deepStrictEqual(zm.parsePoints("33.7, -118.2\n\n33.6, -118.1\n"), [[33.7, -118.2], [33.6, -118.1]]);
assert.strictEqual(zm.parsePoints("33.7 -118.2"), null);
assert.strictEqual(zm.parsePoints("33.7, abc"), null);
assert.deepStrictEqual(zm.parsePoints(""), []);
const sq = [[0, 0], [0, 10], [10, 10], [10, 0]];
assert.strictEqual(zm.insertIndex(sq, [5, 11]), 2, "belongs between corner 2 and 3");
assert.strictEqual(zm.insertIndex(sq, [5, -1]), 4, "belongs on the closing edge, appended at the end");
assert.strictEqual(zm.insertIndex([[0, 0]], [1, 1]), 1);
assert(near(zm.wrapLng(-181), 179) && near(zm.wrapLng(-118.2), -118.2) && near(zm.wrapLng(190), -170));

// ---- the map, wired to the form fields
const set = (o) => { for (const k in o) fields[k].value = o[k]; };
set({ ps_lat: "33.62000", ps_lon: "-118.26000", ps_radius: "1.5", ps_in_lat: "33.705", ps_in_lon: "-118.25",
      pl_points: "33.745, -118.30\n33.745, -118.13\n33.68, -118.13\n33.68, -118.30", pl_in_lat: "33.745", pl_in_lon: "-118.22",
      bb_s: "33.35", bb_w: "-118.65", bb_n: "33.85", bb_e: "-118.0" });
zm.init();
let [shapes, markers] = groups;
const count = (g, k) => g.layers.filter(l => l.kind === k).length;
assert.strictEqual(count(markers, "marker"), 9, "ps, 2 entrances, 2 box corners, 4 corners");
assert.strictEqual(markers.layers.filter(m => m.args[1].icon.html).map(m => m.args[1].icon.html).join(), "1,2,3,4");
for (const k of ["circle", "polygon", "rectangle"]) assert.strictEqual(count(shapes, k), 1, k);
assert.strictEqual(count(shapes, "polyline"), 2, "two entrance lines");
assert(near(shapes.layers.find(l => l.kind === "circle").args[1].radius, 1.5 * 1852));

// run it again so the groups and map handlers below belong to one fresh instance
groups.length = 0;
zm.init();
[shapes, markers] = groups;
const pick = (v) => { const r = radios.find(x => x.value === v); r.checked = true; r.h.change(); };
const click = (lat, lng) => lastMap.clicks({ latlng: { lat, lng } });
const mk = () => markers.layers.filter(l => l.kind === "marker");

// tool "none": clicking does nothing
const before = JSON.stringify(Object.values(fields).map(f => f.value));
click(33.5, -118.4);
assert.strictEqual(JSON.stringify(Object.values(fields).map(f => f.value)), before);

// set pilot station
pick("ps"); assert.strictEqual(els.map.className, "tool");
click(33.61234567, -118.27654321);
assert.strictEqual(fields.ps_lat.value, "33.61235"); assert.strictEqual(fields.ps_lon.value, "-118.27654");
assert(near(mk()[0].ll.lat, 33.61234567) || near(mk()[0].ll.lat, 33.61235), "marker follows");

// set entrances
pick("psin"); click(33.7, -118.3);
assert.strictEqual(fields.ps_in_lat.value, "33.70000");
pick("plin"); click(33.74, -118.2);
assert.strictEqual(fields.pl_in_lon.value, "-118.20000");

// drag the pilot station: fields follow live, shapes redraw
let ps = mk()[0];
ps.ll = { lat: 33.6, lng: -118.2 }; ps.h.drag();
assert.strictEqual(fields.ps_lat.value, "33.60000"); assert.strictEqual(fields.ps_lon.value, "-118.20000");
assert(near(shapes.layers.find(l => l.kind === "circle").args[0][0], 33.6));

// drag a port corner
const verts = () => mk().filter(m => m.args[1].icon.className === "zm-mk pl");
assert.strictEqual(verts().length, 4);
verts()[1].ll = { lat: 33.75, lng: -118.12 }; verts()[1].h.drag();
assert.strictEqual(fields.pl_points.value.split("\n")[1], "33.75000, -118.12000");

// add a corner on the east side: lands between corners 2 and 3
pick("pl"); click(33.71, -118.1);
let lines = fields.pl_points.value.split("\n");
assert.strictEqual(lines.length, 5); assert.strictEqual(lines[2], "33.71000, -118.10000", lines.join("|"));

// right-click removes a corner
verts()[2].h.contextmenu();
assert.strictEqual(fields.pl_points.value.split("\n").length, 4); assert.strictEqual(verts().length, 4);

// undo removes the last corner; entrances clear
els["zm-undo"].h.click();
assert.strictEqual(fields.pl_points.value.split("\n").length, 3);
els["zm-clear-psin"].h.click();
assert.strictEqual(fields.ps_in_lat.value, ""); assert.strictEqual(count(shapes, "polyline"), 1);

// unreadable text in the list: map refuses to overwrite it
fields.pl_points.value = "33.7 -118.2\nnonsense";
click(33.0, -118.0);
assert.strictEqual(fields.pl_points.value, "33.7 -118.2\nnonsense");
assert(els["zm-msg"].textContent.includes("can't read"));
els["zm-undo"].h.click();
assert.strictEqual(fields.pl_points.value, "33.7 -118.2\nnonsense");

// typing a bad latitude drops the marker instead of crashing; fixing it brings it back
fields.pl_points.value = "33.7, -118.2\n33.6, -118.1\n33.6, -118.3";
fields.ps_lat.value = "oops"; fields.ps_lat.h.change();
assert.strictEqual(mk().filter(m => m.args[1].icon.className === "zm-mk ps").length, 0);
fields.ps_lat.value = "33 37.2 N"; fields.ps_lat.h.change();
assert.strictEqual(mk().filter(m => m.args[1].icon.className === "zm-mk ps").length, 1);

// a click on a wrapped copy of the world is brought back to normal longitudes
pick("ps"); click(33.6, -118.26 + 360);
assert.strictEqual(fields.ps_lon.value, "-118.26000");
console.log("ZONEMAP OK");
"""

d = tempfile.mkdtemp()
lib = os.path.join(d, "zonemap_lib.js")
open(lib, "w").write(zonemap.JS)
h = os.path.join(d, "harness.js")
open(h, "w").write(HARNESS)
r = subprocess.run(["node", h, lib], capture_output=True, text=True)
print(r.stdout + r.stderr, end="")
sys.exit(r.returncode)
