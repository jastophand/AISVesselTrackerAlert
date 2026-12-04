"""Map picker for the Zones page.

The map only fills in the form fields that were already there (and reads them
back), so saving and validation stay exactly as they were. Leaflet is loaded
by the visitor's browser from unpkg at page load; if that fails, the fields
still work.
"""

LEAFLET_CSS = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"
LEAFLET_JS = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"

HEAD = f"""<link rel="stylesheet" href="{LEAFLET_CSS}">
<style>
#map{{height:520px;border:1px solid var(--line);border-radius:8px;margin:8px 0;background:var(--card)}}
#map.tool .leaflet-grab,#map.tool .leaflet-interactive{{cursor:crosshair}}
.tools{{display:flex;flex-wrap:wrap;gap:4px 14px;align-items:center;margin:8px 0}}
.tools label{{display:inline-block;margin:0;font-weight:400}}
.tools button{{padding:4px 9px;font-size:13px}}
.zm-mk{{border:2px solid #fff;border-radius:50%;box-shadow:0 0 4px rgba(0,0,0,.75);color:#fff;
font:700 11px/16px system-ui,sans-serif;text-align:center}}
.zm-mk.ps{{background:#d6336c}}.zm-mk.in{{background:#f08c00}}.zm-mk.pl{{background:#0b5cab}}
.zm-mk.bb{{background:#2f9e44;border-radius:3px}}
.legend span{{display:inline-block;width:11px;height:11px;border-radius:50%;margin:0 4px 0 12px;vertical-align:-1px}}
</style>"""

BLOCK = """<div class="tools" role="radiogroup" aria-label="Map tool">
<label><input type="radio" name="maptool" value="none" checked> Move around</label>
<label><input type="radio" name="maptool" value="ps"> Set pilot station</label>
<label><input type="radio" name="maptool" value="psin"> Set pilot-station entrance</label>
<label><input type="radio" name="maptool" value="pl"> Add port-limit corner</label>
<label><input type="radio" name="maptool" value="plin"> Set port entrance</label>
</div>
<div class="tools">
<button type="button" id="zm-undo">Remove last corner</button>
<button type="button" id="zm-clear-psin">Clear pilot entrance</button>
<button type="button" id="zm-clear-plin">Clear port entrance</button>
</div>
<div id="map"></div>
<p class="muted legend" id="zm-legend"><span style="background:#d6336c"></span>pilot station
<span style="background:#f08c00"></span>entrance (inbound check)
<span style="background:#0b5cab"></span>port-limit corner
<span style="background:#2f9e44;border-radius:3px"></span>AIS area box corner</p>
<p class="muted">Pick a tool, then click the map. Drag any dot to move it; right-click a port-limit corner to remove it.
The map fills in the fields below, so nothing is stored until you press <b>Save zones</b>.
Map tiles load in your browser from OpenStreetMap, Esri and OpenSeaMap. The sea-mark overlay is a guide, not a chart for navigation.</p>
<p class="err" id="zm-msg"></p>"""

