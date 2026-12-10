#!/usr/bin/env node
/**
 * check/check.mjs  — Connection Window design and code lint
 *
 * Fast mode (single file, used by the PostToolUse hook):
 *   node check/check.mjs web/src/index.css
 *   node check/check.mjs pipeline/scripts/fetch_bts.py
 *   node check/check.mjs pipeline/sql/hub_summary.sql
 *
 * Full mode (all files, used by the Stop hook and npm run lint):
 *   node check/check.mjs
 *   node check/check.mjs --web-only        design checks only (no ruff/sqlfluff)
 *
 * Exit: 0 clean, 2 on violations, 1 if the checker itself can't run.
 * Violations to stderr, one per line:
 *   file:line  what is wrong  fix: exact fix
 *
 * Rules checked:
 *   design/off-palette     no hardcoded hex (#xxx) or rgb/hsl literals in web/ CSS
 *   design/eyebrow-text    no text-transform:uppercase, no positive letter-spacing,
 *                          no font-variant small-caps in web/ CSS/TSX/HTML
 *   design/eyebrow-class   no banned class names (eyebrow, kicker, uppercase…) in web/
 *   design/no-em-dash      no em dashes (—) or en dashes (–) in web/ files
 *   python/ruff            ruff check + ruff format --check on pipeline/ .py files
 *   sql/sqlfluff           sqlfluff lint on pipeline/sql/ .sql files
 *
 * Pre-existing violations known before this script was written are in
 * check/design-tokens.json waivers.list and never fail a run. Add an entry
 * there (not here) when you need to suppress a known finding.
 *
 * To suppress a single line: add a comment on that line or the line above it
 * using the token "design-lint-ignore <rule>" in any comment style.
 *
 * Plain Node, no packages.
 */

import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.dirname(HERE);
const TOKENS_FILE = path.join(HERE, "design-tokens.json");
const PIPELINE = path.join(REPO, "pipeline");

// ── Utilities ────────────────────────────────────────────────────────────────

const posix = (p) => p.split(path.sep).join("/");
const repoRel = (abs) => posix(path.relative(REPO, abs));

function makeLineMap(text) {
  const starts = [0];
  for (let i = 0; i < text.length; i++) if (text[i] === "\n") starts.push(i + 1);
  return starts;
}

function lineOfFast(starts, idx) {
  let lo = 0, hi = starts.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    starts[mid] <= idx ? (lo = mid) : (hi = mid - 1);
  }
  return lo + 1;
}

/** Strip CSS block comments (slash-star ... star-slash) preserving newlines (keeps offsets stable). */
function stripCssComments(text) {
  const out = text.split("");
  let i = 0;
  while (i < text.length) {
    if (text[i] === "/" && text[i + 1] === "*") {
      let j = text.indexOf("*/", i + 2);
      j = j < 0 ? text.length : j + 2;
      for (let k = i; k < j; k++) if (out[k] !== "\n") out[k] = " ";
      i = j;
    } else {
      i++;
    }
  }
  return out.join("");
}

/** Strip JS/TS // and /* comments preserving newlines. */
function stripJsComments(text) {
  const out = text.split("");
  let i = 0;
  while (i < text.length) {
    const c = text[i], d = text[i + 1];
    if (c === "/" && d === "/") {
      let j = text.indexOf("\n", i);
      if (j < 0) j = text.length;
      for (let k = i; k < j; k++) out[k] = " ";
      i = j;
    } else if (c === "/" && d === "*") {
      let j = text.indexOf("*/", i + 2);
      j = j < 0 ? text.length : j + 2;
      for (let k = i; k < j; k++) if (out[k] !== "\n") out[k] = " ";
      i = j;
    } else {
      i++;
    }
  }
  return out.join("");
}

// ── Tokens ───────────────────────────────────────────────────────────────────

function loadTokens() {
  if (!fs.existsSync(TOKENS_FILE)) {
    process.stderr.write(
      `check.mjs: tokens file not found: ${posix(path.relative(REPO, TOKENS_FILE))}\n`
    );
    return null;
  }
  try {
    return JSON.parse(fs.readFileSync(TOKENS_FILE, "utf8"));
  } catch (e) {
    process.stderr.write(
      `check.mjs: could not parse ${posix(path.relative(REPO, TOKENS_FILE))}: ${e.message}\n`
    );
    return null;
  }
}

// ── Waivers ──────────────────────────────────────────────────────────────────

