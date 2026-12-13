// Pure boundary logic for architecture.yaml (ARCH-6, ARCH-7). No I/O: arch-check.mjs feeds it the
// ArchUnitTS graph and file facts, arch-lib.test.mjs feeds it fixtures. Every folder, door and
// package list comes from the policy file; nothing here names a project folder.
import { isRootConfig, within } from "./scope-lib.mjs";
import { dirname, join } from "node:path/posix";
import { moduleRefs, packageName } from "./text-lib.mjs";

export const SCORE_FLOOR = 90;
export const MAX_LINES = 400;

/** Findings with these rules are never baselined (structure.md: leaks are never baselined). */
export const NEVER_BASELINED = new Set(["NEXT-STR-3", "STR-3-cycle", "NEXT-ARCH-2"]);

const INTERCEPTOR_RE = /^(src\/)?(proxy|middleware)\.[jt]s$/;

export function buildAreas(policy) {
  const areas = [];
  const push = (list, kind, extra = () => ({})) => {
    for (const x of list ?? [])
      areas.push({
        name: x.name ?? x.path,
        kind,
        path: x.path,
        may: x.may_depend_on ?? [],
        doors: [],
        allowedPackages: x.allowed_packages ?? null,
        ...extra(x),
      });
  };
  push(policy.delivery, "delivery");
  push(policy.modules, "module", (m) => ({
    doors: Object.values(m.door ?? {}),
    serverDoor: m.door?.server,
    publicDoor: m.door?.public,
  }));
  push(policy.shared, "shared");
  for (const t of policy.tooling ?? [])
    areas.push({ name: t.path, kind: "tooling", path: t.path, may: [], doors: [] });
  const names = new Set(areas.map((a) => a.name));
  for (const a of areas)
    for (const dep of a.may)
      if (!names.has(dep))
        throw new Error(`architecture.yaml: ${a.name} may_depend_on unknown area "${dep}"`);
  return areas;
}

// ArchUnitTS marks one import as ["type", ...] or ["value", ...]; a mixed import is a value import.
const isTypeOnly = (e) => e.importKinds?.includes("type") && !e.importKinds.includes("value");

const areaOf = (areas, file) => areas.find((a) => within(file, a.path));

/** Is this import specifier a package (not a relative path, an alias or a baseUrl folder)? */
export function isPackageImport(spec, { aliases = [], localRoots = [] } = {}) {
  if (spec.startsWith(".") || spec.startsWith("/")) return false;
  if (aliases.some((a) => (a.endsWith("/") ? spec.startsWith(a) : spec === a))) return false;
  return !localRoots.includes(spec.split("/")[0]);
}

/**
 * @param policy  parsed architecture.yaml
 * @param graph   ArchUnitTS edges: {source, target, external, importKinds}
 * @param facts   Map file -> {lines, serverOnly, useClient, useServer, imports}
 * @param aliases tsconfig `paths` keys as prefixes ("@/") or exact names
 * @param localRoots top-level names under tsconfig baseUrl
 * @param allFiles every tracked file (a leaf of stylesheets only still exists); default: the TS files
 */
