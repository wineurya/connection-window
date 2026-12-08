/* Copied as it is from the author's portfolio (pf, src/exploration/shapeSwapText/
   marker.js), so the README graphics are marked by the same hand as the site.
   make_chart.py inlines it into each page; marks.js draws with it. */

/* The marker: a fat tip going over finished work, in one colour the work
   does not have.

   This is the calm green marker from research/marker-tool on the
   redesign-2026 branch (round four, harness/calm.js, after Wineury's "too
   rough, try with green"): a line that lands a touch heavy and thins a little
   where the tip lifts, loops that close, corners that only just run past, a
   clean edge and no grain. Nothing here is new drawing; it is that engine
   with its roughness dial fixed at the value he was shown (0.35), written
   without the page it was tried on.

   A mark is a list of strokes. A stroke is a centre line given the shape a
   tip leaves: filled, not stroked, so it can land and lift. The centre line
   is kept too, to uncover the stroke from the end the tip started at.

   No DOM, so it runs anywhere. */

/** Marker green, the lead of the greens tried in the study. */
export const MARKER_GREEN = "#14a558";

/* How rough: 0 is a tidy line, 1 is the rough round he turned down. */
const K = 0.35;
const LAND = 1 + 0.14 * K;
const LIFT = 1 - 0.6 * K * 1.4;
const VARY = 0.22 * K;
/* How far apart the outline's points sit along a stroke, in px. */
const GAP = 1.1;

const f = (n) => (Math.round(n * 100) / 100).toString();

/** Points along a cubic curve. */
const cubic = ([a, b, c, d], n = 28) =>
  Array.from({ length: n + 1 }, (_, i) => {
    const t = i / n;
    const u = 1 - t;
    return [
      u * u * u * a[0] + 3 * u * u * t * b[0] + 3 * u * t * t * c[0] + t * t * t * d[0],
      u * u * u * a[1] + 3 * u * u * t * b[1] + 3 * u * t * t * c[1] + t * t * t * d[1],
    ];
  });

/** A straight line as a hand draws it: both ends land a little off, and the middle bows. */
function roughLine(x1, y1, x2, y2, rand, wander = 0.7) {
  const length = Math.hypot(x2 - x1, y2 - y1);
  let off = 2;
  if (off * off * 100 > length * length) off = length / 10;
  const reach = length > 200 ? wander * Math.max(0.4, -0.0016668 * length + 1.233334) : wander;
  const nudge = () => reach * (rand() * 2 * off - off) * K * 2;
  const d = 0.2 + rand() * 0.2;
  const bowX = ((2 * (y2 - y1)) / 200) * (rand() * 2 - 1) * reach;
  const bowY = ((2 * (x1 - x2)) / 200) * (rand() * 2 - 1) * reach;
  return cubic([
    [x1 + nudge(), y1 + nudge()],
    [bowX + x1 + (x2 - x1) * d + nudge(), bowY + y1 + (y2 - y1) * d + nudge()],
    [bowX + x1 + 2 * (x2 - x1) * d + nudge(), bowY + y1 + 2 * (y2 - y1) * d + nudge()],
    [x2 + nudge(), y2 + nudge()],
  ]);
}

/** A smooth line through a few points. */
function smooth(points) {
  const out = [];
  for (let i = 0; i < points.length - 1; i += 1) {
    const p0 = points[i - 1] ?? points[i];
    const p1 = points[i];
    const p2 = points[i + 1];
    const p3 = points[i + 2] ?? p2;
    const piece = cubic(
      [
        p1,
        [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6],
        [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6],
        p2,
      ],
      10,
    );
    out.push(...(i === 0 ? piece : piece.slice(1)));
  }
  return out;
}