function isWaived(waivers, rule, fileRel, lineText) {
  if (!waivers || !waivers.length) return false;
  for (const w of waivers) {
    if (w.rule !== rule) continue;
    if (!fileRel.endsWith(w.file) && !fileRel.includes(w.file)) continue;
    if (typeof w.match === "string" && !lineText.includes(w.match)) continue;
    return true;
  }
  return false;
}

// ── File maker ───────────────────────────────────────────────────────────────

function makeFile(absPath, stripped, waivers) {
  const fileRel = repoRel(absPath);
  const rawLines = fs.readFileSync(absPath, "utf8").split("\n");
  const starts = makeLineMap(rawLines.join("\n"));
  const ignoreLines = new Set();
  rawLines.forEach((l, i) => {
    if (/design-lint-ignore/.test(l)) {
      ignoreLines.add(i + 1);
      ignoreLines.add(i + 2);
    }
  });
  const findings = [];
  const seen = new Set();
  return {
    fileRel,
    rawLines,
    findings,
    report(rule, idx, what, fix) {
      const line = lineOfFast(starts, Math.max(0, Math.min(idx, stripped.length - 1)));
      if (ignoreLines.has(line)) return;
      const lineText = rawLines[line - 1] ?? "";
      if (isWaived(waivers, rule, fileRel, lineText)) return;
      const key = `${rule}|${line}|${what}`;
      if (seen.has(key)) return;
      seen.add(key);
      findings.push({ file: fileRel, line, rule, what, fix });
    },
  };
}

// ── CSS checker ──────────────────────────────────────────────────────────────

/**
 * Check a CSS file for:
 *   design/off-palette    hardcoded hex or rgb/hsl color literals
 *   design/eyebrow-text   text-transform:uppercase, positive letter-spacing, font-variant small-caps
 *   design/eyebrow-class  .banned-class-name selectors
 */
