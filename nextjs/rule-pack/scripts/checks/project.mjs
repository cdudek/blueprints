// The I/O the checks share: the policy file, the TypeScript project and the baseline file.
import { spawnSync } from "node:child_process";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { parse } from "yaml";

export const BASELINE = ".fitness/baseline.json";

export const readJson = (path) =>
  existsSync(path) ? JSON.parse(readFileSync(path, "utf8")) : null;

export const readPolicy = () => {
  if (!existsSync("architecture.yaml")) {
    console.error(
      "FAIL ARCH-1: architecture.yaml is missing. Fix: write it first (see rule-pack/architecture.example.yaml); the pack reads every folder, door and package list from it.",
    );
    process.exit(1);
  }
  return parse(readFileSync("architecture.yaml", "utf8")) ?? {};
};

/**
 * The TypeScript project as the compiler sees it: effective compilerOptions (extends resolved) and
 * the files it selects. `tsc --showConfig` is the one source, so the pack needs no tsconfig
 * parser of its own and no folder name of its own.
 */
export function readProject(tsconfig = "tsconfig.json") {
  const bin = existsSync("node_modules/.bin/tsc") ? "node_modules/.bin/tsc" : "tsc";
  const run = spawnSync(bin, ["--showConfig", "-p", tsconfig], {
    encoding: "utf8",
    maxBuffer: 64 * 1024 * 1024,
  });
  if (run.status !== 0) {
    console.error(
      `${run.stdout}${run.stderr}\nFAIL NEXT-ARCH-2: tsc could not read ${tsconfig}. Fix: make the TypeScript project valid, and install typescript.`,
    );
    process.exit(1);
  }
  const shown = JSON.parse(run.stdout);
  const files = (shown.files ?? [])
    .map((f) => f.replace(/^\.\//, ""))
    .filter((f) => !f.startsWith(".next/") && !f.startsWith("node_modules/") && f !== "next-env.d.ts");
  return { options: shown.compilerOptions ?? {}, files };
}

/** tsconfig `paths` keys as import prefixes ("@/*" -> "@/", "~lib" -> "~lib"). */
export const aliasPrefixes = (options) =>
  Object.keys(options.paths ?? {}).map((k) => (k.endsWith("*") ? k.slice(0, -1) : k));

export const readBaselineFile = () => readJson(BASELINE) ?? {};

/** Merge one section into the committed baseline file (stable key order, trailing newline). */
export function writeBaselineSection(patch) {
  const next = { version: 1, ...readBaselineFile(), ...patch };
  const sorted = Object.fromEntries(
    Object.entries(next).map(([k, v]) =>
      v && typeof v === "object" && !Array.isArray(v)
        ? [k, Object.fromEntries(Object.entries(v).sort(([a], [b]) => a.localeCompare(b)))]
        : [k, v],
    ),
  );
  writeFileSync(BASELINE, `${JSON.stringify(sorted, null, 2)}\n`);
}