/** The same line as points an even distance apart. */
function even(points) {
  const run = [0];
  for (let i = 1; i < points.length; i += 1) {
    run.push(run[i - 1] + Math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]));
  }
  const length = run[run.length - 1];
  const n = Math.max(3, Math.ceil(length / GAP));
  const out = [];
  let k = 0;
  for (let i = 0; i <= n; i += 1) {
    const at = (length * i) / n;
    while (k < points.length - 2 && run[k + 1] < at) k += 1;
    const span = run[k + 1] - run[k] || 1;
    const t = Math.min(1, Math.max(0, (at - run[k]) / span));
    out.push([points[k][0] + (points[k + 1][0] - points[k][0]) * t, points[k][1] + (points[k + 1][1] - points[k][1]) * t]);
  }
  return { points: out, length };
}

/** Slow noise along a stroke, from -1 to 1: random knots, eased between. */
function drift(rand, n, wave) {
  const knots = Array.from({ length: Math.ceil(n / wave) + 2 }, () => rand() * 2 - 1);
  return Array.from({ length: n }, (_, i) => {
    const t = i / wave;
    const a = Math.floor(t);
    const s = (1 - Math.cos((t - a) * Math.PI)) / 2;
    return knots[a] * (1 - s) + knots[a + 1] * s;
  });
}

/**
 * Give a centre line the shape the tip leaves.
 *
 *   line   points, in px.
 *   tip    the tip's width in px.
 *
 * Returns `{ centre, outline, length, part }`. `part(from, to)` is the
 * outline of only a stretch of the stroke (shares of its length), for the
 * place where a loop passes over its own start.
 */
export function markerStroke(line, tip, rand) {
  const { points: P, length: L } = even(line);
  const n = P.length - 1;
  const whole = 1 + (rand() - 0.5) * 0.2 * K;
  const wob = drift(rand, n + 1, 16 / GAP);
  const liftOver = Math.min(tip * 3.4, L * 0.45);
  const left = [];
  const right = [];
  const tangent = [];
  const half = [];
  for (let i = 0; i <= n; i += 1) {
    const a = P[Math.max(0, i - 1)];
    const b = P[Math.min(n, i + 1)];
    const reach = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
    const tx = (b[0] - a[0]) / reach;
    const ty = (b[1] - a[1]) / reach;
    const s = (L * i) / n;
    /* Never a hair under nothing: the last point can land a rounding error past the end. */
    const e = Math.max(0, L - s);
    let w = tip * whole * (1 + VARY * wob[i]);
    w *= 1 + (LAND - 1) * Math.max(0, 1 - s / (tip * 1.6));
    if (e < liftOver) w *= LIFT + (1 - LIFT) * (e / liftOver) ** 0.75;
    left.push([P[i][0] - (ty * w) / 2, P[i][1] + (tx * w) / 2]);
    right.push([P[i][0] + (ty * w) / 2, P[i][1] - (tx * w) / 2]);
    tangent.push([tx, ty]);
    half.push(w / 2);
  }
  /* A round end: a half turn about the stroke's end point. `way` is 1 at the far end, -1 at the near one. */
  const cap = (i, way) => {
    const [tx, ty] = tangent[i];
    const out = [];
    for (let q = 1; q < 6; q += 1) {
      const t = (way > 0 ? -Math.PI / 2 : Math.PI / 2) + (Math.PI * q) / 6;
      out.push([
        P[i][0] + (Math.cos(t) * tx - Math.sin(t) * ty) * half[i],
        P[i][1] + (Math.cos(t) * ty + Math.sin(t) * tx) * half[i],
      ]);
    }
    return out;
  };
  const around = (i0, i1) => {
    const ring = [...right.slice(i0, i1 + 1), ...cap(i1, 1), ...left.slice(i0, i1 + 1).reverse(), ...cap(i0, -1)];
    return `M${ring.map(([x, y]) => `${f(x)} ${f(y)}`).join("L")}Z`;
  };
  return {
    centre: `M${P.map(([x, y]) => `${f(x)} ${f(y)}`).join("L")}`,
    outline: around(0, n),
    length: L,
    part: (from, to) => around(Math.round(from * n), Math.round(to * n)),
  };
}

const nudge = (rand, by) => (rand() - 0.5) * 2 * by * K;

