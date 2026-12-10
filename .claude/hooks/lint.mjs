/**
 * .claude/hooks/lint.mjs  — Claude Code lint hook for Connection Window
 *
 * Wired in .claude/settings.json for two events:
 *
 *   PostToolUse (Edit|Write|MultiEdit)
 *     Reads tool_input.file_path from stdin JSON.
 *     For web/ files  → runs check/check.mjs on that one file (design checks).
 *     For .py files   → runs ruff check + ruff format --check on that file.
 *     For .sql files  → runs sqlfluff lint on that file.
 *     Exits 2 when any violation is found, so Claude Code feeds the fix back
 *     to the model in the same turn.
 *
 *   Stop
 *     Runs npm run lint from web/ (which calls node ../check/check.mjs for the
 *     full scan: design + ruff + sqlfluff). Exits 2 when the design lint finds
 *     violations. If ruff or sqlfluff is not installed the check exits 1 (shown,
 *     not blocking) and prints the install command.
 *     Honours stop_hook_active so it can never loop.
 *
 * Never blocks for its own failures: an error in this script exits 1 (shown, not
 * blocking). Plain Node, no packages.
 */

import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url)); // .claude/hooks/
const DOTCLAUDE = path.dirname(HERE);                       // .claude/
const REPO = path.dirname(DOTCLAUDE);                       // repo root
const CHECKER = path.join(REPO, "check", "check.mjs");

function readInput() {
  try {
    return JSON.parse(fs.readFileSync(0, "utf8") || "{}");
  } catch {
    return {};
  }
}

const input = readInput();
const event = input.hook_event_name ?? "";
const projectDir = process.env.CLAUDE_PROJECT_DIR ?? input.cwd ?? REPO;
const tail = (text, n) => (text ?? "").trimEnd().split("\n").slice(-n).join("\n");

function afterEdit() {
  const filePath = input.tool_input?.file_path;
  if (!filePath) return 0;
  const absFile = path.isAbsolute(filePath)
    ? filePath
    : path.resolve(projectDir, filePath);
  if (!fs.existsSync(absFile)) return 0;
  if (!fs.existsSync(CHECKER)) {
    process.stderr.write("lint hook: check/check.mjs not found — run setup first. Not blocking.\n");
    return 1;
  }
  const run = spawnSync(process.execPath, [CHECKER, absFile], {
    cwd: REPO, encoding: "utf8", timeout: 25000,
  });
  if (run.status === 2) {
    process.stderr.write(
      `Lint after edit to ${path.relative(REPO, absFile)}:\n${run.stderr ?? ""}`
    );
    return 2;
  }
  if (run.status !== 0 && run.status !== null) {
    process.stderr.write(
      `lint hook: checker exited ${run.status ?? run.signal}. Not blocking.\n` +
      `${tail(run.stderr, 10)}\n`
    );
    return 1;
  }
  return 0;
}

function beforeStop() {
  if (input.stop_hook_active) return 0;
  if (!fs.existsSync(CHECKER)) {
    process.stderr.write("lint hook: check/check.mjs not found. Not blocking.\n");
    return 1;
  }
  const webDir = path.join(REPO, "web");
  const pkg = path.join(webDir, "package.json");
  let run;
  if (fs.existsSync(pkg)) {
    // Run via npm run lint from web/ (calls node ../check/check.mjs)
    run = spawnSync("npm", ["run", "--silent", "lint"], {
      cwd: webDir, encoding: "utf8", shell: true, timeout: 110000,
    });
  } else {
    // Fallback: call checker directly
    run = spawnSync(process.execPath, [CHECKER], {
      cwd: REPO, encoding: "utf8", timeout: 110000,
    });
  }
  if (run.error || run.status === null) {
    process.stderr.write(
      `lint hook: could not run lint (${run.error?.message ?? run.signal}). Not blocking.\n`
    );
    return 1;
  }
  if (run.status === 0) return 0;
  const stderr = run.stderr ?? "";
  const stdout = run.stdout ?? "";
  if (/design-lint: \d+ violation/.test(stderr)) {
    process.stderr.write(
      `Stop check: design violations found — fix before stopping.\n${tail(stderr, 60)}\n`
    );
    return 2;
  }
  if (/design-lint: /.test(stderr) && !/design-lint: clean/.test(stdout)) {
    process.stderr.write(`lint hook: checker had a problem. Not blocking.\n${tail(stderr, 10)}\n`);
    return 1;
  }
  if (run.status === 2) {
    process.stderr.write(
      `Stop check: lint found violations (exit 2) — fix before stopping.\n` +
      `${tail(`${stdout}\n${stderr}`, 60)}\n`
    );
    return 2;
  }
  return 0;
}

let code = 0;
try {
  if (event === "Stop" || event === "SubagentStop") code = beforeStop();
  else code = afterEdit();
} catch (e) {
  process.stderr.write(`lint hook: ${e?.message ?? e}. Not blocking.\n`);
  code = 1;
}
process.exit(code);
