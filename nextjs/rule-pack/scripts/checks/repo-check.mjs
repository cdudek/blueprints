// Usage: node scripts/checks/repo-check.mjs [--init | --shrink]
// quality.repo: file layout and toolchain config (repo-lib.mjs), against the repo as it is on disk,
// with the folders from architecture.yaml and the effective TypeScript options. Same baseline
// ratchet as arch and slop (ARCH-12). Writes nothing without --init or --shrink.
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { readPolicy, readProject } from "./project.mjs";
import { ratchetReport, readText } from "./report.mjs";
import { check } from "./repo-lib.mjs";

const listed = spawnSync("git", ["ls-files", "-z", "--cached", "--others", "--exclude-standard"], {
  encoding: "utf8",
  maxBuffer: 64 * 1024 * 1024,
});
const paths = listed.stdout.split("\0").filter((p) => p && existsSync(p));
const findings = check({
  paths,
  read: readText,
  policy: readPolicy(),
  tsOptions: readProject().options,
});

const failed = ratchetReport({ section: "repo", findings });
if (!process.argv.includes("--init") && !process.argv.includes("--shrink"))
  console.log(failed ? "repo FAIL" : `repo PASS (${findings.length} findings)`);
process.exit(failed ? 1 : 0);