/**
 * An underline: one stroke in the tip's own thickness, a little bowed,
 * running past the words at both ends. `hooked`: it turns at the far end and
 * comes part of the way back underneath, the long underline that hooks back.
 *
 *   w      width of the words, in px.
 *   y      where the line runs, in px from the top of the words' box.
 */
export function underline(w, y, rand, hooked = false) {
  const x0 = -4 + nudge(rand, 2);
  const x1 = w + 7 + nudge(rand, 2);
  const line = roughLine(x0, y + 0.5, x1, y - 0.7, rand);
  if (!hooked) return [line];
  const back = cubic(
    [
      [x1, y - 0.7],
      [x1 + 5, y + 2.2],
      [x1 - 2, y + 4.6],
      [w * (0.5 + rand() * 0.08), y + 5 + nudge(rand, 1)],
    ],
    16,
  );
  return [[...line, ...back.slice(1)]];
}

/** One pass of a broad tip across the words themselves, a little past both ends. */
export function swipe(w, y, rand) {
  return [roughLine(-3 + nudge(rand, 1.5), y + nudge(rand, 1), w + 4 + nudge(rand, 1.5), y - 0.4 + nudge(rand, 1), rand, 0.5)];
}

/** A ring thrown round a box w by h: a little over one turn, opening as it goes, so the end passes the start. */
export function ring(w, h, rand) {
  const cx = w / 2 + nudge(rand, 2);
  const cy = h / 2 + 0.5 + nudge(rand, 1.5);
  /* Wide enough to clear the words, close enough that the far side falls in
     the gap after them and not on the next word. */
  const rx = w / 2 + 6.5;
  const ry = h / 2 + 1.5;
  const N = 16;
  const turns = 1.06 + (0.04 + rand() * 0.1) * K;
  const tilt = -0.02 * K + nudge(rand, 0.04);
  const from = -2.5 + rand() * 0.5;
  const points = [];
  for (let i = 0; i <= Math.round(N * turns); i += 1) {
    const a = from + (i / N) * Math.PI * 2;
    const k = 1 + (rand() - 0.5) * (0.05 + 0.05 * K) + (i / N) * 0.045;
    const x = rx * k * Math.cos(a);
    const y = ry * k * Math.sin(a);
    points.push([cx + x * Math.cos(tilt) - y * Math.sin(tilt), cy + x * Math.sin(tilt) + y * Math.cos(tilt)]);
  }
  return [smooth(points)];
}

/** A box in four strokes that only just run past their corners. */
export function box(w, h, rand, tip) {
  const a = -5;
  const b = 0;
  const c = w + 5;
  const d = h + 0.5;
  const over = () => 1 + rand() * tip * 1.5 * K;
  const j = () => nudge(rand, 1.4);
  return [
    roughLine(a - over(), b + j(), c + over(), b + j(), rand, 0.6),
    roughLine(c + j(), b - over(), c + j(), d + over(), rand, 0.6),
    roughLine(c + over(), d + j(), a - over(), d + j(), rand, 0.6),
    roughLine(a + j(), d + over(), a + j(), b - over() * 0.5, rand, 0.6),
  ];
}

/**
 * A tally: one short stroke for each thing counted, in gates of five, the
 * fifth struck across the four.
 */
export function tally(count, x, mid, rand) {
  const gap = 5.4;
  const tall = 6.6;
  const strokes = [];
  let from = x;
  for (let left = count; left > 0; left -= 5) {
    const here = Math.min(left, 5);
    for (let i = 0; i < Math.min(here, 4); i += 1) {
      const at = from + i * gap + nudge(rand, 0.8);
      strokes.push(roughLine(at + 1.7, mid - tall + nudge(rand, 1), at, mid + tall + nudge(rand, 1), rand, 0.5));
    }
    if (here === 5) strokes.push(roughLine(from - 3, mid + 3.6, from + 3 * gap + 5, mid - 3.8, rand, 0.5));
    from += 3 * gap + 13;
  }
  return strokes;
}
