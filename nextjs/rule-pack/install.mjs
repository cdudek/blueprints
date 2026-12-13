// Usage: node install.mjs <repo> [--skip-deps] [--no-baseline]   (run through install.sh)
// Copies the pack into a Next.js repo, adds the three package scripts, wires the checks into the
// repo's scripts/ci-local config block and writes the committed baseline of today's violations
// (ARCH-12). Safe to run again: pack-owned files are replaced, the repo's own files are only added to.
import { spawnSync } from "node:child_process";
import { cpSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { bashArray } from "./scripts/checks/text-lib.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const args = process.argv.slice(2);
const repo = resolve(args.find((a) => !a.startsWith("--")) ?? "");
const flag = (n) => args.includes(`--${n}`);
const die = (msg) => {
  console.error(`FAIL install: ${msg}`);
  process.exit(1);
};

// Preflight: one fix per failure.
for (const [file, fix] of [
  ["package.json", "run the installer in the root of a Next.js repo"],
  ["tsconfig.json", "the pack reads the TypeScript project; add tsconfig.json"],
  ["architecture.yaml", "write it first (ARCH-1): copy architecture.example.yaml from the pack and adapt it to the repo"],
  ["scripts/ci-local", "adopt the blueprint runner first: core/references/ci-local.sh"],
])
  if (!existsSync(join(repo, file))) die(`${file} is missing in ${repo}. Fix: ${fix}.`);
if (!existsSync(join(repo, ".git"))) die(`${repo} is not a git repository (the checks list files with git).`);

// 1. Copy. The pack owns these folders; sgconfig.yml is the repo's if it already differs.
cpSync(join(here, "scripts/checks"), join(repo, "scripts/checks"), { recursive: true });
cpSync(join(here, "rules"), join(repo, "rules"), { recursive: true });
cpSync(join(here, "rule-tests"), join(repo, "rule-tests"), { recursive: true });
const sg = join(repo, "sgconfig.yml");
const packSg = readFileSync(join(here, "sgconfig.yml"), "utf8");
if (existsSync(sg) && readFileSync(sg, "utf8") !== packSg)
  die(`${sg} exists and differs from the pack's. Fix: merge ruleDirs: [rules], testConfigs rule-tests and languageGlobs tsx: ["**/*.ts"] by hand, then rerun.`);
writeFileSync(sg, packSg);

// 2. package.json: scripts and dependencies.
const pkgPath = join(repo, "package.json");
const raw = readFileSync(pkgPath, "utf8");
const pkg = JSON.parse(raw);
const indent = /^(\s+)"/m.exec(raw)?.[1] ?? "  ";
const manager = (pkg.packageManager ?? "npm").split("@")[0];
const runner = { pnpm: "pnpm run", yarn: "yarn run", bun: "bun run" }[manager] ?? "npm run";
pkg.scripts ??= {};
for (const name of ["arch", "slop", "repo"]) pkg.scripts[name] ??= `node scripts/checks/${name}-check.mjs`;
writeFileSync(pkgPath, `${JSON.stringify(pkg, null, indent)}\n`);
if (!flag("skip-deps")) {
  const add = { pnpm: ["add", "-D"], yarn: ["add", "-D"], bun: ["add", "-d"] }[manager] ?? ["install", "-D"];
  const run = spawnSync(manager, [...add, "@ast-grep/cli", "archunit", "yaml", "typescript"], { cwd: repo, stdio: "inherit" });
  if (run.status !== 0) die(`${manager} could not add the dependencies. Fix: add @ast-grep/cli, archunit, yaml and typescript as devDependencies, then rerun with --skip-deps.`);
}

// 3. scripts/ci-local: append arch, slop and repo to the REPO CONFIG block (single-line arrays).
const ciPath = join(repo, "scripts/ci-local");
let ci = readFileSync(ciPath, "utf8");
const names = bashArray(ci, "CHECK_NAMES") ?? die("scripts/ci-local has no CHECK_NAMES=(...) line. Fix: use the blueprint runner.");
const stages = bashArray(ci, "CHECK_STAGES") ?? [];
const additions = ["arch", "slop", "repo"].filter((n) => {
  if (!names.includes(n)) return true;
  console.log(`NOTE ci-local already has a check named ${n}; left alone.`);
  return false;
});
const append = (arrayName, items) => {
  if (items.length === 0) return;
  const re = new RegExp(`^(\\s*${arrayName}=\\()(.*)(\\)\\s*)$`, "m");
  if (!re.test(ci)) die(`${arrayName} in scripts/ci-local spans several lines. Fix: put it on one line, then rerun.`);
  ci = ci.replace(re, (_, open, body, close) => `${open}${body}${body.trim() ? " " : ""}${items.join(" ")}${close}`);
};
append("CHECK_NAMES", additions);
append("CHECK_COMMANDS", additions.map((n) => `'${runner} ${n}'`));
if (bashArray(ci, "CHECK_TOOLS")?.length) append("CHECK_TOOLS", additions.map(() => "''"));
if (stages.length) append("CHECK_STAGES", additions.map(() => "static"));
writeFileSync(ciPath, ci);

// 4. The baseline of today's violations: one line per finding, with its count. It only shrinks.
mkdirSync(join(repo, ".fitness"), { recursive: true });
if (!flag("no-baseline"))
  for (const name of ["arch", "slop", "repo"]) {
    const run = spawnSync("node", [`scripts/checks/${name}-check.mjs`, "--init"], { cwd: repo, stdio: "inherit" });
    if (run.status !== 0) die(`${name}-check --init failed. Fix: read the error above (an existing baseline section is kept; use --shrink).`);
  }

console.log(`\nInstalled the rule pack in ${repo}.`);
console.log("Next: review .fitness/baseline.json, run scripts/ci-local --check arch --check slop --check repo, commit pack, scripts/ci-local and baseline in one PR.");
console.log("Add rules/*, rule-tests/*, sgconfig.yml and .fitness/* to .github/ci-paths.json (CI-44) as code that runs every job.");