function checkCss(absFile, tokens, waivers) {
  let raw;
  try { raw = fs.readFileSync(absFile, "utf8"); } catch { return []; }
  const stripped = stripCssComments(raw);
  const f = makeFile(absFile, stripped, waivers);
  const eyebrow = tokens?.type?.eyebrow ?? {};
  const bannedClasses = eyebrow.bannedClassNames ?? [];
  const bannedTransforms = eyebrow.bannedTransforms ?? ["uppercase"];
  const bannedCaps = eyebrow.bannedCaps ?? ["small-caps", "all-small-caps", "petite-caps", "all-petite-caps", "unicase", "titling-caps"];

  // design/off-palette: hex colors in property values
  // We only flag hex after a colon (property value context), not in selectors.
  // Heuristic: look for ": ... #hex" on the same line.
  const HEX_RE = /#([0-9a-fA-F]{3,8})(?!\s*\{)/g;
  let m;
  while ((m = HEX_RE.exec(stripped)) !== null) {
    // Skip if length is not 3,4,6,8
    if (![3, 4, 6, 8].includes(m[1].length)) continue;
    // Check context: is this in a property value? Look back for a colon.
    const before = stripped.slice(Math.max(0, m.index - 120), m.index);
    const lastBrace = Math.max(before.lastIndexOf("{"), before.lastIndexOf("}"));
    const lastColon = before.lastIndexOf(":");
    if (lastColon < lastBrace) continue; // colon is before the last brace → selector context
    if (lastColon < 0) continue;
    // Skip custom property definitions (--var: #hex)
    const propPart = before.slice(lastBrace + 1, lastColon).trim();
    if (propPart.startsWith("--")) continue;
    f.report(
      "design/off-palette",
      m.index,
      `${m[0]} is a hardcoded color`,
      `fix: use a CSS custom property (var(--...)) instead, and register it in check/design-tokens.json`
    );
  }

  // design/off-palette: rgb/hsl/hwb function calls
  const COLOR_FN_RE = /\b(rgba?|hsla?|hwb|color)\s*\(/gi;
  while ((m = COLOR_FN_RE.exec(stripped)) !== null) {
    const before = stripped.slice(Math.max(0, m.index - 120), m.index);
    const lastBrace = Math.max(before.lastIndexOf("{"), before.lastIndexOf("}"));
    const lastColon = before.lastIndexOf(":");
    if (lastColon < lastBrace || lastColon < 0) continue;
    const propPart = before.slice(lastBrace + 1, lastColon).trim();
    if (propPart.startsWith("--")) continue;
    f.report(
      "design/off-palette",
      m.index,
      `${m[0]}...) is a hardcoded color literal`,
      `fix: use a CSS custom property (var(--...)) instead, and register it in check/design-tokens.json`
    );
  }

  // design/eyebrow-text: text-transform: uppercase
  const TT_RE = new RegExp(
    `text-transform\\s*:\\s*(${bannedTransforms.join("|")})`,
    "gi"
  );
  while ((m = TT_RE.exec(stripped)) !== null) {
    f.report(
      "design/eyebrow-text",
      m.index,
      `text-transform: ${m[1]} makes eyebrow-style label text`,
      `fix: remove text-transform; use sentence case`
    );
  }

  // design/eyebrow-text: positive letter-spacing
  const LS_RE = /letter-spacing\s*:\s*([+-]?\d*\.?\d+)(px|em|rem|ch|ex)/gi;
  while ((m = LS_RE.exec(stripped)) !== null) {
    const val = parseFloat(m[1]);
    if (val > 0) {
      f.report(
        "design/eyebrow-text",
        m.index,
        `letter-spacing: ${m[1]}${m[2]} is positive (eyebrow-style wide tracking)`,
        `fix: use 0 or a negative value; wide tracking makes an eyebrow label`
      );
    }
  }

  // design/eyebrow-text: font-variant small-caps
  const capsPattern = bannedCaps.join("|");
  const FV_RE = new RegExp(
    `font-variant(-caps)?\\s*:\\s*(${capsPattern})`,
    "gi"
  );
  while ((m = FV_RE.exec(stripped)) !== null) {
    f.report(
      "design/eyebrow-text",
      m.index,
      `${m[0].split(":")[0].trim()}: ${m[2]} makes eyebrow-style label text`,
      `fix: remove font-variant; use sentence case`
    );
  }

  // design/eyebrow-class: .banned-name selectors
  for (const name of bannedClasses) {
    const CLS_RE = new RegExp(`\\.${name}\\b`, "gi");
    while ((m = CLS_RE.exec(stripped)) !== null) {
      f.report(
        "design/eyebrow-class",
        m.index,
        `.${name} is a banned eyebrow-style class name in a CSS selector`,
        `fix: rename to describe the element's role, not its visual treatment`
      );
    }
  }

  return f.findings;
}

// ── TSX / JS / TS checker ─────────────────────────────────────────────────────

/**
 * Check a TSX/JSX/JS/TS file for:
 *   design/eyebrow-class  className with banned names
 *   design/no-em-dash     em or en dashes in string content
 */
function checkJsLike(absFile, tokens, waivers) {
  let raw;
  try { raw = fs.readFileSync(absFile, "utf8"); } catch { return []; }
  const stripped = stripJsComments(raw);
  const f = makeFile(absFile, stripped, waivers);
  const bannedClasses = tokens?.type?.eyebrow?.bannedClassNames ?? [];

  // design/eyebrow-class: className="... kicker ..." or className={`... uppercase ...`}
  for (const name of bannedClasses) {
    // Single/double quoted className attribute
    const ATTR_RE = new RegExp(
      `(?:className|class)\\s*=\\s*["'\`]([^"'\`\\n]*)\\b${name}\\b([^"'\`\\n]*)["'\`]`,
      "gi"
    );
    let m;
    while ((m = ATTR_RE.exec(stripped)) !== null) {
      f.report(
        "design/eyebrow-class",
        m.index,
        `class "${name}" is a banned eyebrow-style class name`,
        `fix: rename to describe the element's role, not its visual treatment`
      );
    }
  }

  // design/no-em-dash: em dash (—, U+2014) or en dash (–, U+2013)
  // Check in raw text so JSX text nodes are covered; skip where stripped has space (comment)
  const DASH_RE = /[—–]/g;
  let m;
  while ((m = DASH_RE.exec(raw)) !== null) {
    if (stripped[m.index] === " ") continue; // was in a comment
    const ch = raw[m.index];
    f.report(
      "design/no-em-dash",
      m.index,
      `${ch === "—" ? "em dash (—, U+2014)" : "en dash (–, U+2013)"} in rendered content`,
      `fix: use a plain hyphen (-) for ranges/compounds; rewrite to avoid dashes in copy`
    );
  }

  return f.findings;
}

// ── HTML checker ──────────────────────────────────────────────────────────────

/**
 * Check an HTML file for:
 *   design/eyebrow-class  class="banned-name" attributes
 *   design/no-em-dash     em or en dashes in HTML content
 */
function checkHtml(absFile, tokens, waivers) {
  let raw;
  try { raw = fs.readFileSync(absFile, "utf8"); } catch { return []; }
  const f = makeFile(absFile, raw, waivers);
  const bannedClasses = tokens?.type?.eyebrow?.bannedClassNames ?? [];

  // design/eyebrow-class: class="eyebrow" in HTML
  for (const name of bannedClasses) {
    const CLS_RE = new RegExp(`\\bclass=["'][^"']*\\b${name}\\b[^"']*["']`, "gi");
    let m;
    while ((m = CLS_RE.exec(raw)) !== null) {
      f.report(
        "design/eyebrow-class",
        m.index,
        `class "${name}" is a banned eyebrow-style class name`,
        `fix: rename to describe the element's role, not its visual treatment`
      );
    }
  }

  // design/no-em-dash in HTML content
  const DASH_RE = /[—–]/g;
  let m;
  while ((m = DASH_RE.exec(raw)) !== null) {
    const ch = raw[m.index];
    f.report(
      "design/no-em-dash",
      m.index,
      `${ch === "—" ? "em dash (—, U+2014)" : "en dash (–, U+2013)"} in HTML content`,
      `fix: use a plain hyphen (-) for ranges; rewrite to avoid dashes in copy`
    );
  }

  return f.findings;
}

// ── Python / ruff ─────────────────────────────────────────────────────────────

/**
 * Run ruff check and ruff format --check on the given paths (relative to pipeline/).
 * Returns 0 (clean), 2 (violations), or 1 (ruff not installed).
 */
function checkPython(relPaths) {
  const probe = spawnSync("ruff", ["--version"], {
    cwd: PIPELINE, encoding: "utf8", shell: true,
  });
  if (probe.error || probe.status === null || probe.status !== 0) {
    process.stderr.write(
      "python/ruff: ruff is not installed or not in PATH\n" +
      "  fix: cd pipeline && python -m venv .venv && .venv/Scripts/activate && pip install -r requirements-dev.txt\n"
    );
    return 1;
  }

  let code = 0;

  const check = spawnSync("ruff", ["check", "--output-format=concise", ...relPaths], {
    cwd: PIPELINE, encoding: "utf8", shell: true,
  });
  if (check.stdout) process.stderr.write(check.stdout);
  if (check.stderr) process.stderr.write(check.stderr);
  if (check.status !== 0) code = 2;

  const fmt = spawnSync("ruff", ["format", "--check", ...relPaths], {
    cwd: PIPELINE, encoding: "utf8", shell: true,
  });
  if (fmt.stdout) process.stderr.write(fmt.stdout);
  if (fmt.stderr) process.stderr.write(fmt.stderr);
  if (fmt.status !== 0) code = 2;

  return code;
}

// ── SQL / sqlfluff ────────────────────────────────────────────────────────────

/**
 * Run sqlfluff lint on the given SQL paths (relative to pipeline/).
 * Returns 0 (clean), 2 (violations), or 1 (sqlfluff not installed).
 */
function checkSql(relPaths) {
  const probe = spawnSync("sqlfluff", ["--version"], {
    cwd: PIPELINE, encoding: "utf8", shell: true,
  });
  if (probe.error || probe.status === null || probe.status !== 0) {
    process.stderr.write(
      "sql/sqlfluff: sqlfluff is not installed or not in PATH\n" +
      "  fix: cd pipeline && python -m venv .venv && .venv/Scripts/activate && pip install -r requirements-dev.txt\n"
    );
    return 1;
  }

  const run = spawnSync("sqlfluff", ["lint", ...relPaths], {
    cwd: PIPELINE, encoding: "utf8", shell: true,
  });
  if (run.stdout) process.stderr.write(run.stdout);
  if (run.stderr) process.stderr.write(run.stderr);
  return run.status === 0 ? 0 : 2;
}

// ── File walkers ──────────────────────────────────────────────────────────────

function walkWeb(tokens) {
  const webRoot = path.join(REPO, "web");
  const exts = new Set(tokens?.scope?.extensions ?? [".css", ".ts", ".tsx", ".html"]);
  const skipDirs = new Set(tokens?.scope?.skipDirs ?? ["node_modules", "dist"]);
  const files = [];
  const walk = (dir) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      if (entry.isDirectory()) {
        if (!skipDirs.has(entry.name)) walk(path.join(dir, entry.name));
      } else if (exts.has(path.extname(entry.name).toLowerCase())) {
        files.push(path.join(dir, entry.name));
      }
    }
  };
  walk(webRoot);
  return files;
}

