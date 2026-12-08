/* Marks the finished graphic by hand, the way the author's portfolio marks its
   landing: the marker (marker.js, a 2.8 px tip at 88% ink, in the page's
   --marker colour) rings or underlines one thing or hatches a small patch, a
   highlighter swipe (a 9 px tip at 50%) runs across one figure, and the pen (one gray, 1.2 px, round)
   draws arrows from margin notes written in Garabato, and rings or underlines
   in pencil. One mark to a group, so each one leads where it is.

   An element asks for the marker with data-mk="ring", "underline", "hatch" or "swipe"
   (data-hooked turns the underline back on itself), and for the pencil with
   data-pen-mk="ring", "box" or "underline". An SVG path asks for a pen arrow
   with data-pen="x1 y1 x2 y2" in its own SVG's units, or data-pen="x1 y1" and
   data-pen-to="id" to end just past that element; data-bend sets which way it
   bows and how far (1 bows it by a sixth of its length, -1 the other way), and
   data-say writes words along it. data-pen-line="x1 y1 x2 y2; ..." draws plain
   lines with no head, for brackets. Seeded, so every run draws the same marks.
   Runs once the fonts are in, since the marks are sized to the words. */

const MARKS = {
  ring: { tip: 2.8, ink: 0.88 },
  underline: { tip: 2.8, ink: 0.88 },
  hatch: { tip: 2.8, ink: 0.88 },
  swipe: { tip: 9, ink: 0.5 },
};
const NS = "http://www.w3.org/2000/svg";

function seeded(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function node(name, attrs) {
  const el = document.createElementNS(NS, name);
  for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
  return el;
}

const path = (points) => `M${points.map(([x, y]) => `${x.toFixed(2)} ${y.toFixed(2)}`).join("L")}`;

/* Hatching, as the author's marker study hatches what changes (after a marked-up
   contact sheet, are.na 52008297): short strokes at one slant across the box, a
   little uneven in spacing, each running a little past the top and bottom. */
function hatch(w, h, rand) {
  const slant = h * 0.7;
  const lines = [];
  for (let x = 0; x <= w - slant + 0.5; x += 4.4 + rand() * 1.8) {
    const past = () => 1 + rand() * 2;
    lines.push(roughLine(x, h + past(), x + slant, -past(), rand, 0.5));
  }
  return lines;
}

function markWords(frame, rand) {
  const at = frame.getBoundingClientRect();
  const layer = node("svg", { class: "marks", width: at.width, height: at.height, "aria-hidden": "true" });
  for (const el of frame.querySelectorAll("[data-mk]")) {
    const kind = el.dataset.mk;
    const { tip, ink } = MARKS[kind];
    const { left, top, width: w, height: h } = el.getBoundingClientRect();
    const lines =
      kind === "ring"
        ? ring(w, h, rand)
        : kind === "swipe"
          ? swipe(w, h * 0.58, rand)
          : kind === "hatch"
            ? hatch(w, h, rand)
          : underline(w, h + 1, rand, "hooked" in el.dataset);
    const g = node("g", { transform: `translate(${left - at.left} ${top - at.top})` });
    for (const line of lines) {
      g.append(node("path", { class: "mk", d: markerStroke(line, tip, rand).outline, "fill-opacity": ink }));
    }
    layer.append(g);
  }
  for (const el of frame.querySelectorAll("[data-pen-mk]")) {
    const { left, top, width: w, height: h } = el.getBoundingClientRect();
    const kind = el.dataset.penMk;
    const lines =
      kind === "ring"
        ? ring(w, h, rand)
        : kind === "box"
          ? box(w, h, rand, 1.2)
          : underline(w, h + 1, rand);
    const g = node("g", { transform: `translate(${left - at.left} ${top - at.top})` });
    for (const line of lines) g.append(node("path", { class: "pen", d: path(line) }));
    layer.append(g);
  }
  frame.append(layer);
}

/* Plain pen lines with no head, for brackets and ticks: data-pen-line holds
   "x1 y1 x2 y2", several separated by ";", in the SVG's own units. */
function penLines(frame, rand) {
  for (const el of frame.querySelectorAll("[data-pen-line]")) {
    const lines = el.dataset.penLine.split(";").map((part) => {
      const [x1, y1, x2, y2] = part.trim().split(" ").map(Number);
      return path(roughLine(x1, y1, x2, y2, rand, 0.5));
    });
    el.setAttribute("d", lines.join(""));
  }
}

/* The pen's arrow: a line that bows a little as a hand's does, and a head of
   two short strokes. */
function penArrows(frame, rand) {
  for (const el of frame.querySelectorAll("[data-pen]")) {
    let [x1, y1, x2, y2] = el.dataset.pen.split(" ").map(Number);
    if (el.dataset.penTo) {
      const box = document.getElementById(el.dataset.penTo).getBBox();
      [x2, y2] = [box.x + box.width + 6, box.y + box.height / 2];
    }
    const length = Math.hypot(x2 - x1, y2 - y1);
    const way = el.dataset.bend ? Number(el.dataset.bend) : rand() < 0.5 ? 1 : -1;
    const bend = 0.16 * length * way;
    const mid = [(x1 + x2) / 2 + ((y1 - y2) / length) * bend, (y1 + y2) / 2 + ((x2 - x1) / length) * bend];
    const line = smooth([[x1, y1], mid, [x2, y2]]);
    const [px, py] = line[line.length - 4];
    const back = Math.atan2(py - y2, px - x2);
    const head = [-0.5, 0.5].map((turn) => {
      const a = back + turn + (rand() - 0.5) * 0.12;
      return path(roughLine(x2, y2, x2 + 8 * Math.cos(a), y2 + 8 * Math.sin(a), rand, 0.4));
    });
    el.setAttribute("d", [path(line), ...head].join(""));
    if (el.dataset.say) say(el, line, el.dataset.say);
  }
}

/* What moves along a flow, written on the line itself, as a graphic score
   writes along its lines: centred on the arrow's own path, just above it. */
let said = 0;
function say(el, line, words) {
  const svg = el.ownerSVGElement;
  const defs = svg.querySelector("defs") ?? svg.insertBefore(node("defs", {}), svg.firstChild);
  const id = `say-${(said += 1)}`;
  /* Words read left to right whichever way the arrow runs. */
  const ltr = line[0][0] <= line[line.length - 1][0] ? line : [...line].reverse();
  defs.append(node("path", { id, d: path(ltr) }));
  const text = node("text", { class: "say", dy: "-6" });
  const on = node("textPath", { href: `#${id}`, startOffset: "50%", "text-anchor": "middle" });
  on.textContent = words;
  text.append(on);
  el.after(text);
}

document.fonts.ready.then(() => {
  const frame = document.querySelector(".frame");
  const rand = seeded(2025);
  markWords(frame, rand);
  penLines(frame, rand);
  penArrows(frame, rand);
  document.body.dataset.marked = "";
});