JS = r"""
var LEAFLET_JS = "__LEAFLET_JS__";

function parseCoord(text, kind) {
  var s = String(text == null ? "" : text).trim().toUpperCase();
  if (!s) return null;
  var hemi = s.match(/[NSEW]/g) || [];
  var nums = s.match(/\d+(?:\.\d+)?/g) || [];
  if (!nums.length || nums.length > 3 || hemi.length > 1) return null;
  if (hemi.length && (kind === "lat" ? "NS" : "EW").indexOf(hemi[0]) < 0) return null;
  var val = 0;
  for (var i = 0; i < nums.length; i++) {
    if (i > 0 && parseFloat(nums[i]) >= 60) return null;
    val += parseFloat(nums[i]) / Math.pow(60, i);
  }
  if (s.charAt(0) === "-" || (hemi.length && "SW".indexOf(hemi[0]) >= 0)) val = -val;
  if (Math.abs(val) > (kind === "lat" ? 90 : 180)) return null;
  return val;
}

function parsePoints(text) {
  var out = [], lines = String(text || "").split(/\r?\n/);
  for (var i = 0; i < lines.length; i++) {
    var line = lines[i].trim();
    if (!line) continue;
    var parts = line.split(",");
    if (parts.length !== 2) return null;
    var a = parseCoord(parts[0], "lat"), b = parseCoord(parts[1], "lon");
    if (a === null || b === null) return null;
    out.push([a, b]);
  }
  return out;
}

function dist(a, b) {
  var k = Math.cos((a[0] + b[0]) / 2 * Math.PI / 180);
  var dx = (a[1] - b[1]) * k, dy = a[0] - b[0];
  return Math.sqrt(dx * dx + dy * dy);
}

// Where to put a new corner so the outline stays tidy: on the edge it adds the least detour to.
function insertIndex(pts, p) {
  if (pts.length < 3) return pts.length;
  var best = 0, bestCost = Infinity;
  for (var i = 0; i < pts.length; i++) {
    var j = (i + 1) % pts.length;
    var cost = dist(pts[i], p) + dist(p, pts[j]) - dist(pts[i], pts[j]);
    if (cost < bestCost) { bestCost = cost; best = i; }
  }
  return best + 1;
}

function wrapLng(x) { return ((x + 540) % 360) - 180; }
function fmt(v) { return v.toFixed(5); }

function init() {
  var el = document.getElementById("map");
  var F = function (n) { return document.querySelector('[name="' + n + '"]'); };
  var say = function (t) { var m = document.getElementById("zm-msg"); if (m) m.textContent = t || ""; };
  var pair = function (a, b) {
    var la = parseCoord(F(a).value, "lat"), lo = parseCoord(F(b).value, "lon");
    return la === null || lo === null ? null : [la, lo];
  };
  var setPair = function (a, b, ll) { F(a).value = fmt(ll.lat); F(b).value = fmt(wrapLng(ll.lng)); };
  var setPoints = function (pts) {
    F("pl_points").value = pts.map(function (p) { return fmt(p[0]) + ", " + fmt(wrapLng(p[1])); }).join("\n");
  };

  var map = L.map(el);
  var osm = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",
    { maxZoom: 19, attribution: "&copy; OpenStreetMap contributors" });
  var sat = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    { maxZoom: 18, attribution: "Tiles &copy; Esri" });
  var sea = L.tileLayer("https://tiles.openseamap.org/seamark/{z}/{x}/{y}.png",
    { maxZoom: 18, attribution: "Sea marks &copy; OpenSeaMap contributors" });
  osm.addTo(map);
  sea.addTo(map);
  L.control.layers({ "Street map": osm, "Satellite": sat }, { "Sea marks": sea }).addTo(map);

  var shapes = L.layerGroup().addTo(map);
  var markers = L.layerGroup().addTo(map);
  var tool = "none";
  var vertex = [];

  function mk(ll, cls, text, tip) {
    var m = L.marker(ll, {
      draggable: true, title: tip,
      icon: L.divIcon({ className: "zm-mk " + cls, html: text || "", iconSize: [20, 20], iconAnchor: [10, 10] })
    });
    m.addTo(markers);
    return m;
  }

  function drawShapes() {
    shapes.clearLayers();
    var ps = pair("ps_lat", "ps_lon"), r = parseFloat(F("ps_radius").value);
    if (ps && r > 0) {
      L.circle(ps, { radius: r * 1852, color: "#d6336c", weight: 2, fillOpacity: 0.12, interactive: false }).addTo(shapes);
    }
    var pin = pair("ps_in_lat", "ps_in_lon");
    if (ps && pin) {
      L.polyline([ps, pin], { color: "#f08c00", weight: 2, dashArray: "6 6", interactive: false }).addTo(shapes);
    }
    var pts = parsePoints(F("pl_points").value);
    if (pts && pts.length >= 3) {
      L.polygon(pts, { color: "#0b5cab", weight: 2, fillOpacity: 0.1, interactive: false }).addTo(shapes);
      var plin = pair("pl_in_lat", "pl_in_lon");
      if (plin) {
        var c = [0, 0];
        pts.forEach(function (p) { c[0] += p[0] / pts.length; c[1] += p[1] / pts.length; });
        L.polyline([c, plin], { color: "#f08c00", weight: 2, dashArray: "6 6", interactive: false }).addTo(shapes);
      }
    } else if (pts && pts.length === 2) {
      L.polyline(pts, { color: "#0b5cab", weight: 2, interactive: false }).addTo(shapes);
    }
    var sw = pair("bb_s", "bb_w"), ne = pair("bb_n", "bb_e");
    if (sw && ne) {
      L.rectangle([sw, ne], { color: "#2f9e44", weight: 2, dashArray: "2 6", fill: false, interactive: false }).addTo(shapes);
    }
  }

  // Each single marker owns one latitude field and one longitude field (the box corners too).
  function single(latName, lonName, cls, tip) {
    var ll = pair(latName, lonName);
    if (!ll) return;
    var m = mk(ll, cls, "", tip);
    m.on("drag", function () { setPair(latName, lonName, m.getLatLng()); drawShapes(); });
  }

  function render() {
    markers.clearLayers();
    vertex = [];
    single("ps_lat", "ps_lon", "ps", "Pilot station (drag to move)");
    single("ps_in_lat", "ps_in_lon", "in", "Pilot-station entrance (drag to move)");
    single("pl_in_lat", "pl_in_lon", "in", "Port entrance (drag to move)");
    single("bb_s", "bb_w", "bb", "AIS area box, south-west corner");
    single("bb_n", "bb_e", "bb", "AIS area box, north-east corner");
    var pts = parsePoints(F("pl_points").value) || [];
    pts.forEach(function (p, i) {
      var m = mk(p, "pl", String(i + 1), "Port-limit corner " + (i + 1) + " (drag to move, right-click to remove)");
      vertex.push(m);
      m.on("drag", function () {
        setPoints(vertex.map(function (v) { var l = v.getLatLng(); return [l.lat, l.lng]; }));
        drawShapes();
      });
      m.on("contextmenu", function () {
        var now = vertex.map(function (v) { var l = v.getLatLng(); return [l.lat, l.lng]; });
        now.splice(vertex.indexOf(m), 1);
        setPoints(now);
        render();
      });
    });
    drawShapes();
  }

  map.on("click", function (e) {
    var ll = e.latlng;
    if (tool === "ps") setPair("ps_lat", "ps_lon", ll);
    else if (tool === "psin") setPair("ps_in_lat", "ps_in_lon", ll);
    else if (tool === "plin") setPair("pl_in_lat", "pl_in_lon", ll);
    else if (tool === "pl") {
      var pts = parsePoints(F("pl_points").value);
      if (pts === null) { say("The port-limit list below has a line the map can't read. Fix or clear it first."); return; }
      var p = [ll.lat, ll.lng];
      pts.splice(insertIndex(pts, p), 0, p);
      setPoints(pts);
    } else return;
    say("");
    render();
  });

  Array.prototype.forEach.call(document.querySelectorAll('input[name="maptool"]'), function (r) {
    r.addEventListener("change", function () {
      if (!r.checked) return;
      tool = r.value;
      el.className = tool === "none" ? "" : "tool";
    });
  });

  var on = function (id, fn) { var b = document.getElementById(id); if (b) b.addEventListener("click", fn); };
  on("zm-undo", function () {
    var pts = parsePoints(F("pl_points").value);
    if (pts === null) { say("The port-limit list has a line the map can't read."); return; }
    pts.pop(); setPoints(pts); say(""); render();
  });
  on("zm-clear-psin", function () { F("ps_in_lat").value = ""; F("ps_in_lon").value = ""; render(); });
  on("zm-clear-plin", function () { F("pl_in_lat").value = ""; F("pl_in_lon").value = ""; render(); });

  ["ps_lat", "ps_lon", "ps_radius", "ps_in_lat", "ps_in_lon", "pl_points", "pl_in_lat", "pl_in_lon",
   "bb_s", "bb_w", "bb_n", "bb_e"].forEach(function (n) {
    F(n).addEventListener("input", drawShapes);
    F(n).addEventListener("change", render);
  });

  var sw = pair("bb_s", "bb_w"), ne = pair("bb_n", "bb_e");
  if (sw && ne) map.fitBounds([sw, ne]); else map.setView([33.7, -118.25], 10);
  render();
}

function startMap() {
  var el = document.getElementById("map");
  if (!el) return;
  var fail = function () {
    el.style.height = "auto";
    el.innerHTML = '<p class="muted" style="padding:12px">The map could not load (your browser needs internet access to fetch it). ' +
      "The fields below still work.</p>";
  };
  if (typeof L !== "undefined") { init(); return; }
  var s = document.createElement("script");
  s.src = LEAFLET_JS;
  s.onload = function () { init(); };
  s.onerror = fail;
  document.head.appendChild(s);
}

if (typeof module !== "undefined") {
  module.exports = { parseCoord: parseCoord, parsePoints: parsePoints, insertIndex: insertIndex,
                     wrapLng: wrapLng, init: init, startMap: startMap };
}
if (typeof document !== "undefined" && typeof module === "undefined") startMap();
""".replace("__LEAFLET_JS__", LEAFLET_JS)

SCRIPT = "<script>" + JS + "</script>"