export function evaluate({ policy, graph, facts, aliases = [], localRoots = [], allFiles }) {
  const areas = buildAreas(policy);
  const findings = [];
  const add = (rule, file, message, target = "") =>
    findings.push({ rule, file, target, message });

  // NEXT-ARCH-2: the policy must match the folders, and every production file belongs to an area.
  for (const a of areas) {
    if (![...(allFiles ?? facts.keys())].some((f) => within(f, a.path)))
      add(
        "NEXT-ARCH-2",
        a.path,
        `architecture.yaml names ${a.path} but no source file is in it. Fix: correct the path in architecture.yaml or remove the entry.`,
      );
    for (const door of a.doors)
      if (!facts.has(door))
        add(
          "NEXT-ARCH-2",
          door,
          `declared door ${door} does not exist. Fix: create it or correct architecture.yaml.`,
        );
  }
  for (const file of facts.keys())
    if (!isRootConfig(file) && !areaOf(areas, file) && !INTERCEPTOR_RE.test(file))
      add(
        "NEXT-ARCH-2",
        file,
        "file belongs to no area of architecture.yaml. Fix: add its folder as a module, delivery, shared or tooling entry (with a reason), or move it.",
      );

  // NEXT-STR-2: a module has both doors; the server door is server-only, the public door is browser-safe.
  for (const a of areas.filter((x) => x.kind === "module")) {
    for (const kind of ["server", "public"])
      if (!a[`${kind}Door`])
        add(
          "NEXT-STR-2",
          a.path,
          `module ${a.name} declares no ${kind} door in architecture.yaml. Fix: add door.${kind}.`,
        );
    if (a.serverDoor && facts.has(a.serverDoor) && !facts.get(a.serverDoor).serverOnly)
      add(
        "NEXT-STR-2",
        a.serverDoor,
        'the server door must start with import "server-only". Fix: add that import as its first line.',
      );
    if (a.publicDoor && facts.get(a.publicDoor)?.useClient)
      add(
        "NEXT-STR-2",
        a.publicDoor,
        'a public door has no "use client" directive; the interactive component owns it. Fix: move the directive into the component file.',
      );
  }

  // Edges: doors (STR-2), declared direction (STR-3), own door (STR-2), shared leaves (STR-18..21).
  const edges = graph.filter((e) => !e.external && e.source !== e.target);
  let cross = 0;
  let violating = 0;
  const areaEdges = new Map();
  for (const e of edges) {
    const from = areaOf(areas, e.source);
    const to = areaOf(areas, e.target);
    // NEXT-STR-6: the request interceptor handles redirects and headers, never a business module.
    if (INTERCEPTOR_RE.test(e.source) && to?.kind === "module")
      add(
        "NEXT-STR-6",
        e.source,
        `the request interceptor imports module ${to.name}. It handles locale redirects and headers only; request routing is not authorization. Fix: remove the import and let the operation enforce access on every call.`,
        e.target,
      );
    if (!from || !to) continue; // already reported as NEXT-ARCH-2
    if (from === to) {
      if (from.kind === "module" && from.doors.includes(e.target))
        add(
          "STR-2",
          e.source,
          `module ${from.name} imports its own door ${e.target}. Fix: import the file directly with a relative path (inside a module, never use its own door).`,
          e.target,
        );
      continue;
    }
    cross += 1;
    areaEdges.set(from.name, (areaEdges.get(from.name) ?? new Set()).add(to.name));
    let bad = false;
    if (!from.may.includes(to.name)) {
      bad = true;
      add(
        "ARCH-6",
        e.source,
        `${from.name} -> ${to.name} is not a declared edge. Fix: remove the import, or add ${to.name} to ${from.name}.may_depend_on in architecture.yaml with a reason beside it.`,
        e.target,
      );
    }
    if (to.kind === "module" && !to.doors.includes(e.target)) {
      bad = true;
      add(
        "STR-2",
        e.source,
        `imports ${e.target}, which is inside module ${to.name} but not its door. Fix: import from ${to.doors.join(" or ")}, or export the name through the door.`,
        e.target,
      );
    }
    if (bad) violating += 1;
  }

  // NEXT-UI-2 and every leaf with allowed_packages: external imports must be on the list.
  for (const [file, f] of facts) {
    const area = areaOf(areas, file);
    if (!area?.allowedPackages) continue;
    for (const spec of f.imports ?? []) {
      if (!isPackageImport(spec, { aliases, localRoots })) continue;
      const pkg = packageName(spec);
      if (!area.allowedPackages.includes(pkg))
        add(
          "NEXT-UI-2",
          file,
          `${area.name} imports package ${pkg}, which architecture.yaml does not allow it. Components depend only on other files of the leaf and an explicit package allowlist. Fix: pass the value in as a prop, or add ${pkg} to ${area.name}.allowed_packages with a reason.`,
          pkg,
        );
    }
  }

  // Cycles are a hard fail, never a point off the score (ARCH-7): between areas, and between files.
  const areaCycle = findCycle(areaEdges);
  if (areaCycle)
    add(
      "STR-3-cycle",
      areaCycle[0],
      `dependency cycle between areas: ${areaCycle.join(" -> ")}. A cycle means two modules are one module with two names. Fix: merge them or break the edge.`,
    );
  const fileGraph = new Map();
  for (const e of edges) fileGraph.set(e.source, [...(fileGraph.get(e.source) ?? []), e.target]);
  for (const scc of stronglyConnected(fileGraph))
    add(
      "STR-3-cycle",
      scc[0],
      `file cycle: ${scc.join(" <-> ")}. Fix: break the cycle (move the shared piece into a leaf both import).`,
      scc.join(","),
    );

  // NEXT-STR-3: no runtime path from a client entry or public door to a server-only file. A
  // "use server" file is a boundary: Next.js replaces the import in a client bundle with a
  // reference to the action, so the traversal stops there.
  const runtime = new Map();
  for (const e of edges) {
    if (isTypeOnly(e)) continue;
    runtime.set(e.source, [...(runtime.get(e.source) ?? []), e.target]);
  }
  const entries = [...facts].filter(([, f]) => f.useClient).map(([file]) => file);
  for (const a of areas) if (a.publicDoor) entries.push(a.publicDoor);
  for (const entry of entries) {
    const hit = reach(entry, runtime, facts);
    if (hit)
      add(
        "NEXT-STR-3",
        entry,
        `client entry reaches server-only code ${hit} at runtime. Fix: move the browser-safe value into a leaf the client may import, stop re-exporting it from the server file, or call it through a "use server" action. Never baselined.`,
        hit,
      );
  }

  for (const [file, f] of facts)
    if (f.lines > MAX_LINES)
      add("STR-24", file, `${f.lines} lines, limit about ${MAX_LINES}. Fix: split by responsibility.`);

  const score = cross === 0 ? 100 : Math.round(1000 * (1 - violating / cross)) / 10;
  for (const f of findings) f.key = [f.rule, f.file, f.target].join("|");
  return { findings, score, crossEdges: cross, violatingEdges: violating };
}

