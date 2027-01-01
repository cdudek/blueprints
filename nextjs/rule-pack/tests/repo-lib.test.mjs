// Fixtures for scripts/checks/repo-lib.mjs.
import assert from "node:assert/strict";
import { test } from "node:test";
import { check } from "../scripts/checks/repo-lib.mjs";

const pkg = {
  packageManager: "pnpm@10.0.0",
  scripts: { typecheck: "tsc --noEmit", build: "next build", test: "vitest run", lint: "biome lint .", format: "biome format ." },
  dependencies: { next: "^16", zod: "^4" },
  devDependencies: { typescript: "^5", vitest: "^3", "@biomejs/biome": "^2" },
};
const ciLocal = (commands, extra = "") =>
  `CHECK_NAMES=(typecheck build)\nCHECK_COMMANDS=(${commands})\n${extra}`;
const run = ({ files = {}, ts = { strict: true }, gate = ciLocal("'pnpm run typecheck' 'pnpm run build'") } = {}) => {
  const all = {
    "package.json": JSON.stringify(pkg),
    "pnpm-lock.yaml": "",
    "biome.json": "{}",
    "AGENTS.md": "use pnpm",
    "scripts/ci-local": gate,
    "app/page.tsx": "",
    ...files,
  };
  return check({
    paths: Object.keys(all),
    read: (p) => all[p] ?? null,
    policy: { delivery: [{ path: "app" }], modules: [{ path: "features/orders" }] },
    tsOptions: ts,
  }).map((x) => x.rule + (x.file ? `:${x.file}` : ""));
};

test("a root app/ and features/ layout passes with no finding", () => {
  assert.deepEqual(run({ files: { "features/orders/orders.rules.ts": "", "features/orders/orders.rules.test.ts": "" } }), []);
});

test("finding 9: strict inherited through extends counts; a missing strict fails", () => {
  assert.deepEqual(run({ ts: { strict: true } }), []);
  assert.ok(run({ ts: {} }).includes("STK-1:strict tsconfig"));
});

test("finding 9: a build named only in a comment does not satisfy the gate", () => {
  const commented = ciLocal("'pnpm run typecheck'", "# build\n# CHECK_COMMANDS=('pnpm run build')\n");
  assert.ok(run({ gate: commented }).includes("NEXT-ARCH-6:scripts/ci-local"));
  assert.ok(!run().includes("NEXT-ARCH-6:scripts/ci-local"));
  assert.ok(!run({ gate: ciLocal("'next build'") }).includes("NEXT-ARCH-6:scripts/ci-local"));
});

test("a pure rules file needs a test; a test sits beside its source (areas from the policy)", () => {
  const r = run({ files: { "features/orders/x.rules.ts": "", "features/orders/sub/lonely.test.ts": "", "e2e/flow.test.ts": "" } });
  assert.ok(r.includes("TEST-9:features/orders/x.rules.ts"));
  assert.ok(r.includes("NEXT-TEST-1:features/orders/sub/lonely.test.ts"));
  assert.ok(!r.some((x) => x.includes("e2e/flow")));
});

test("a junk-drawer folder fails at the root and under src", () => {
  assert.ok(run({ files: { "lib/a.ts": "" } }).includes("STR-22:lib"));
  assert.ok(run({ files: { "src/utils/a.ts": "" } }).includes("STR-22:src/utils"));
  assert.ok(!run({ files: { "features/orders/lib.ts": "" } }).some((x) => x.startsWith("STR-22")));
});

test("STK-22 is not in the pack: no Node major list", () => {
  assert.ok(!run({ files: { ".nvmrc": "99" } }).some((x) => x.startsWith("STK-22")));
});
