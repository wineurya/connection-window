#!/usr/bin/env python3
"""
design_lint.py: one checker for every repo. Rules fail; markdown only explains.

Configured per repo by `design-lint.toml` at the repo root. Vendored into each
repo at tools/design-lint/design_lint.py; the source is wineurya/design-lint.
Standard library only, Python 3.11+.

Core rules (level per repo in [rules]; "error" blocks commit, CI and Claude):
  color/off-palette     raw hex / rgb() / hsl() outside the token files
  type/eyebrow          tracked-out or all-caps text: positive letter-spacing,
                        text-transform: uppercase, small-caps, Tailwind
                        `uppercase` / `tracking-wide*`, eyebrow/kicker classes
  motion/transition-all `transition: all` / Tailwind `transition-all`
  motion/ease-in        `ease-in` on UI (use ease-out or ease-in-out)
  surface/gradient      any CSS gradient                       (off by default)
  copy/dash             em or en dashes in UI files            (off by default)
  prose/dash            em dashes in markdown (a comma, colon, period or parentheses reads better)
  prose/stock-word      stock AI words: delve, tapestry, testament, seamless, pivotal...
  prose/throat-clearing "Here's the thing", "Let that sink in", "It's worth noting"...
  prose/contrast        "not just X, but Y" / "it's not X, it's Y"
  prose/filler          filler adverbs: actually, simply, truly, genuinely...
                        (prose rules cover [prose] paths, by default every .md / .mdx;
                         fenced code, inline code and URLs are skipped)
  py/syntax             Python that does not compile
  py/fstring-sql        an f-string building SQL (injection risk)
  python/ruff           ruff check                (tool required, never skipped)
  python/ruff-format    ruff format --check
  sql/sqlfluff          sqlfluff lint             (tool required)
  shell/syntax          bash -n                   (bash required)
  shell/shellcheck      shellcheck                (tool required)
  tool/missing          a required tool is not installed
  data/private-path     a file matching [lint] private is tracked or staged
  extra/<name>          a repo's own checker, run as part of this one
  plus every [[rule]] in design-lint.toml (regex, per line)

Usage:
  design_lint.py [paths...]       check these files (none = the whole repo)
  design_lint.py --staged         files staged for commit (git pre-commit)
  design_lint.py --hook edit      Claude PostToolUse: file from stdin JSON
  design_lint.py --hook stop      Claude Stop: whole repo, blocks when dirty
  design_lint.py --ci             whole repo, GitHub annotations
  design_lint.py --baseline       record today's findings as known debt
  design_lint.py --install        point git at .githooks (pre-commit)
  design_lint.py --rules          list rules and their levels
  --json  --strict (warnings fail too)  --no-baseline  --version

Silence one line on purpose: `design-lint: ignore <rule-id> <reason>` (or the
older `design-lint-ignore <rule-id>`) in a comment on the line or the line
above. Or a [waivers] entry: "path:line rule-id" = "reason".

Exit: 0 clean, 2 violations, 1 the checker itself could not run.
"""

from __future__ import annotations

import ast
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

VERSION = "1.0.0"
CONFIG_NAME = "design-lint.toml"

UI_EXT = {
    ".css",
    ".scss",
    ".sass",
    ".less",
    ".html",
    ".htm",
    ".jsx",
    ".tsx",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".vue",
    ".svelte",
    ".astro",
    ".mdx",
}
STYLE_EXT = {".css", ".scss", ".sass", ".less"}
PY_EXT = {".py"}
SQL_EXT = {".sql"}
SH_EXT = {".sh", ".bash"}
PROSE_EXT = {".md", ".mdx", ".markdown"}

DEFAULT_EXCLUDE = [
    "**/node_modules/**",
    "**/dist/**",
    "**/build/**",
    "**/.next/**",
    "**/out/**",
    "**/.venv/**",
    "**/venv/**",
    "**/__pycache__/**",
    "**/.git/**",
    "**/coverage/**",
    "**/*.min.js",
    "**/*.min.css",
    "**/vendor/**",
    "**/.worktrees/**",
    "**/.claude/worktrees/**",
    "tools/design-lint/**",
]

CORE_RULES = {
    "color/off-palette": "error",
    "type/eyebrow": "error",
    "motion/transition-all": "error",
    "motion/ease-in": "error",
    "surface/gradient": "off",
    "copy/dash": "off",
    "prose/dash": "error",
    "prose/stock-word": "error",
    "prose/throat-clearing": "error",
    "prose/contrast": "error",
    "prose/filler": "error",
    "py/syntax": "error",
    "py/fstring-sql": "error",
    "python/ruff": "error",
    "python/ruff-format": "error",
    "sql/sqlfluff": "error",
    "shell/syntax": "error",
    "shell/shellcheck": "error",
    "tool/missing": "error",
    "data/private-path": "error",
}

# --------------------------------------------------------------------------- model


@dataclass
class Finding:
    path: str  # repo-relative, posix
    line: int
    rule: str
    level: str  # error | warn
    msg: str
    fix: str = ""
    text: str = ""  # the offending line, for fingerprints

    def fingerprint(self) -> str:
        norm = re.sub(r"\s+", " ", self.text.strip())
        return hashlib.sha1(f"{self.path}|{self.rule}|{norm}".encode(), usedforsecurity=False).hexdigest()[:16]

    def render(self) -> str:
        loc = f"{self.path}:{self.line}" if self.line else self.path
        fix = f" Fix: {self.fix}" if self.fix else ""
        return f"{loc}: {self.level} [{self.rule}] {self.msg}.{fix}"


@dataclass
class CustomRule:
    id: str
    level: str
    files: list[str]
    regex: re.Pattern
    message: str
    fix: str
    exclude: list[str] = field(default_factory=list)


@dataclass
class Extra:
    name: str
    command: list[str]
    files: list[str]
    pass_files: bool


class ConfigError(Exception):
    pass


# --------------------------------------------------------------------------- globs

_glob_cache: dict[str, re.Pattern] = {}


