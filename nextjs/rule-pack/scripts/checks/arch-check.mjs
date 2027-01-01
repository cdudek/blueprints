// Usage: node scripts/checks/arch-check.mjs [--init | --shrink]
// arch.boundaries + arch.score (ARCH-6, ARCH-7): reads architecture.yaml, takes the import graph
// from ArchUnitTS (the repo's tsconfig, path aliases included) and checks doors, declared edges,
// cycles, the server-only closure, leaf package allowlists and file size. Writes nothing without
// --init or --shrink. Exit 1 on a finding the baseline does not excuse, a baseline that grew or
// went slack, or a score under the floor.
import { spawnSync } from "node:child_process";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { extractGraph } from "archunit";
import { evaluate, NEVER_BASELINED, resolveRef, SCORE_FLOOR, supplementalEdges } from "./arch-lib.mjs";
import {
  aliasPrefixes,
  BASELINE,
  readBaselineFile,
  readJson,
  readPolicy,
  readProject,
} from "./project.mjs";
import { ratchetReport } from "./report.mjs";
import { hasDirective, specifiers, startsWithServerOnly } from "./text-lib.mjs";

const policy = readPolicy();
const project = readProject();
const inProject = new Set(project.files);
const graph = (await extractGraph("tsconfig.json")).filter((e) => inProject.has(e.source));

const facts = new Map();
const texts = new Map();
for (const file of project.files) {
  if (file.endsWith(".d.ts")) continue;
  const text = readFileSync(file, "utf8");
  texts.set(file, text);
  facts.set(file, {
    lines: text.split("\n").length,
    serverOnly: startsWithServerOnly(text),
    useClient: hasDirective(text, "use client"),
    useServer: hasDirective(text, "use server"),
    imports: specifiers(text),
  });
}
if (facts.size === 0) {
  console.error(
    "FAIL NEXT-ARCH-2: the TypeScript project selects no files. Fix: check tsconfig.json include.",
  );
  process.exit(1);
}

const baseUrl = project.options.baseUrl;
// ArchUnitTS emits no edge for a re-export or a side-effect import; NEXT-STR-3 names re-exports.
graph.push(
  ...supplementalEdges({
    graph,
    texts,
    resolve: (spec, from) =>
      resolveRef(spec, from, { files: inProject, paths: project.options.paths, baseUrl }),
  }),
);
const localRoots = baseUrl ? readdirSync(baseUrl).map((n) => n.replace(/\.[^.]+$/, "")) : [];
const result = evaluate({
  policy,
  graph,
  facts,
  aliases: aliasPrefixes(project.options),
  localRoots,
  allFiles: spawnSync("git", ["ls-files", "-z", "--cached", "--others", "--exclude-standard"], {
    encoding: "utf8",
    maxBuffer: 64 * 1024 * 1024,
  }).stdout.split("\0").filter(Boolean),
});

const baseTree = process.env.CI_LOCAL_BASE_TREE;
const baseFile =
  baseTree && existsSync(join(baseTree, BASELINE)) ? readJson(join(baseTree, BASELINE)) : null;
const recorded = readBaselineFile().arch_score;
const floor = Math.max(SCORE_FLOOR, recorded ?? 0, baseFile?.arch_score ?? 0);
console.log(
  `arch.score ${result.score} (${result.violatingEdges} violating of ${result.crossEdges} cross-area edges; floor ${floor})`,
);

const writing = process.argv.includes("--init") || process.argv.includes("--shrink");
let failed = ratchetReport({
  section: "arch",
  findings: result.findings,
  hard: NEVER_BASELINED,
  extra: {
    init: { arch_score: result.score },
    shrink: { arch_score: Math.max(recorded ?? 0, result.score) },
  },
});
if (!writing) {
  if (result.score < floor) {
    failed = true;
    console.error(
      `FAIL ARCH-7 arch.score ${result.score} is under the floor ${floor}. Fix: remove the violating edges.`,
    );
  }
  if (recorded === undefined || result.score > recorded) {
    failed = true;
    console.error(
      `FAIL ARCH-12 ${BASELINE} records arch_score ${recorded ?? "nothing"}, measured ${result.score}. Fix: node ${process.argv[1]} --shrink (the score may only rise).`,
    );
  }
  console.log(
    failed ? "arch FAIL" : `arch PASS (${facts.size} files, ${result.findings.length} findings)`,
  );
}
process.exit(failed ? 1 : 0);
