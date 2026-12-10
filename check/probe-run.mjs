/**
 * check/probe-run.mjs  — Step 7 proof runner
 *
 * Simulates exactly what Claude Code does on a PostToolUse hook:
 * pipes the hook JSON payload to .claude/hooks/lint.mjs via stdin.
 *
 * Usage:
 *   node check/probe-run.mjs web/src/probe.test.css
 *
 * Expected output when probe.test.css has a violation:
 *   exit 2 + error line on stderr
 * Expected output when probe.test.css is clean:
 *   exit 0 + "design-lint: clean" on stdout
 */

import { spawnSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.dirname(HERE);
const HOOK = path.join(REPO, ".claude", "hooks", "lint.mjs");

const target = process.argv[2] ?? path.join(REPO, "web", "src", "probe.test.css");
const absTarget = path.isAbsolute(target) ? target : path.resolve(REPO, target);

const payload = JSON.stringify({
  hook_event_name: "PostToolUse",
  tool_name: "Edit",
  tool_input: { file_path: absTarget },
});

process.stdout.write(`\nProbe: ${path.relative(REPO, absTarget)}\n`);
process.stdout.write(`Hook:  ${path.relative(REPO, HOOK)}\n`);
process.stdout.write(`JSON:  ${payload}\n\n`);

const run = spawnSync(process.execPath, [HOOK], {
  input: payload,
  cwd: REPO,
  encoding: "utf8",
  timeout: 30000,
});

if (run.stdout) process.stdout.write(run.stdout);
if (run.stderr) process.stderr.write(run.stderr);
process.stdout.write(`\nExit code: ${run.status ?? run.signal}\n`);
process.exit(run.status ?? 1);
