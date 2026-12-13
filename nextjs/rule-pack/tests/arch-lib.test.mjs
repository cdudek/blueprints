// Fixtures for scripts/checks/arch-lib.mjs: each fix has one passing and one failing case.
import assert from "node:assert/strict";
import { test } from "node:test";
import { evaluate, isPackageImport, resolveRef, supplementalEdges } from "../scripts/checks/arch-lib.mjs";

const policy = {
  delivery: [{ name: "app", path: "app", may_depend_on: ["orders"] }],
  modules: [
    {
      name: "orders",
      path: "features/orders",
      door: { server: "features/orders/server.ts", public: "features/orders/public.ts" },
      may_depend_on: [],
    },
  ],
  shared: [{ name: "ui", path: "ui", may_depend_on: [], allowed_packages: ["react", "clsx"] }],
};
const f = (extra = {}) => ({ lines: 10, serverOnly: false, useClient: false, useServer: false, imports: [], ...extra });
const edge = (source, target, importKinds = ["value", "named"]) => ({ source, target, external: false, importKinds });
const base = () =>
  new Map([
    ["app/page.tsx", f()],
    ["features/orders/server.ts", f({ serverOnly: true })],
    ["features/orders/public.ts", f()],
    ["features/orders/orders.service.ts", f({ serverOnly: true })],
    ["ui/button.tsx", f()],
  ]);
const rules = (r) => r.findings.map((x) => x.rule);

test("a layout that is not src/modules passes: nothing is named by the pack", () => {
  const r = evaluate({
    policy,
    graph: [edge("app/page.tsx", "features/orders/server.ts")],
    facts: base(),
  });
  assert.deepEqual(rules(r), []);
  assert.equal(r.score, 100);
});

test("finding 1: a client importing a use-server action is not a server leak", () => {
  const facts = base();
  facts.set("app/form.tsx", f({ useClient: true }));
  facts.set("app/actions.ts", f({ useServer: true }));
  const graph = [
    edge("app/form.tsx", "app/actions.ts"),
    edge("app/actions.ts", "features/orders/server.ts"),
  ];
  assert.deepEqual(rules(evaluate({ policy, graph, facts })), []);
});

test("finding 1: a client reaching server-only code through a plain helper still fails", () => {
  const facts = base();
  facts.set("app/form.tsx", f({ useClient: true }));
  facts.set("app/helper.ts", f());
  const graph = [
    edge("app/form.tsx", "app/helper.ts"),
    edge("app/helper.ts", "features/orders/server.ts"),
  ];
  assert.ok(rules(evaluate({ policy, graph, facts })).includes("NEXT-STR-3"));
});

test("finding 1: a type-only import of server code is not a runtime path", () => {
  const facts = base();
  facts.set("app/form.tsx", f({ useClient: true }));
  const graph = [edge("app/form.tsx", "features/orders/server.ts", ["type", "named"])];
  assert.ok(!rules(evaluate({ policy, graph, facts })).includes("NEXT-STR-3"));
});

test("finding 4: a leaf may import only its allowed packages", () => {
  const ok = base();
  ok.set("ui/button.tsx", f({ imports: ["react", "react/jsx-runtime", "clsx", "./card", "@/ui/x"] }));
  const aliases = ["@/"];
  assert.deepEqual(rules(evaluate({ policy, graph: [], facts: ok, aliases })), []);
  const bad = base();
  bad.set("ui/button.tsx", f({ imports: ["react", "zod", "@scope/pkg/sub", "server-only"] }));
  const r = evaluate({ policy, graph: [], facts: bad, aliases });
  assert.deepEqual(
    r.findings.filter((x) => x.rule === "NEXT-UI-2").map((x) => x.target).sort(),
    ["@scope/pkg", "server-only", "zod"],
  );
});

test("finding 4: aliases and baseUrl folders are not packages", () => {
  assert.equal(isPackageImport("@/ui/x", { aliases: ["@/"] }), false);
  assert.equal(isPackageImport("features/orders/server", { localRoots: ["features"] }), false);
  assert.equal(isPackageImport("zod", { aliases: ["@/"], localRoots: ["features"] }), true);
});

test("a leaf without allowed_packages is not restricted by the package rule", () => {
  const p = { ...policy, shared: [{ name: "ui", path: "ui", may_depend_on: [] }] };
  const facts = base();
  facts.set("ui/button.tsx", f({ imports: ["zod"] }));
  assert.deepEqual(rules(evaluate({ policy: p, graph: [], facts })), []);
});

