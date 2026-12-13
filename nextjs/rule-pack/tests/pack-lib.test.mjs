// Fixtures for the baseline, scope and text helpers.
import assert from "node:assert/strict";
import { test } from "node:test";
import { countKeys, ratchet, shrink } from "../scripts/checks/baseline-lib.mjs";
import { buildScopes } from "../scripts/checks/scope-lib.mjs";
import { bashArray, gateRunsBuild, hasDirective, packageName, specifiers, startsWithServerOnly } from "../scripts/checks/text-lib.mjs";

test("finding 3: a second identical violation is new debt", () => {
  const baseline = { "CQ-5|a.ts|x as Foo": 1 };
  assert.deepEqual(ratchet({ current: countKeys(["CQ-5|a.ts|x as Foo"]), baseline, base: baseline }).fresh, []);
  const two = ratchet({ current: countKeys(["CQ-5|a.ts|x as Foo", "CQ-5|a.ts|x as Foo"]), baseline, base: baseline });
  assert.deepEqual(two.fresh, [{ key: "CQ-5|a.ts|x as Foo", count: 2, allowed: 1 }]);
});

test("a baseline only shrinks: a raised count and a paid-off debt both fail", () => {
  const grown = ratchet({ current: { k: 2 }, baseline: { k: 2 }, base: { k: 1 } });
  assert.equal(grown.grown.length, 1);
  assert.deepEqual(ratchet({ current: {}, baseline: { k: 1 }, base: { k: 1 } }).slack, [{ key: "k", allowed: 1, count: 0 }]);
  assert.deepEqual(shrink({ current: { k: 1 }, baseline: { k: 3, gone: 1 } }), { k: 1 });
  assert.equal(ratchet({ current: { k: 1 }, baseline: { k: 1 }, base: null }).grown.length, 0);
});

const policy = {
  delivery: [{ path: "app" }],
  modules: [{ path: "features/orders", door: { server: "features/orders/server.ts", public: "features/orders/public.ts" } }],
  shared: [{ name: "ui", path: "ui" }, { name: "shared", path: "shared" }, { name: "clients", path: "clients", io: true }],
  env_reader: "shared/env.ts",
};
test("scopes come from the policy: a guard test may scan, env.ts may read the environment", () => {
  const s = buildScopes(policy);
  assert.ok(s["tests-unguarded"]("features/orders/a.test.ts"));
  assert.ok(!s["tests-unguarded"]("features/orders/tree.guard.test.ts"));
  assert.ok(s["tests"]("e2e/flow.spec.ts"));
  assert.ok(!s["non-env"]("shared/env.ts") && s["non-env"]("shared/other.ts"));
  assert.ok(s["non-ui"]("app/page.tsx") && !s["non-ui"]("ui/button.tsx") && !s["non-ui"]("app/page.test.tsx"));
  assert.ok(s["delivery-pages"]("app/orders/page.tsx") && !s["delivery-pages"]("app/orders/route.ts"));
  assert.ok(s["module-surface"]("features/orders/server.ts") && s["module-surface"]("features/orders/x.service.ts"));
  assert.ok(s["shared-pure"]("shared/a.ts") && !s["shared-pure"]("clients/a.ts") && !s["shared-pure"]("ui/a.ts"));
  assert.ok(!s.all("next.config.ts") && !s.all("types.d.ts"));
});

test("directives and the server-only marker are read from the start of the file", () => {
  assert.ok(hasDirective('"use client";\nimport x from "y";', "use client"));
  assert.ok(hasDirective("// c\n'use server'\nexport async function a() {}", "use server"));
  assert.ok(!hasDirective('import x from "y";\n"use client";', "use client"));
  assert.ok(startsWithServerOnly('// door\nimport "server-only";\nimport a from "./a";'));
  assert.ok(!startsWithServerOnly('import a from "./a";\nimport "server-only";'));
});

test("specifiers cover import, export-from, dynamic import and require; comments are ignored", () => {
  const text = `import a from "react";\nimport type { B } from '@scope/pkg/sub';\nexport * from "./x";\nimport "side";\nconst c = await import("dyn");\nconst d = require("req");\n// import z from "commented";`;
  assert.deepEqual(specifiers(text).sort(), ["./x", "@scope/pkg/sub", "dyn", "react", "req", "side"]);
  assert.equal(packageName("@scope/pkg/sub"), "@scope/pkg");
  assert.equal(packageName("react/jsx-runtime"), "react");
});

test("finding 9: the ci-local config is parsed, not grepped", () => {
  const text = "# build\nCHECK_NAMES=(a b)\nCHECK_COMMANDS=('pnpm run build' \"echo ')'\")\n";
  assert.deepEqual(bashArray(text, "CHECK_COMMANDS"), ["pnpm run build", "echo ')'"]);
  assert.ok(gateRunsBuild(text, { build: "next build" }));
  assert.ok(!gateRunsBuild("# build\nCHECK_NAMES=(a)\nCHECK_COMMANDS=('pnpm run lint')", { build: "next build", lint: "biome lint" }));
  assert.ok(!gateRunsBuild("", {}));
});

test("a rule the merge base does not have may baseline its first-day debt", () => {
  const args = { current: { "CQ-99|a.ts|x": 3 }, baseline: { "CQ-99|a.ts|x": 3 }, base: {} };
  assert.equal(ratchet(args).grown.length, 1);
  assert.equal(ratchet({ ...args, isNewRule: (key) => key.startsWith("CQ-99|") }).grown.length, 0);
});
