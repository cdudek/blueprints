// Pure text helpers shared by the checks: directives, the server-only marker, import specifiers,
// the ci-local config. No I/O, so the tests feed them strings.

/** Remove leading whitespace and comments, so the first real statement is at the start. */
export function stripLeading(text) {
  let s = text;
  for (;;) {
    const next = s
      .replace(/^\s+/, "")
      .replace(/^\/\/[^\n]*/, "")
      .replace(/^\/\*[\s\S]*?\*\//, "");
    if (next === s) return s;
    s = next;
  }
}

/** True when `name` is in the directive prologue: the string statements before any other code. */
export function hasDirective(text, name) {
  let s = stripLeading(text);
  for (;;) {
    const m = /^(["'])([^"'\n]*)\1\s*;?/.exec(s);
    if (!m) return false;
    if (m[2] === name) return true;
    s = stripLeading(s.slice(m[0].length));
  }
}

/** The server-only marker is the first statement (NEXT-STR-3), not just somewhere in the file. */
export const startsWithServerOnly = (text) =>
  /^import\s+(["'])server-only\1\s*;?/.test(stripLeading(text));

/**
 * Every module a file pulls in: imports, re-exports (`export * from`, `export { a } from`), side
 * effect imports, dynamic imports and require. `type` is true for `import type` and `export type`.
 */
export function moduleRefs(text) {
  const code = text.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:])\/\/[^\n]*/g, "$1");
  const found = new Map();
  const patterns = [
    /\b(?:import|export)\b[^"'`;]*?\bfrom\s*(["'])([^"'\n]+)\1/g,
    /\bimport\s*(["'])([^"'\n]+)\1/g,
    /\bimport\s*\(\s*(["'])([^"'\n]+)\1\s*\)/g,
    /\brequire\s*\(\s*(["'])([^"'\n]+)\1\s*\)/g,
  ];
  for (const re of patterns)
    for (const m of code.matchAll(re)) {
      const type = /^(?:import|export)\s+type\b/.test(m[0]);
      const key = `${m[2]}|${type}`;
      if (!found.has(key)) found.set(key, { spec: m[2], type });
    }
  return [...found.values()];
}

/** Module specifiers a file imports, re-exports, requires or loads dynamically. */
export const specifiers = (text) => [...new Set(moduleRefs(text).map((r) => r.spec))];

/** `@scope/name/sub` -> `@scope/name`, `name/sub` -> `name`, `node:fs` -> `node:fs`. */
export function packageName(specifier) {
  if (specifier.startsWith("node:")) return specifier;
  const parts = specifier.split("/");
  return specifier.startsWith("@") ? parts.slice(0, 2).join("/") : parts[0];
}

/**
 * Parse `NAME=(...)` of a bash array outside comments: bare words and single or double quoted
 * strings. Returns null when the array is absent.
 */
export function bashArray(text, name) {
  const code = text
    .split("\n")
    .filter((l) => !/^\s*#/.test(l))
    .join("\n");
  const start = new RegExp(`^\\s*${name}=\\(`, "m").exec(code);
  if (!start) return null;
  const items = [];
  let i = start.index + start[0].length;
  while (i < code.length) {
    const c = code[i];
    if (c === ")") return items;
    if (/\s/.test(c)) {
      i += 1;
    } else if (c === "#") {
      i = code.indexOf("\n", i) < 0 ? code.length : code.indexOf("\n", i);
    } else if (c === "'" || c === '"') {
      const end = code.indexOf(c, i + 1);
      if (end < 0) return items;
      items.push(code.slice(i + 1, end));
      i = end + 1;
    } else {
      let j = i;
      while (j < code.length && !/[\s)]/.test(code[j])) j += 1;
      items.push(code.slice(i, j));
      i = j;
    }
  }
  return items;
}

/** Resolve a gate command (`pnpm run build`, `npm test`, `next build`) to the text it runs. */
export function resolveCommand(command, scripts) {
  const m =
    /^\s*(?:pnpm|npm|yarn|bun)(?:\s+run)?\s+([\w:.-]+)/.exec(command) ??
    /^\s*(?:pnpm|npm|yarn|bun)\s+(?:exec|x)\s+(.*)$/.exec(command);
  const script = m && scripts?.[m[1]];
  return typeof script === "string" ? `${command} ${script}` : command;
}

/** Does the repo's own ci-local config run a production build (NEXT-ARCH-6)? */
export function gateRunsBuild(ciLocalText, scripts) {
  const names = bashArray(ciLocalText ?? "", "CHECK_NAMES");
  const commands = bashArray(ciLocalText ?? "", "CHECK_COMMANDS");
  if (!names || !commands) return false;
  return commands.some((c) => /\bnext\s+build\b/.test(resolveCommand(c, scripts)));
}