function walkPython() {
  const SKIP = new Set(["__pycache__", ".venv", "venv", "node_modules", ".git"]);
  const files = [];
  const walk = (dir) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory() && !SKIP.has(entry.name)) walk(full);
      else if (entry.isFile() && entry.name.endsWith(".py")) files.push(full);
    }
  };
  walk(PIPELINE);
  return files;
}

function walkSql() {
  const files = [];
  const walk = (dir) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) walk(full);
      else if (entry.isFile() && entry.name.endsWith(".sql")) files.push(full);
    }
  };
  walk(path.join(PIPELINE, "sql"));
  return files;
}

// ── Routing ───────────────────────────────────────────────────────────────────

function routeWebFile(absFile, tokens, waivers) {
  const ext = path.extname(absFile).toLowerCase();
  if (ext === ".css") return checkCss(absFile, tokens, waivers);
  if ([".ts", ".tsx", ".js", ".jsx", ".mjs"].includes(ext)) return checkJsLike(absFile, tokens, waivers);
  if (ext === ".html") return checkHtml(absFile, tokens, waivers);
  return [];
}

// ── Main ──────────────────────────────────────────────────────────────────────

function run() {
  const flags = process.argv.slice(2).filter((a) => a.startsWith("--"));
  const args = process.argv.slice(2).filter((a) => !a.startsWith("--"));
  const webOnly = flags.includes("--web-only");

  const tokens = loadTokens();
  const waivers = tokens?.waivers?.list ?? [];

  const allFindings = [];
  let toolCode = 0; // 1 = tool warning (not installed), 2 = violations

  if (args.length > 0) {
    // Fast mode: one or more explicit file paths (absolute or repo-relative)
    for (const arg of args) {
      const absFile = path.isAbsolute(arg) ? arg : path.resolve(REPO, arg);
      if (!fs.existsSync(absFile)) continue;
      const fileRel = repoRel(absFile);
      const ext = path.extname(absFile).toLowerCase();

      if (ext === ".py" && !webOnly) {
        if (!absFile.startsWith(PIPELINE)) continue;
        const relPath = posix(path.relative(PIPELINE, absFile));
        const c = checkPython([relPath]);
        if (c === 2) toolCode = 2;
        else if (c === 1 && toolCode === 0) toolCode = 1;
      } else if (ext === ".sql" && !webOnly) {
        if (!absFile.startsWith(PIPELINE)) continue;
        const relPath = posix(path.relative(PIPELINE, absFile));
        const c = checkSql([relPath]);
        if (c === 2) toolCode = 2;
        else if (c === 1 && toolCode === 0) toolCode = 1;
      } else if (fileRel.startsWith("web/")) {
        allFindings.push(...routeWebFile(absFile, tokens, waivers));
      }
    }
  } else {
    // Full mode: all files
    // 1. Web design checks
    for (const f of walkWeb(tokens)) {
      allFindings.push(...routeWebFile(f, tokens, waivers));
    }

    if (!webOnly) {
      // 2. Python
      const pyFiles = walkPython();
      if (pyFiles.length > 0) {
        const relPaths = pyFiles.map((f) => posix(path.relative(PIPELINE, f)));
        const c = checkPython(relPaths);
        if (c === 2) toolCode = 2;
        else if (c === 1 && toolCode === 0) toolCode = 1;
      }

      // 3. SQL
      const sqlFiles = walkSql();
      if (sqlFiles.length > 0) {
        const relPaths = sqlFiles.map((f) => posix(path.relative(PIPELINE, f)));
        const c = checkSql(relPaths);
        if (c === 2) toolCode = 2;
        else if (c === 1 && toolCode === 0) toolCode = 1;
      }
    }
  }

  // Output findings
  for (const e of allFindings) {
    process.stderr.write(`${e.file}:${e.line}  ${e.what}  ${e.fix}\n`);
  }

  const designViolations = allFindings.length;
  let exitCode = toolCode;
  if (designViolations > 0) exitCode = 2;

  if (exitCode === 0) {
    process.stdout.write("design-lint: clean\n");
  } else if (exitCode === 2) {
    const files = new Set(allFindings.map((e) => e.file));
    process.stderr.write(
      `design-lint: ${designViolations} violation${designViolations !== 1 ? "s" : ""} in ` +
      `${files.size} file${files.size !== 1 ? "s" : ""}\n`
    );
  }

  process.exit(exitCode);
}

run();