def glob_re(pattern: str) -> re.Pattern:
    if pattern in _glob_cache:
        return _glob_cache[pattern]
    i, out = 0, ["^"]
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif c == "*":
            out.append("[^/]*")
            i += 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        elif c == "{":
            j = pattern.find("}", i)
            if j == -1:
                out.append(re.escape(c))
                i += 1
            else:
                alts = pattern[i + 1 : j].split(",")
                out.append("(?:" + "|".join(re.escape(a) for a in alts) + ")")
                i = j + 1
        else:
            out.append(re.escape(c))
            i += 1
    out.append("$")
    rx = re.compile("".join(out))
    _glob_cache[pattern] = rx
    return rx


def matches(path: str, patterns: list[str]) -> bool:
    for pattern in patterns:
        pat = pattern.rstrip("/")
        if glob_re(pat).match(path) or (not any(ch in pat for ch in "*?{") and path.startswith(pat + "/")):
            return True
    return False


# --------------------------------------------------------------------------- config


class Config:
    def __init__(self, root: Path, data: dict):
        self.root = root
        lint = data.get("lint", {})
        self.include: list[str] = lint.get("include", ["**"])
        self.exclude: list[str] = DEFAULT_EXCLUDE + lint.get("exclude", [])
        self.ui_include: list[str] = lint.get("ui", self.include)
        self.baseline_path = root / lint.get("baseline", "design-lint.baseline.json")

        tokens = data.get("tokens", {})
        self.token_globs: list[str] = tokens.get("files", [])
        self.custom_props_are_tokens: bool = tokens.get("custom_properties_anywhere", False)
        self.private: list[str] = lint.get("private", [])
        self.allow_literals = {normalize_color(a) for a in tokens.get("allow", [])}
        self.allow_literals.discard(None)

        self.levels = dict(CORE_RULES)
        for k, v in data.get("rules", {}).items():
            if v not in ("error", "warn", "off"):
                raise ConfigError(f"[rules] {k} = {v!r}: use error, warn or off")
            self.levels[k] = v

        py = data.get("python", {})
        self.py_paths: list[str] = py.get("paths", ["**"])
        self.ruff = py.get("ruff", True)
        sql = data.get("sql", {})
        self.sql_paths: list[str] = sql.get("paths", ["**"])
        self.sqlfluff = sql.get("sqlfluff", True)
        self.sql_dialect = sql.get("dialect", "ansi")
        sh = data.get("shell", {})
        self.sh_paths: list[str] = sh.get("paths", ["**"])
        self.shellcheck = sh.get("shellcheck", True)
        prose = data.get("prose", {})
        self.prose_paths: list[str] = prose.get("paths", ["**/*.md", "**/*.mdx"])
        self.prose_exclude: list[str] = prose.get(
            "exclude",
            [
                "**/CHANGELOG.md",
                "**/LICENSE*",
                "**/vendor/**",
                "**/.agents/**",
                "**/.claude/skills/**",
                "**/skills/**/SKILL.md",
            ],
        )
        self.prose_allow = {w.lower() for w in prose.get("allow_words", [])}
        self.prose_extra = [w.lower() for w in prose.get("extra_words", [])]

        self.custom: list[CustomRule] = []
        for r in data.get("rule", []):
            for key in ("id", "pattern", "message"):
                if key not in r:
                    raise ConfigError(f"[[rule]] {r.get('id', '?')}: missing {key!r}")
            try:
                rx = re.compile(r["pattern"], re.IGNORECASE if r.get("ignore_case") else 0)
            except re.error as e:
                raise ConfigError(f"[[rule]] {r['id']}: bad pattern: {e}") from e
            level = r.get("level", "error")
            self.levels.setdefault(r["id"], level)
            self.custom.append(
                CustomRule(
                    r["id"], level, r.get("files", ["**"]), rx, r["message"], r.get("fix", ""), r.get("exclude", [])
                )
            )

        self.extras: list[Extra] = []
        for e in data.get("extra", []):
            cmd = e.get("command")
            if isinstance(cmd, str):
                cmd = cmd.split()
            if not cmd or "name" not in e:
                raise ConfigError("[[extra]] needs name and command")
            self.extras.append(Extra(e["name"], cmd, e.get("files", ["**"]), e.get("pass_files", False)))
            self.levels.setdefault(f"extra/{e['name']}", "error")

        self.waivers: dict[str, str] = {}
        for k, reason in data.get("waivers", {}).items():
            m = re.match(r"^(.+?):(\d+)\s+(\S+)$", k.strip())
            if not m:
                raise ConfigError(f'[waivers] {k!r}: use "path:line rule-id" = "reason"')
            self.waivers[f"{m.group(1)}:{m.group(2)} {m.group(3)}"] = reason

        self.token_files: list[str] = self._resolve_token_files()
        self.palette = self._load_palette()

    def level(self, rule: str) -> str:
        return self.levels.get(rule, "error")

    def in_scope(self, rel: str) -> bool:
        if matches(rel, self.exclude):
            return False
        return matches(rel, self.include) or self.is_prose(rel)

    def is_prose(self, rel: str) -> bool:
        """Markdown has its own scope ([prose] paths), so a root README is checked too."""
        return (
            Path(rel).suffix.lower() in PROSE_EXT
            and matches(rel, self.prose_paths)
            and not matches(rel, self.prose_exclude)
        )

    def _resolve_token_files(self) -> list[str]:
        out: list[str] = []
        for g in self.token_globs:
            if any(ch in g for ch in "*?{"):
                out += [r for r in git_files(self.root) if glob_re(g).match(r)]
            elif (self.root / g).exists():
                out.append(g)
            else:
                raise ConfigError(f"[tokens] files: {g} does not exist")
        return sorted(set(out))

    def _load_palette(self) -> dict[str, str]:
        """Colour literal -> token name, read from the token files' custom properties."""
        pal: dict[str, str] = {}
        for tf in self.token_files:
            p = self.root / tf
            for m in re.finditer(r"(--[\w-]+)\s*:\s*([^;}{]+)", p.read_text(encoding="utf-8", errors="replace")):
                for lit in COLOR_RE.findall(m.group(2)):
                    n = normalize_color(lit)
                    if n and n not in pal:
                        pal[n] = m.group(1)
        return pal


def find_root(start: Path) -> Path:
    for d in [start, *start.parents]:
        if (d / CONFIG_NAME).exists():
            return d
    try:
        top = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"], cwd=start, capture_output=True, text=True, check=True
        ).stdout.strip()
        return Path(top)
    except (subprocess.CalledProcessError, FileNotFoundError):
        return start


