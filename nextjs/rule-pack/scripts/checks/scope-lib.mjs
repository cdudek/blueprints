// Which files a rule applies to, derived from architecture.yaml and the TypeScript project: the
// pack knows no folder names. A rule file names its scope in `metadata.scope`; slop-check scans
// only the files the scope selects. Pure: no I/O.

const TEST_RE = /\.(test|spec)\.[cm]?[jt]sx?$/;
const GUARD_RE = /\.guard\.(test|spec)\.[cm]?[jt]sx?$/;
const CODE_RE = /\.[cm]?[jt]sx?$/;
const CONFIG_RE = /^[^/]+\.config\.[cm]?[jt]s$/;
const PAGE_RE = /(^|\/)(page|layout|template|default|not-found|error|loading)\.[jt]sx?$/;

export const within = (file, dir) => {
  const d = dir.replace(/\/+$/, "");
  return d === "" || file === d || file.startsWith(`${d}/`);
};

const paths = (list) => (list ?? []).map((x) => (typeof x === "string" ? x : x.path));

/** Root config files (next.config.ts, vitest.config.ts) are tooling, not application code. */
export const isRootConfig = (file) => CONFIG_RE.test(file);

/** The folders that hold the leaf named `ui` (or marked `role: ui`) in architecture.yaml. */
export const uiPaths = (policy) =>
  (policy.shared ?? []).filter((s) => s.role === "ui" || s.name === "ui").map((s) => s.path);

export function buildScopes(policy) {
  const testPaths = paths(policy.test_paths);
  const isTest = (f) => TEST_RE.test(f) || testPaths.some((p) => within(f, p));
  const isCode = (f) => CODE_RE.test(f) && !f.endsWith(".d.ts") && !isRootConfig(f);
  const production = (f) => isCode(f) && !isTest(f);
  const ui = uiPaths(policy);
  const inUi = (f) => ui.some((p) => within(f, p));
  const delivery = paths(policy.delivery);
  const modules = paths(policy.modules);
  const doors = (policy.modules ?? []).flatMap((m) => Object.values(m.door ?? {}));
  const serverOnlyPaths = paths(policy.server_only);
  const sharedPure = (policy.shared ?? [])
    .filter((s) => s.role !== "ui" && s.name !== "ui" && s.io !== true)
    .map((s) => s.path);
  const inAny = (f, list) => list.some((p) => within(f, p));
  return {
    all: isCode,
    production,
    tests: (f) => isTest(f) && CODE_RE.test(f),
    // A named guard test (TEST-8) may scan the tree, so TEST-2 leaves it alone.
    "tests-unguarded": (f) => isTest(f) && CODE_RE.test(f) && !GUARD_RE.test(f),
    delivery: (f) => production(f) && inAny(f, delivery),
    "delivery-pages": (f) => production(f) && inAny(f, delivery) && PAGE_RE.test(f),
    "module-surface": (f) =>
      production(f) &&
      (doors.includes(f) || (inAny(f, modules) && /\.service\.[jt]sx?$/.test(f))),
    "server-marked": (f) =>
      production(f) &&
      ((inAny(f, modules) && /\.(service|repository)\.[jt]sx?$/.test(f)) ||
        inAny(f, serverOnlyPaths)),
    "pure-rules": (f) => production(f) && /\.rules\.[jt]sx?$/.test(f),
    repository: (f) => production(f) && /\.repository\.[jt]sx?$/.test(f),
    ui: (f) => production(f) && inUi(f),
    "non-ui": (f) => production(f) && !inUi(f),
    "non-ui-style": (f) => /\.css$/.test(f) && !inUi(f),
    "shared-pure": (f) => production(f) && inAny(f, sharedPure),
    "non-env": (f) => production(f) && f !== policy.env_reader,
  };
}

/** Every folder of an area: where stylesheets are looked for. */
export const areaPaths = (policy) => [
  ...paths(policy.delivery),
  ...paths(policy.modules),
  ...paths(policy.shared),
];
