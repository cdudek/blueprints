// Usage: node scripts/checks/slop-check.mjs [--init | --shrink]
// quality.slop: proves the ast-grep rule pack on its own fixtures (rule-tests/), scans the files of
// the TypeScript project and of the policy's areas with it, and fails on any finding the baseline
// does not excuse (ARCH-12). Each rule names its scope in `metadata.scope`; scope-lib.mjs turns
// that into files from architecture.yaml, so the pack carries no folder name. Each finding names
// its rule id, what is wrong and the fix.
import { spawnSync } from "node:child_process";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { parse } from "yaml";
import { readPolicy, readProject } from "./project.mjs";
import { ratchetReport } from "./report.mjs";
import { areaPaths, buildScopes, within } from "./scope-lib.mjs";

const bin = "node_modules/.bin/ast-grep";
const run = (args) => spawnSync(bin, args, { encoding: "utf8", maxBuffer: 256 * 1024 * 1024 });

const proof = run(["test", "--skip-snapshot-tests"]);
if (proof.status !== 0) {
  console.error(`${proof.stdout}${proof.stderr}`);
  console.error(
    "FAIL TEST-19: a rule no longer passes its own valid/invalid fixtures in rule-tests/. Fix the rule or its fixture.",
  );
  process.exit(1);
}

const policy = readPolicy();
const project = readProject();
const scopes = buildScopes(policy);
// Stylesheets are not in the TypeScript project: take them from the policy's folders.
const tracked = spawnSync("git", ["ls-files", "-z", "--cached", "--others", "--exclude-standard"], {
  encoding: "utf8",
  maxBuffer: 64 * 1024 * 1024,
})
  .stdout.split("\0")
  .filter(Boolean);
const folders = areaPaths(policy);
const styles = tracked.filter((f) => /\.css$/.test(f) && folders.some((p) => within(f, p)));
const files = [...new Set([...project.files, ...styles])].sort();

const findings = [];
for (const name of readdirSync("rules").filter((n) => n.endsWith(".yml")).sort()) {
  const path = join("rules", name);
  const rule = parse(readFileSync(path, "utf8"));
  const scope = rule.metadata?.scope ?? "all";
  const inScope = scopes[scope];
  if (!inScope) {
    console.error(`FAIL slop: ${path} names the unknown scope "${scope}". Fix: use one of ${Object.keys(scopes).join(", ")}.`);
    process.exit(1);
  }
  const selected = files.filter(inScope);
  for (let i = 0; i < selected.length; i += 400) {
    const scan = run(["scan", "-r", path, "--json=stream", ...selected.slice(i, i + 400)]);
    if (scan.status > 1 || (scan.status !== 0 && !scan.stdout.trim())) {
      console.error(`${scan.stdout}${scan.stderr}`);
      console.error(`FAIL slop: ast-grep did not run ${path}. Fix: read the error above.`);
      process.exit(1);
    }
    for (const line of scan.stdout.split("\n").filter(Boolean)) {
      const d = JSON.parse(line);
      findings.push({
        rule: d.ruleId,
        file: d.file,
        line: d.range.start.line + 1,
        message: d.message.replace(/\s+/g, " ").trim(),
        key: [d.ruleId, d.file, d.text.replace(/\s+/g, " ").trim()].join("|"),
      });
    }
  }
}

// A rule the merge base does not have may baseline the debt it finds on its first day.
const baseTree = process.env.CI_LOCAL_BASE_TREE;
const failed = ratchetReport({
  section: "slop",
  findings,
  isNewRule: (id) => Boolean(baseTree) && !existsSync(join(baseTree, "rules", `${id}.yml`)),
});
if (!process.argv.includes("--init") && !process.argv.includes("--shrink"))
  console.log(failed ? "slop FAIL" : `slop PASS (${findings.length} findings)`);
process.exit(failed ? 1 : 0);