def load_config(root: Path) -> Config:
    p = root / CONFIG_NAME
    if not p.exists():
        raise ConfigError(f"no {CONFIG_NAME} at {root}")
    try:
        data = tomllib.loads(p.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{CONFIG_NAME}: {e}") from e
    return Config(root, data)


# --------------------------------------------------------------------------- colour

COLOR_RE = re.compile(
    r"(?<![\w&/])#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{4}|[0-9a-fA-F]{3})(?![\w-])"
    r"|\b(?:rgba?|hsla?|oklch|oklab|lab|lch)\(\s*[\d.]+[^)]*\)"
)


def normalize_color(lit: str) -> str | None:
    s = lit.strip().lower()
    if s.startswith("#"):
        h = s[1:]
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h)
        if len(h) == 8 and h.endswith("ff"):
            h = h[:6]
        return "#" + h
    if s in ("transparent", "currentcolor", "inherit"):
        return s
    return re.sub(r"\s+", "", s) if "(" in s else None


def hex_rgb(h: str) -> tuple[int, int, int] | None:
    if not h.startswith("#") or len(h) < 7:
        return None
    try:
        return int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)
    except ValueError:
        return None


def nearest_token(cfg: Config, lit: str) -> str:
    rgb = hex_rgb(normalize_color(lit) or "")
    best, dist = None, 1e9
    for val, name in cfg.palette.items():
        o = hex_rgb(val)
        if rgb and o:
            d = sum((a - b) ** 2 for a, b in zip(rgb, o, strict=False))
            if d < dist:
                best, dist = (name, val), d
    if best:
        return f"use var({best[0]}) ({best[1]})"
    if cfg.token_files:
        return f"use a custom property from {cfg.token_files[0]}, or add the colour there"
    return "use a design token instead of a raw colour"


# --------------------------------------------------------------------------- ignores

IGNORE_RE = re.compile(r"design-lint(?::\s*|-)ignore\s+([\w/,\s-]+)")


def ignored(lines: list[str], idx: int, rule: str) -> bool:
    for j in (idx, idx - 1):
        if 0 <= j < len(lines):
            m = IGNORE_RE.search(lines[j])
            if m:
                ids = re.split(r"[\s,]+", m.group(1).strip())
                if rule in ids or "all" in ids:
                    return True
    return False


# --------------------------------------------------------------------------- UI rules

LS_RE = re.compile(r"letter-spacing\s*:\s*([^;}\n\"']+)", re.IGNORECASE)
LS_JS_RE = re.compile(r"letterSpacing\s*:\s*['\"]?([^,'\"}\n]+)")
TT_RE = re.compile(r"text-transform\s*:\s*uppercase|textTransform\s*:\s*['\"]uppercase", re.IGNORECASE)
SMALLCAPS_RE = re.compile(
    r"font-variant(?:-caps)?\s*:\s*(?:all-)?small-caps|fontVariant(?:Caps)?\s*:\s*['\"](?:all-)?small-caps",
    re.IGNORECASE,
)
CLASS_ATTR_RE = re.compile(r"\bclass(?:Name)?\s*=\s*(?:\{?\s*[`'\"])([^`'\"]*)")
TW_EYEBROW_RE = re.compile(
    r"(?<![\w-])(?:uppercase|tracking-(?:wide|wider|widest)|tracking-\[\d*\.?\d+(?:em|px|rem)\])(?![\w-])"
)
EYEBROW_CLASS_RE = re.compile(
    r"(?<![\w-])(?:eyebrow|kicker|overline|pretitle|supertitle|overtitle)(?![\w])", re.IGNORECASE
)
TRANSITION_ALL_RE = re.compile(
    r"transition(?:-property)?\s*:\s*['\"]?all\b|(?<![\w-])transition-all(?![\w-])", re.IGNORECASE
)
EASE_IN_RE = re.compile(r"(?<![\w-])ease-in(?!-out)(?![\w-])|\bease(?:In|_in)\b(?!Out)")
GRADIENT_RE = re.compile(
    r"(?:repeating-)?(?:linear|radial|conic)-gradient\(|(?<![\w-])bg-gradient-to-|createLinearGradient|<linearGradient|<radialGradient"
)
DASH_RE = re.compile(r"[\u2014\u2013]")


def positive_spacing(value: str) -> bool:
    v = value.strip().lower()
    if v.startswith(("var(", "calc(", "-", "normal", "inherit", "initial", "unset")):
        return False
    m = re.match(r"^(\d*\.?\d+)\s*(em|rem|px|%|ch)?", v)
    return bool(m) and float(m.group(1)) > 0