test("a file cycle and an interceptor importing a module fail", () => {
  const facts = base();
  facts.set("app/a.ts", f());
  facts.set("app/b.ts", f());
  facts.set("proxy.ts", f());
  const graph = [
    edge("app/a.ts", "app/b.ts"),
    edge("app/b.ts", "app/a.ts"),
    edge("proxy.ts", "features/orders/server.ts"),
  ];
  const r = rules(evaluate({ policy, graph, facts }));
  assert.ok(r.includes("STR-3-cycle"));
  assert.ok(r.includes("NEXT-STR-6"));
});

test("an undeclared edge and a deep import fail; a root config file needs no area", () => {
  const facts = base();
  facts.set("next.config.ts", f());
  const graph = [
    edge("ui/button.tsx", "features/orders/server.ts"),
    edge("app/page.tsx", "features/orders/orders.service.ts"),
  ];
  const r = rules(evaluate({ policy, graph, facts }));
  assert.ok(r.includes("ARCH-6"));
  assert.ok(r.includes("STR-2"));
  assert.ok(!r.includes("NEXT-ARCH-2"));
});

test("a module declares both doors; the server door is server-only", () => {
  const p = { ...policy, modules: [{ ...policy.modules[0], door: { server: "features/orders/server.ts" } }] };
  const facts = base();
  facts.set("features/orders/server.ts", f());
  const r = evaluate({ policy: p, graph: [], facts });
  assert.equal(r.findings.filter((x) => x.rule === "NEXT-STR-2").length, 2);
});

test("finding 1b: a client reaching server code through a re-export chain fails", () => {
  // ArchUnitTS gives no edge for `export { x } from`; supplementalEdges adds it from the text.
  const facts = base();
  facts.set("app/form.tsx", f({ useClient: true }));
  facts.set("features/orders/index.ts", f());
  const texts = new Map([
    ["app/form.tsx", 'import { x } from "@/features/orders";'],
    ["features/orders/index.ts", 'export { x } from "./server";'],
  ]);
  const files = new Set(facts.keys());
  const graph = [edge("app/form.tsx", "features/orders/index.ts")];
  const extra = supplementalEdges({
    graph,
    texts,
    resolve: (spec, from) => resolveRef(spec, from, { files, paths: { "@/*": ["./*"] }, baseUrl: "./" }),
  });
  assert.deepEqual(extra.map((e) => `${e.source}>${e.target}`), ["features/orders/index.ts>features/orders/server.ts"]);
  assert.ok(rules(evaluate({ policy, graph: [...graph, ...extra], facts })).includes("NEXT-STR-3"));
  // The same chain through `export type` is no runtime path.
  const typed = new Map([["features/orders/index.ts", 'export type { X } from "./server";']]);
  const t = supplementalEdges({ graph: [], texts: typed, resolve: (s, from) => resolveRef(s, from, { files }) });
  assert.ok(!rules(evaluate({ policy, graph: [edge("app/form.tsx", "features/orders/index.ts"), ...t], facts })).includes("NEXT-STR-3"));
});

test("resolveRef handles relative paths, index files, aliases and .js specifiers", () => {
  const files = new Set(["a/b.ts", "a/c/index.tsx", "src/x.ts"]);
  const ctx = { files, paths: { "@/*": ["./src/*"], "~x": ["./src/x.ts"] }, baseUrl: "./" };
  assert.equal(resolveRef("./b", "a/z.ts", ctx), "a/b.ts");
  assert.equal(resolveRef("./c", "a/z.ts", ctx), "a/c/index.tsx");
  assert.equal(resolveRef("./b.js", "a/z.ts", ctx), "a/b.ts");
  assert.equal(resolveRef("@/x", "a/z.ts", ctx), "src/x.ts");
  assert.equal(resolveRef("~x", "a/z.ts", ctx), "src/x.ts");
  assert.equal(resolveRef("react", "a/z.ts", ctx), null);
});

test("a leaf that holds only stylesheets still exists; an empty path does not", () => {
  const p = { ...policy, shared: [{ name: "ui", path: "ui", may_depend_on: [] }, { name: "ghost", path: "ghost", may_depend_on: [] }] };
  const facts = base();
  facts.delete("ui/button.tsx");
  const r = evaluate({ policy: p, graph: [], facts, allFiles: ["ui/theme.css", ...facts.keys()] });
  assert.deepEqual(r.findings.filter((x) => x.rule === "NEXT-ARCH-2").map((x) => x.file), ["ghost"]);
});