function findCycle(graph) {
  const state = new Map();
  const stack = [];
  const visit = (n) => {
    state.set(n, 1);
    stack.push(n);
    for (const m of graph.get(n) ?? []) {
      if (state.get(m) === 1) return [...stack.slice(stack.indexOf(m)), m];
      if (!state.has(m)) {
        const found = visit(m);
        if (found) return found;
      }
    }
    stack.pop();
    state.set(n, 2);
    return null;
  };
  for (const n of graph.keys()) {
    if (!state.has(n)) {
      const found = visit(n);
      if (found) return found;
    }
  }
  return null;
}

/** Tarjan: the components of more than one file, each sorted, in a stable order. */
function stronglyConnected(graph) {
  const index = new Map();
  const low = new Map();
  const onStack = new Set();
  const stack = [];
  const out = [];
  let n = 0;
  const visit = (v) => {
    index.set(v, n);
    low.set(v, n);
    n += 1;
    stack.push(v);
    onStack.add(v);
    for (const w of graph.get(v) ?? []) {
      if (!index.has(w)) {
        visit(w);
        low.set(v, Math.min(low.get(v), low.get(w)));
      } else if (onStack.has(w)) low.set(v, Math.min(low.get(v), index.get(w)));
    }
    if (low.get(v) === index.get(v)) {
      const scc = [];
      let w;
      do {
        w = stack.pop();
        onStack.delete(w);
        scc.push(w);
      } while (w !== v);
      if (scc.length > 1) out.push(scc.sort());
    }
  };
  for (const v of [...graph.keys()].sort()) if (!index.has(v)) visit(v);
  return out.sort((a, b) => a[0].localeCompare(b[0]));
}

function reach(start, graph, facts) {
  const seen = new Set([start]);
  const queue = [start];
  while (queue.length) {
    const cur = queue.shift();
    for (const next of graph.get(cur) ?? []) {
      const f = facts.get(next);
      if (f?.useServer) continue; // the action boundary: a client gets a reference, not the code
      if (f?.serverOnly) return next;
      if (!seen.has(next)) {
        seen.add(next);
        queue.push(next);
      }
    }
  }
  return null;
}

const TS_EXT = [".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"];

/**
 * Resolve an import specifier to a project file, or null (a package or an unknown path).
 * ArchUnitTS emits no edge for a re-export or a side-effect import, so the checks add them from
 * the source text; this is the small resolver they need (relative paths, tsconfig `paths`, baseUrl).
 *
 * @param files   Set of project files
 * @param paths   tsconfig `paths`: {"@/*": ["./src/*"]}
 * @param baseUrl tsconfig baseUrl relative to the project root, or undefined
 */
export function resolveRef(spec, from, { files, paths = {}, baseUrl }) {
  const bases = [];
  if (spec.startsWith(".")) bases.push(join(dirname(from), spec));
  else {
    for (const [pattern, targets] of Object.entries(paths)) {
      const star = pattern.indexOf("*");
      const prefix = star < 0 ? pattern : pattern.slice(0, star);
      const suffix = star < 0 ? "" : pattern.slice(star + 1);
      const hit = star < 0 ? spec === pattern : spec.startsWith(prefix) && spec.endsWith(suffix) && spec.length >= prefix.length + suffix.length;
      if (!hit) continue;
      const rest = star < 0 ? "" : spec.slice(prefix.length, spec.length - suffix.length);
      for (const t of targets) bases.push(join(baseUrl ?? ".", t.replace("*", rest)));
    }
    if (baseUrl !== undefined) bases.push(join(baseUrl, spec));
  }
  for (const raw of bases) {
    const base = raw.replace(/^\.\//, "").replace(/\.(m|c)?jsx?$/, "");
    for (const c of [base, ...TS_EXT.map((x) => base + x), ...TS_EXT.map((x) => `${base}/index${x}`)])
      if (files.has(c)) return c;
  }
  return null;
}

/** Edges ArchUnitTS did not emit, taken from the source text and resolved to project files. */
export function supplementalEdges({ graph, texts, resolve }) {
  const seen = new Set(graph.map((e) => `${e.source}|${e.target}|${isTypeOnly(e)}`));
  const extra = [];
  for (const [source, text] of texts)
    for (const { spec, type } of moduleRefs(text)) {
      const target = resolve(spec, source);
      if (!target || target === source) continue;
      const key = `${source}|${target}|${type}`;
      if (seen.has(key)) continue;
      seen.add(key);
      extra.push({ source, target, external: false, importKinds: [type ? "type" : "value", "reexport"] });
    }
  return extra;
}