def check_ui(cfg: Config, rel: str, lines: list[str]) -> list[Finding]:
    out: list[Finding] = []
    ext = Path(rel).suffix.lower()
    is_token_file = rel in cfg.token_files
    is_style = ext in STYLE_EXT

    def add(i, rule, msg, fix):
        lvl = cfg.level(rule)
        if lvl != "off" and not ignored(lines, i, rule):
            out.append(Finding(rel, i + 1, rule, lvl, msg, fix, lines[i]))

    in_block_comment = False
    for i, line in enumerate(lines):
        code = line
        # skip pure comment lines in CSS/JS (rules about comments are noise)
        stripped = line.strip()
        if in_block_comment:
            if "*/" in line:
                in_block_comment = False
            continue
        if stripped.startswith("/*") and "*/" not in stripped:
            in_block_comment = True
            continue
        if stripped.startswith(("//", "/*", "*", "<!--")):
            continue

        if not is_token_file and cfg.level("color/off-palette") != "off":
            for m in COLOR_RE.finditer(code):
                lit = m.group(0)
                if cfg.custom_props_are_tokens and re.match(r"^\s*--[\w-]+\s*:", code):
                    continue  # a token declaration: `--accent: #ff5a1f;`
                before = code[max(0, m.start() - 12) : m.start()]
                if lit.startswith("#") and re.search(
                    r"(?:href|to|id|for|xlink:href|hash)\s*=\s*\{?\s*['\"`]?$", before
                ):
                    continue  # an anchor like href="#add", not a colour
                n = normalize_color(lit)
                if n in cfg.allow_literals:
                    continue
                # a literal equal to a token value is still a raw colour outside the token file
                add(i, "color/off-palette", f"{lit} is a raw colour outside the token files", nearest_token(cfg, lit))

        for m in LS_RE.finditer(code):
            if positive_spacing(m.group(1)):
                add(
                    i,
                    "type/eyebrow",
                    f"letter-spacing: {m.group(1).strip()} tracks text out into eyebrow text",
                    "remove it; hierarchy comes from size, weight and colour, not tracking",
                )
        if not is_style:
            for m in LS_JS_RE.finditer(code):
                if positive_spacing(m.group(1)):
                    add(
                        i,
                        "type/eyebrow",
                        f"letterSpacing {m.group(1).strip()} tracks text out into eyebrow text",
                        "remove it; use sentence case and the type scale",
                    )
        if TT_RE.search(code):
            add(
                i,
                "type/eyebrow",
                "text-transform: uppercase sets text in capitals",
                "remove it and write the text in sentence case",
            )
        if SMALLCAPS_RE.search(code):
            add(i, "type/eyebrow", "small-caps sets text in capitals", "remove it; use sentence case")
        if not is_style:
            for cm in CLASS_ATTR_RE.finditer(code):
                for tw in TW_EYEBROW_RE.findall(cm.group(1)):
                    add(
                        i,
                        "type/eyebrow",
                        f"class `{tw}` makes eyebrow text",
                        "drop the class; use sentence case and tight tracking",
                    )
                for ec in EYEBROW_CLASS_RE.findall(cm.group(1)):
                    add(
                        i,
                        "type/eyebrow",
                        f"class `{ec}` names an eyebrow label",
                        "remove the label or make it a plain heading in sentence case",
                    )
        else:
            for ec in re.findall(r"\.(eyebrow|kicker|overline|pretitle|supertitle|overtitle)\b", code, re.IGNORECASE):
                add(i, "type/eyebrow", f"selector .{ec} styles eyebrow text", "remove the eyebrow style")

        if TRANSITION_ALL_RE.search(code):
            add(
                i,
                "motion/transition-all",
                "transition: all animates every property, including layout",
                "name the properties: transition: opacity 200ms, transform 200ms",
            )
        if EASE_IN_RE.search(code):
            add(
                i,
                "motion/ease-in",
                "ease-in starts slow, so UI feels laggy",
                "use ease-out for enters and responses, ease-in-out for moves",
            )
        if GRADIENT_RE.search(code):
            add(i, "surface/gradient", "a gradient", "use a flat token colour")
        if ext not in STYLE_EXT and DASH_RE.search(code):
            add(
                i,
                "copy/dash",
                "an em or en dash in UI copy",
                "use a comma, colon, period or parentheses; a hyphen for ranges",
            )
    return out


# --------------------------------------------------------------------------- python

# A SQL verb followed later by a clause word: "SELECT ... FROM", "UPDATE ... SET",
# "INSERT INTO", "DELETE FROM", "CREATE TABLE", "DROP TABLE", "ALTER TABLE".
SQL_VERB = re.compile(r"\b(SELECT|INSERT|UPDATE|DELETE|CREATE|DROP|ALTER)\b", re.IGNORECASE)
PLACEHOLDER_NAME = re.compile(r"placeholder|qmarks|marks$|^ph$|^qs$", re.IGNORECASE)
SQL_CLAUSE = re.compile(r"\b(FROM|INTO|SET|TABLE|VIEW|INDEX|WHERE)\b", re.IGNORECASE)


def check_python(cfg: Config, rel: str, text: str, lines: list[str]) -> list[Finding]:
    out: list[Finding] = []
    try:
        tree = ast.parse(text, filename=rel)
    except SyntaxError as e:
        lvl = cfg.level("py/syntax")
        if lvl != "off":
            ln = e.lineno or 1
            out.append(
                Finding(
                    rel,
                    ln,
                    "py/syntax",
                    lvl,
                    f"syntax error: {e.msg}",
                    "fix the syntax error at that line",
                    lines[ln - 1] if 0 < ln <= len(lines) else "",
                )
            )
        return out
    lvl = cfg.level("py/fstring-sql")
    if lvl == "off":
        return out
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr) and any(isinstance(v, ast.FormattedValue) for v in node.values):
            exprs = [v.value for v in node.values if isinstance(v, ast.FormattedValue)]
            if all(isinstance(e, ast.Name) and PLACEHOLDER_NAME.search(e.id) for e in exprs):
                continue  # `IN ({placeholders})` built from "?" marks: values still go as parameters
            const = "".join(v.value for v in node.values if isinstance(v, ast.Constant) and isinstance(v.value, str))
            verb = SQL_VERB.search(const)
            if verb and SQL_CLAUSE.search(const, verb.end()):
                idx = node.lineno - 1
                if not ignored(lines, idx, "py/fstring-sql"):
                    out.append(
                        Finding(
                            rel,
                            node.lineno,
                            "py/fstring-sql",
                            lvl,
                            "an f-string builds SQL, so values can inject SQL",
                            "pass values as query parameters (?, $1); check identifiers against a fixed allow-list",
                            lines[idx] if idx < len(lines) else "",
                        )
                    )
    return out


# --------------------------------------------------------------------------- tools


