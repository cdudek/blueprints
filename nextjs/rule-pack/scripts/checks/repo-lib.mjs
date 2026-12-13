// Pure repo-shape rules: file layout and toolchain config. No I/O: repo-check.mjs feeds it the file
// list, a reader, the policy and the effective TypeScript options; repo-lib.test.mjs feeds it
// fixtures. Each rule is written from its text in the blueprint; folders come from the policy.
import { areaPaths, within } from "./scope-lib.mjs";
import { gateRunsBuild } from "./text-lib.mjs";

const JUNK = ["utils", "helpers", "hooks", "types", "lib", "common"];
const isTest = (p) => /\.(test|spec)\.[jt]sx?$/.test(p);
const isSource = (p) => /\.[jt]sx?$/.test(p) && !isTest(p);
const dirOf = (p) => p.slice(0, p.lastIndexOf("/") + 1);

/**
 * @param paths     repo-relative file paths
 * @param read      (path) => text or null
 * @param policy    parsed architecture.yaml
 * @param tsOptions effective compilerOptions (tsc --showConfig), so an inherited "strict" counts
 */
export function check({ paths, read, policy = {}, tsOptions = {} }) {
  const findings = [];
  const add = (rule, file, message) => findings.push({ rule, file, message, key: `${rule}|${file}` });
  const has = new Set(paths);
  const json = (p) => {
    try {
      return JSON.parse(read(p) ?? "");
    } catch {
      return {};
    }
  };
  const pkg = json("package.json");
  const deps = { ...pkg.dependencies, ...pkg.devDependencies };
  const scripts = pkg.scripts ?? {};
  const workflows = paths.filter((p) => p.startsWith(".github/workflows/"));
  const folders = areaPaths(policy);
  const inArea = (p) => folders.some((d) => within(p, d));

  // ARCH-11: decision4 is a PR-body section, never a fitness row, job or check.
  for (const p of [...workflows, "package.json", "architecture.yaml"])
    if (/decision4/i.test(read(p) ?? ""))
      add("ARCH-11", p, "decision4 is a PR-body section, never a fitness row, job or check. Fix: remove it from this file.");

  // STR-22: no top-level junk-drawer folder, at the repo root or at the top of src/ (the Next.js
  // convention for a source root).
  for (const p of paths) {
    const parts = p.split("/");
    const root = parts[0] === "src" ? "src/" : "";
    const top = parts[root ? 1 : 0];
    if (parts.length > (root ? 2 : 1) && JUNK.includes(top))
      add("STR-22", `${root}${top}`, `top-level ${top}/ groups code by what it is. Fix: move it into the module or shared folder it belongs to.`);
  }

  // TEST-9 + NEXT-TEST-1: a pure rules file has a unit test, and a test sits beside its owner.
  for (const p of paths.filter((x) => inArea(x) && /\.rules\.[jt]s$/.test(x)))
    if (!has.has(p.replace(/\.rules\.([jt]s)$/, ".rules.test.$1")))
      add("TEST-9", p, "pure rules need a unit test. Fix: add the colocated *.rules.test.ts.");
  for (const p of paths.filter((x) => inArea(x) && isTest(x)))
    if (!paths.some((q) => dirOf(q) === dirOf(p) && isSource(q)))
      add("NEXT-TEST-1", p, "a test moves with its module and sits beside the source it tests. Fix: move it next to that file.");

  // STK-1 / NEXT-ARCH-6: Next.js, strict TypeScript, a typecheck that runs tsc, a production build in the gate.
  const stk1 = [
    ["next", deps.next],
    ["typescript", deps.typescript],
    ["strict tsconfig", tsOptions.strict === true],
    ["app router folder (app/ or src/app/)", paths.some((p) => /^(src\/)?app\//.test(p))],
  ];
  for (const [what, ok] of stk1) if (!ok) add("STK-1", what, `STK-1 needs ${what}.`);
  if (!/\btsc\b/.test(scripts.typecheck ?? "")) add("NEXT-ARCH-6", "typecheck", "typecheck must run tsc.");
  if (!/\bnext build\b/.test(scripts.build ?? "")) add("NEXT-ARCH-6", "build", "build must be next build.");
  if (!gateRunsBuild(read("scripts/ci-local"), scripts))
    add("NEXT-ARCH-6", "scripts/ci-local", "the gate must run the production build: a CHECK_COMMANDS entry that resolves to next build (a comment does not count).");

  // STK-4 validation with zod; STK-11 a unit runner and a test script.
  if (!deps.zod) add("STK-4", "package.json", "zod is the validation library, parsed at the edge. Fix: add zod and parse input with a schema.");
  if (!(deps.vitest || deps.jest) || !scripts.test)
    add("STK-11", "package.json", "a unit runner (vitest) and a test script are required.");

  // STK-12: lockfile committed, never a pre-release.
  const locks = ["pnpm-lock.yaml", "package-lock.json", "yarn.lock", "bun.lock", "bun.lockb"].filter((l) => has.has(l));
  if (locks.length === 0) add("STK-12", "lockfile", "commit the lockfile.");
  for (const [n, v] of Object.entries(deps))
    if (/-(alpha|beta|rc|canary|next|experimental)/.test(v)) add("STK-12", n, `${n}@${v} is a pre-release.`);

  // STK-14: one package manager, named in the agent files.
  const manager = (pkg.packageManager ?? "").split("@")[0];
  const agentText = (read("AGENTS.md") ?? "") + (read("CLAUDE.md") ?? "");
  if (locks.length !== 1 || !locks[0].startsWith(manager === "npm" ? "package" : manager))
    add("STK-14", "lockfile", "exactly one lockfile, the one of packageManager.");
  if (!manager || !agentText.includes(manager))
    add("STK-14", "AGENTS.md", "name the package manager in AGENTS.md. Fix: add the exact commands.");

  // STK-21 / NEXT-ARCH-5: Biome lints and formats, no parallel ESLint.
  const biome = json("biome.json");
  const off = ["formatter", "linter"].some((k) => biome[k]?.enabled === false);
  if (!deps["@biomejs/biome"] || !has.has("biome.json") || off || !/biome/.test(scripts.lint ?? "") || !Object.values(scripts).some((s) => /biome.*format/.test(s)))
    add("STK-21", "biome.json", "Biome must be installed, enabled and wired into the lint and format scripts.");
  if (deps.eslint || paths.some((p) => /^(\.eslintrc|eslint\.config)/.test(p.split("/").pop())))
    add("NEXT-ARCH-5", "eslint", "Biome owns lint and format. Fix: remove ESLint.");

  // STK-22 (the Node LTS pin) is not in this pack: a frozen list of supported majors goes stale;
  // read the dated release schedule in core/references/sources.md instead.
  return findings;
}