def resolve_tool(name: str) -> list[str] | None:
    """Find a CLI on PATH, in Python's scripts dirs, or as `python -m name`."""
    exe = shutil.which(name)
    if exe:
        return [exe]
    for scheme in {sysconfig.get_default_scheme(), f"{os.name}_user"}:
        try:
            d = Path(sysconfig.get_path("scripts", scheme))
        except KeyError:
            continue
        for cand in (d / name, d / f"{name}.exe"):
            if cand.exists():
                return [str(cand)]
    if name in ("ruff", "sqlfluff") and importlib.util.find_spec(name):
        return [sys.executable, "-m", name]
    if name == "bash" and os.name == "nt":
        for cand in (r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files (x86)\Git\bin\bash.exe"):
            if Path(cand).exists():
                return [cand]
    return None


INSTALL_HINT = {
    "ruff": "python -m pip install ruff",
    "sqlfluff": "python -m pip install sqlfluff",
    "shellcheck": "python -m pip install shellcheck-py",
    "bash": "install Git for Windows (Git Bash) or WSL",
}


def missing_tool(cfg: Config, tool: str, why: str) -> Finding:
    return Finding(
        tool,
        0,
        "tool/missing",
        cfg.level("tool/missing"),
        f"{tool} is required to check {why} but is not installed",
        INSTALL_HINT.get(tool, f"install {tool}"),
        tool,
    )


def run(cmd: list[str], cwd: Path, timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, check=False
    )


def line_of(cfg: Config, rel: str, n: int) -> str:
    try:
        return (cfg.root / rel).read_text(encoding="utf-8", errors="replace").splitlines()[n - 1]
    except (OSError, IndexError):
        return ""


def check_ruff(cfg: Config, rels: list[str]) -> list[Finding]:
    if not rels or not cfg.ruff:
        return []
    out: list[Finding] = []
    ruff = resolve_tool("ruff")
    if not ruff:
        return [missing_tool(cfg, "ruff", "Python")]
    lvl = cfg.level("python/ruff")
    if lvl != "off":
        r = run([*ruff, "check", "--output-format=json", "--no-fix", *rels], cfg.root)
        try:
            for d in json.loads(r.stdout or "[]"):
                rel = Path(d["filename"]).resolve().relative_to(cfg.root.resolve()).as_posix()
                ln = d.get("location", {}).get("row", 1)
                out.append(
                    Finding(
                        rel,
                        ln,
                        "python/ruff",
                        lvl,
                        f"{d['code']} {d['message']}",
                        "ruff check --fix " + rel if d.get("fix") else "edit the line as the message says",
                        line_of(cfg, rel, ln),
                    )
                )
        except (json.JSONDecodeError, ValueError, KeyError):
            if r.returncode not in (0, 1):
                out.append(
                    Finding(
                        "ruff",
                        0,
                        "python/ruff",
                        lvl,
                        f"ruff failed: {r.stderr.strip()[:300]}",
                        "run ruff check by hand",
                    )
                )
    lvl = cfg.level("python/ruff-format")
    if lvl != "off":
        r = run([*ruff, "format", "--check", *rels], cfg.root)
        for m in re.finditer(r"Would reformat:\s*(.+)", r.stdout + r.stderr):
            rel = Path(m.group(1).strip()).as_posix()
            out.append(Finding(rel, 0, "python/ruff-format", lvl, "not formatted", f"ruff format {rel}", "format"))
    return out


def check_sqlfluff(cfg: Config, rels: list[str]) -> list[Finding]:
    lvl = cfg.level("sql/sqlfluff")
    if not rels or not cfg.sqlfluff or lvl == "off":
        return []
    tool = resolve_tool("sqlfluff")
    if not tool:
        return [missing_tool(cfg, "sqlfluff", "SQL")]
    r = run([*tool, "lint", "--format", "json", "--dialect", cfg.sql_dialect, "--nofail", *rels], cfg.root, 600)
    out: list[Finding] = []
    try:
        for f in json.loads(r.stdout or "[]"):
            rel = Path(f["filepath"]).as_posix()
            for v in f.get("violations", []):
                ln = v.get("start_line_no") or v.get("line_no") or 1
                out.append(
                    Finding(
                        rel,
                        ln,
                        "sql/sqlfluff",
                        lvl,
                        f"{v.get('code')} {v.get('description')}",
                        f"sqlfluff fix --dialect {cfg.sql_dialect} {rel}",
                        line_of(cfg, rel, ln),
                    )
                )
    except (json.JSONDecodeError, KeyError):
        out.append(
            Finding(
                "sqlfluff",
                0,
                "sql/sqlfluff",
                lvl,
                f"sqlfluff failed: {(r.stderr or r.stdout).strip()[:300]}",
                "run sqlfluff lint by hand",
            )
        )
    return out


def check_shell(cfg: Config, rels: list[str]) -> list[Finding]:
    if not rels:
        return []
    out: list[Finding] = []
    lvl = cfg.level("shell/syntax")
    bash = resolve_tool("bash")
    if lvl != "off":
        if not bash:
            out.append(missing_tool(cfg, "bash", "shell scripts"))
        else:
            for rel in rels:
                r = run([*bash, "-n", rel], cfg.root, 30)
                if r.returncode != 0:
                    for ln_txt in (r.stderr.strip() or "syntax error").splitlines():
                        m = re.search(r"line (\d+):\s*(.+)$", ln_txt)
                        ln = int(m.group(1)) if m else 1
                        out.append(
                            Finding(
                                rel,
                                ln,
                                "shell/syntax",
                                lvl,
                                (m.group(2) if m else ln_txt).strip(),
                                "fix the bash syntax error",
                                line_of(cfg, rel, ln),
                            )
                        )
    lvl = cfg.level("shell/shellcheck")
    if lvl != "off" and cfg.shellcheck:
        sc = resolve_tool("shellcheck")
        if not sc:
            out.append(missing_tool(cfg, "shellcheck", "shell scripts"))
        else:
            r = run([*sc, "--format=gcc", *rels], cfg.root, 120)
            for m in re.finditer(r"^(.+?):(\d+):\d+:\s*(error|warning|note):\s*(.+)$", r.stdout, re.MULTILINE):
                if m.group(3) == "note":
                    continue
                rel = Path(m.group(1)).as_posix()
                ln = int(m.group(2))
                out.append(
                    Finding(
                        rel,
                        ln,
                        "shell/shellcheck",
                        lvl,
                        m.group(4).strip(),
                        "see the SC code at https://www.shellcheck.net/wiki/",
                        line_of(cfg, rel, ln),
                    )
                )
    return out


# --------------------------------------------------------------------------- prose
# The checkable part of the humanizer / stop-slop / no-ai-slop skills. Taste stays with the skills.

STOCK_WORDS = [
    "delve",
    "delves",
    "delved",
    "delving",
    "tapestry",
    "testament",
    "seamless",
    "seamlessly",
    "pivotal",
    "intricate",
    "intricacies",
    "meticulous",
    "meticulously",
    "showcase",
    "showcases",
    "showcased",
    "showcasing",
    "underscore",
    "underscores",
    "underscored",
    "bolster",
    "bolstered",
    "garner",
    "garnered",
    "vibrant",
    "game-changer",
    "game-changing",
    "cutting-edge",
    "best-in-class",
    "world-class",
    "leverage",
    "leverages",
    "leveraged",
    "leveraging",
    "deep dive",
    "lean into",
    "double down",
    "circle back",
    "moving forward",
    "interplay",
    "realm",
    "embark",
    "embarks",
]
THROAT_CLEARING = re.compile(
    r"\b(here'?s the thing|here'?s (?:what|why|how|this|that)\b|let me be clear|the truth is|"
    r"the uncomfortable truth|it turns out|let that sink in|make no mistake|full stop\.|"
    r"it'?s worth noting|it is worth noting|at its core|at the end of the day|in today'?s)\b",
    re.IGNORECASE,
)
CONTRAST = re.compile(
    r"\bnot (?:just|only|merely|simply) [^.;:!?]{1,80}?,? but\b"
    r"|\b(?:it'?s|it is|this is|that'?s|isn'?t|is not) not [^.;:!?]{1,60}?[,;] (?:it'?s|it is|but)\b"
    r"|\b(?:isn'?t|is not|aren'?t|are not) [^.;:!?]{1,60}?[,;] (?:it'?s|it is|they'?re|they are)\b",
    re.IGNORECASE,
)
FILLER = [
    "actually",
    "simply",
    "truly",
    "genuinely",
    "honestly",
    "literally",
    "fundamentally",
    "inherently",
    "interestingly",
    "importantly",
    "crucially",
    "really",
]
INLINE_CODE = re.compile(r"`[^`]*`")
URL_OR_LINK = re.compile(r"\]\([^)]*\)|https?://\S+|<[^>]+>")
SPACED_EN_DASH = re.compile(r"\s\u2013\s")
# A word in quotes is mentioned, not used: "delve" in a style guide is fine.
QUOTED = re.compile(r"\"[^\"\n]{1,80}\"|\u201c[^\u201d\n]{1,80}\u201d")


def word_re(words: list[str]) -> re.Pattern | None:
    if not words:
        return None
    alts = sorted({re.escape(w).replace(r"\ ", r"\s+") for w in words}, key=len, reverse=True)
    return re.compile(r"(?<![\w-])(" + "|".join(alts) + r")(?![\w-])", re.IGNORECASE)


def check_prose(cfg: Config, rel: str, lines: list[str]) -> list[Finding]:
    out: list[Finding] = []
    stock = word_re([w for w in STOCK_WORDS + cfg.prose_extra if w not in cfg.prose_allow])
    filler = word_re([w for w in FILLER if w not in cfg.prose_allow])

    def add(i: int, rule: str, msg: str, fix: str) -> None:
        lvl = cfg.level(rule)
        if lvl != "off" and not ignored(lines, i, rule):
            out.append(Finding(rel, i + 1, rule, lvl, msg, fix, lines[i]))

    in_fence = False
    in_front = bool(lines) and lines[0].strip() == "---"
    for i, line in enumerate(lines):
        stripped = line.strip()
        if in_front:
            if i > 0 and stripped == "---":
                in_front = False
            continue
        if stripped.startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        # Code, comments and quotes (other people's words) are left alone.
        if in_fence or line.startswith(("    ", "\t")) or stripped.startswith(("<!--", ">")):
            continue
        text = QUOTED.sub(" ", URL_OR_LINK.sub(" ", INLINE_CODE.sub(" ", line)))
        if "\u2014" in text or SPACED_EN_DASH.search(text):
            add(i, "prose/dash", "an em dash", "use a comma, colon, period or parentheses")
        if stock:
            for m in stock.finditer(text):
                add(
                    i,
                    "prose/stock-word",
                    f'"{m.group(1)}" is a stock AI word',
                    "say the plain thing: use, show, important, smooth, explore",
                )
        m = THROAT_CLEARING.search(text)
        if m:
            add(
                i,
                "prose/throat-clearing",
                f'"{m.group(1)}" clears the throat before the point',
                "delete it and state the point",
            )
        m = CONTRAST.search(text)
        if m:
            add(
                i,
                "prose/contrast",
                f'"{m.group(0).strip()}" sets up a not-X-but-Y contrast',
                "state what it is, directly",
            )
        if filler:
            for m in filler.finditer(text):
                add(i, "prose/filler", f'"{m.group(1)}" is filler', "delete it")
    return out


def check_custom(cfg: Config, rel: str, lines: list[str]) -> list[Finding]:
    out: list[Finding] = []
    for r in cfg.custom:
        lvl = cfg.level(r.id)
        if lvl == "off" or not matches(rel, r.files) or (r.exclude and matches(rel, r.exclude)):
            continue
        for i, line in enumerate(lines):
            if r.regex.search(line) and not ignored(lines, i, r.id):
                out.append(Finding(rel, i + 1, r.id, lvl, r.message, r.fix, line))
    return out


def run_extras(cfg: Config, rels: list[str] | None) -> list[Finding]:
    out: list[Finding] = []
    for e in cfg.extras:
        rule = f"extra/{e.name}"
        lvl = cfg.level(rule)
        if lvl == "off":
            continue
        targets = None
        if rels is not None:
            targets = [r for r in rels if matches(r, e.files)]
            if not targets:
                continue
        cmd = list(e.command)
        exe = shutil.which(cmd[0])
        if not exe:
            out.append(missing_tool(cfg, cmd[0], f"extra check {e.name}"))
            continue
        cmd[0] = exe
        if targets and e.pass_files:
            cmd += targets
        r = run(cmd, cfg.root, 600)
        if r.returncode != 0:
            text = (r.stderr.strip() + "\n" + r.stdout.strip()).strip()
            body = [ln for ln in text.splitlines() if ln.strip()]
            for ln_txt in body[:200]:
                m = re.match(r"^([\w./@ -]+?\.[\w]+):(\d+)[:\s]\s*(.*)$", ln_txt.strip())
                if m:
                    out.append(Finding(m.group(1), int(m.group(2)), rule, lvl, m.group(3).strip(), "", m.group(3)))
            if not any(f.rule == rule for f in out):
                out.append(
                    Finding(
                        " ".join(e.command),
                        0,
                        rule,
                        lvl,
                        f"exited {r.returncode}: " + " | ".join(body[-5:])[:600],
                        "run it by hand and fix what it reports",
                        "exit",
                    )
                )
    return out


# --------------------------------------------------------------------------- files


def git_files(root: Path) -> list[str]:
    try:
        r = subprocess.run(
            ["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=root, capture_output=True, check=True
        )
        return [p for p in r.stdout.decode("utf-8", "replace").split("\0") if p]
    except (subprocess.CalledProcessError, FileNotFoundError):
        return [p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()]


def staged_files(root: Path) -> list[str]:
    r = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"],
        cwd=root,
        capture_output=True,
        check=True,
    )
    return [p for p in r.stdout.decode("utf-8", "replace").split("\0") if p]


def to_rel(root: Path, p: str) -> str | None:
    pp = Path(p)
    if not pp.is_absolute():
        pp = Path.cwd() / pp
    try:
        return pp.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None


def check_files(cfg: Config, rels: list[str], full: bool) -> list[Finding]:
    findings: list[Finding] = []
    lvl = cfg.level("data/private-path")
    if cfg.private and lvl != "off":
        for rel in rels:
            if matches(rel, cfg.private):
                findings.append(
                    Finding(
                        rel,
                        0,
                        "data/private-path",
                        lvl,
                        "a private file is tracked or about to be committed",
                        f"git rm --cached {rel} and add it to .gitignore",
                        rel,
                    )
                )
    py, sql, sh = [], [], []
    for rel in rels:
        if not cfg.in_scope(rel):
            continue
        path = cfg.root / rel
        if not path.is_file():
            continue
        ext = path.suffix.lower()
        if ext not in UI_EXT | PY_EXT | SQL_EXT | SH_EXT | PROSE_EXT and not cfg.custom:
            continue
        try:
            text = path.read_text(encoding="utf-8-sig")
        except (UnicodeDecodeError, OSError):
            continue
        lines = text.splitlines()
        if ext in UI_EXT and matches(rel, cfg.ui_include):
            findings += check_ui(cfg, rel, lines)
        if cfg.is_prose(rel):
            findings += check_prose(cfg, rel, lines)
        if ext in PY_EXT and matches(rel, cfg.py_paths):
            findings += check_python(cfg, rel, text, lines)
            py.append(rel)
        if ext in SQL_EXT and matches(rel, cfg.sql_paths):
            sql.append(rel)
        if ext in SH_EXT and matches(rel, cfg.sh_paths):
            sh.append(rel)
        findings += check_custom(cfg, rel, lines)
    findings += check_ruff(cfg, py)
    findings += check_sqlfluff(cfg, sql)
    findings += check_shell(cfg, sh)
    findings += run_extras(cfg, None if full else rels)
    return findings


# --------------------------------------------------------------------------- waivers / baseline


def apply_waivers(cfg: Config, findings: list[Finding], use_baseline: bool) -> tuple[list[Finding], int]:
    base: dict[str, int] = {}
    if use_baseline and cfg.baseline_path.exists():
        try:
            base = dict(json.loads(cfg.baseline_path.read_text(encoding="utf-8")).get("findings", {}))
        except (json.JSONDecodeError, OSError):
            base = {}
    kept, known = [], 0
    for f in findings:
        if f"{f.path}:{f.line} {f.rule}" in cfg.waivers:
            continue
        fp = f.fingerprint()
        if base.get(fp, 0) > 0 and f.rule != "tool/missing":
            base[fp] -= 1
            known += 1
            continue
        kept.append(f)
    return kept, known


def head_findings(cfg: Config) -> list[Finding]:
    """Findings in the committed tree (HEAD), so the baseline also covers what CI sees."""

    def in_head(path: str) -> bool:
        return (
            subprocess.run(
                ["git", "cat-file", "-e", f"HEAD:{path}"], cwd=cfg.root, capture_output=True, check=False
            ).returncode
            == 0
        )

    if (
        subprocess.run(
            ["git", "rev-parse", "--verify", "-q", "HEAD"], cwd=cfg.root, capture_output=True, check=False
        ).returncode
        != 0
    ):
        return []  # no commits yet
    specs: set[str] = set()
    for g in cfg.include:
        prefix = re.split(r"[*?{]", g, maxsplit=1)[0].rstrip("/")
        while prefix and not in_head(prefix):
            prefix = prefix.rsplit("/", 1)[0] if "/" in prefix else ""
        if not prefix:
            specs = {"."}
            break
        specs.add(prefix)
    if "." not in specs:
        specs |= {
            f
            for f in (
                "pyproject.toml",
                "ruff.toml",
                ".ruff.toml",
                ".sqlfluff",
                "setup.cfg",
                "tox.ini",
                ".gitignore",
                "package.json",
            )
            if in_head(f)
        }
        specs |= {t for t in cfg.token_files if in_head(t)}
    r = subprocess.run(
        ["git", "archive", "--format=tar", "HEAD", "--", *sorted(specs)], cwd=cfg.root, capture_output=True, check=False
    )
    if r.returncode != 0:
        return []
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        with tarfile.open(fileobj=io.BytesIO(r.stdout)) as tf:
            tf.extractall(tmp, filter="data")
        shutil.copyfile(cfg.root / CONFIG_NAME, tmp / CONFIG_NAME)
        for t in cfg.token_files:
            if not (tmp / t).exists() and (cfg.root / t).exists():
                (tmp / t).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(cfg.root / t, tmp / t)
        subprocess.run(["git", "init", "-q"], cwd=tmp, check=True)
        hcfg = load_config(tmp)
        return check_files(hcfg, git_files(tmp), full=True)


def write_baseline(cfg: Config, *runs: list[Finding]) -> int:
    """Record findings as known debt. Across runs (working copy, HEAD) keep the most of each."""
    counts: dict[str, int] = {}
    rule_of: dict[str, str] = {}
    for findings in runs:
        run_counts: dict[str, int] = {}
        for f in findings:
            if f.rule == "tool/missing" or f"{f.path}:{f.line} {f.rule}" in cfg.waivers:
                continue
            fp = f.fingerprint()
            run_counts[fp] = run_counts.get(fp, 0) + 1
            rule_of[fp] = f.rule
        for fp, n in run_counts.items():
            counts[fp] = max(counts.get(fp, 0), n)
    by_rule: dict[str, int] = {}
    for fp, n in counts.items():
        by_rule[rule_of[fp]] = by_rule.get(rule_of[fp], 0) + n
    data = {
        "about": "Known debt recorded by design_lint.py --baseline, from the working copy and from HEAD. "
        "Each entry lets one existing finding through; new findings still fail. "
        "Shrink it, never grow it by hand.",
        "version": VERSION,
        "by_rule": dict(sorted(by_rule.items())),
        "findings": dict(sorted(counts.items())),
    }
    cfg.baseline_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return sum(counts.values())


# --------------------------------------------------------------------------- install

# Finds a real Python 3.11+ (on Windows `python3` can be the Store stub).
PY_FIND = """for c in python3 python py; do
  if command -v "$c" >/dev/null 2>&1 &&
    "$c" -c "import sys; sys.exit(sys.version_info < (3, 11))" 2>/dev/null; then PY=$c; break; fi
done
[ -n "$PY" ] || { echo "design-lint: Python 3.11+ not found, commit blocked" >&2; exit 1; }
"""
PRE_COMMIT = (
    "#!/bin/sh\n# design-lint: block commits with lint violations (design_lint.py --install)\n"
    + PY_FIND
    + 'exec "$PY" tools/design-lint/design_lint.py --staged\n'
)
APPEND = (
    "\n# design-lint (added by design_lint.py --install)\n"
    + PY_FIND
    + '"$PY" tools/design-lint/design_lint.py --staged || exit 1\n'
)


def install(root: Path) -> int:
    hooks = root / ".githooks"
    hooks.mkdir(exist_ok=True)
    pc = hooks / "pre-commit"
    if pc.exists() and "design_lint.py" not in pc.read_text(encoding="utf-8"):
        body = pc.read_text(encoding="utf-8").rstrip("\n")
        # an existing hook that ends in `exit 0` would skip us: insert before a final exit
        if body.endswith("exit 0"):
            body = body[: -len("exit 0")].rstrip("\n")
            pc.write_text(body + "\n" + APPEND + "exit 0\n", encoding="utf-8", newline="\n")
        else:
            pc.write_text(body + "\n" + APPEND, encoding="utf-8", newline="\n")
    elif not pc.exists():
        pc.write_text(PRE_COMMIT, encoding="utf-8", newline="\n")
    with contextlib.suppress(OSError):
        os.chmod(pc, 0o755)  # noqa: S103 a git hook must be executable
    subprocess.run(["git", "config", "core.hooksPath", ".githooks"], cwd=root, check=True)
    print(f"design-lint: git hooks at {hooks.relative_to(root).as_posix()} (core.hooksPath set)")
    return 0


# --------------------------------------------------------------------------- main


def report(findings: list[Finding], known: int, as_json: bool, ci: bool, stream) -> None:
    if as_json:
        print(json.dumps([f.__dict__ for f in findings], indent=2))
        return
    for f in sorted(findings, key=lambda f: (f.path, f.line, f.rule)):
        print(f.render(), file=stream)
        if ci and f.level == "error":
            print(f"::error file={f.path},line={max(f.line, 1)},title={f.rule}::{f.msg}. {f.fix}", file=sys.stdout)


def main(argv: list[str]) -> int:
    args = [a for a in argv if not a.startswith("--")]
    flags = {a for a in argv if a.startswith("--")}
    hook = None
    if "--hook" in argv:
        i = argv.index("--hook")
        hook = argv[i + 1] if i + 1 < len(argv) else "edit"
        args = [a for a in args if a != hook]
    if "--version" in flags:
        print(f"design-lint {VERSION}")
        return 0

    stdin_payload = {}
    if hook:
        try:
            raw = sys.stdin.read()
            stdin_payload = json.loads(raw) if raw.strip() else {}
        except (json.JSONDecodeError, OSError):
            stdin_payload = {}

    start = Path(stdin_payload.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    root = find_root(start)
    if "--install" in flags:
        return install(root)
    try:
        cfg = load_config(root)
    except ConfigError as e:
        print(f"design-lint: config error: {e}", file=sys.stderr)
        return 1

    if "--rules" in flags:
        for rule, lvl in sorted(cfg.levels.items()):
            print(f"{lvl:5}  {rule}")
        return 0

    full = False
    if hook == "edit":
        ti = stdin_payload.get("tool_input", {}) or {}
        fp = ti.get("file_path") or ti.get("notebook_path") or ti.get("path")
        rel = to_rel(root, fp) if fp else None
        if not rel or not cfg.in_scope(rel):
            return 0
        rels = [rel]
    elif hook == "stop" or "--ci" in flags or "--baseline" in flags or (not args and "--staged" not in flags):
        rels, full = git_files(root), True
    elif "--staged" in flags:
        rels = staged_files(root)
    else:
        rels = [r for r in (to_rel(root, a) for a in args) if r]
        # explicit paths outside the root: check them as given, relative to root
        for a in args:
            if to_rel(root, a) is None and Path(a).exists():
                rels.append(os.path.relpath(Path(a).resolve(), root.resolve()).replace(os.sep, "/"))

    try:
        findings = check_files(cfg, rels, full)
    except subprocess.TimeoutExpired as e:
        print(f"design-lint: a tool timed out: {e.cmd}", file=sys.stderr)
        return 1

    if "--baseline" in flags:
        n = write_baseline(cfg, findings, head_findings(cfg))
        print(f"design-lint: baseline written, {n} known finding(s) in {cfg.baseline_path.name}")
        missing = [f for f in findings if f.rule == "tool/missing"]
        for f in missing:
            print(f.render(), file=sys.stderr)
        return 2 if missing else 0

    findings, known = apply_waivers(cfg, findings, "--no-baseline" not in flags)
    strict = "--strict" in flags
    failing = [f for f in findings if f.level == "error" or strict]
    stream = sys.stderr
    report(findings, known, "--json" in flags, "--ci" in flags, stream)

    known_note = f" ({known} known, in {cfg.baseline_path.name})" if known else ""
    if not failing:
        warns = len(findings)
        print(f"design-lint: clean{known_note}" + (f", {warns} warning(s)" if warns else ""), file=sys.stderr)
        return 0
    n_files = len({f.path for f in failing})
    print(f"design-lint: {len(failing)} violation(s) in {n_files} file(s){known_note}", file=stream)
    if hook == "stop":
        print(
            "design-lint: you cannot finish with violations. Fix each one, or if it is deliberate, "
            "add `design-lint: ignore <rule-id> <reason>` on that line. If a tool is missing, install it.",
            file=stream,
        )
    elif hook == "edit":
        print("design-lint: fix these in the file you just edited before moving on.", file=stream)
    elif "--staged" in flags:
        print("design-lint: commit blocked. Fix the findings above, then commit again.", file=stream)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(1)
