# Next.js rule pack

Runnable checks for the Next.js blueprint rules that a syntax pattern or the import graph can decide. Three gate checks (`arch`, `slop`, `repo`) read every folder, door and package list from the repo's own `architecture.yaml` and TypeScript project. The pack names no folder, so `src/modules/` + `src/app/` and `features/` + a root `app/` both work.

This folder is the one place in the blueprints that ships code. The rest of the repo describes; the checks of [CI-33](../../core/references/ci.md) have to exist somewhere, and a rule text without a check is decoration (CI-5).

## What is in it

| Path | What it is |
| --- | --- |
| `install.sh <repo>` | Copies the pack, adds the scripts, wires `scripts/ci-local`, writes the baseline |
| `architecture.example.yaml` | The policy file the checks read (ARCH-1); copy it and adapt the paths |
| `scripts/checks/` | `arch-check`, `slop-check`, `repo-check` and their pure libraries |
| `rules/`, `rule-tests/`, `sgconfig.yml` | One ast-grep rule per file, each with a passing and a failing fixture (TEST-19) |
| `tests/` | The pack's own tests: `tests/run.sh` |

## Install

Write `architecture.yaml` first ([ARCH-1](../../core/references/architecture.md)), then:

```bash
bash nextjs/rule-pack/install.sh <path-to-repo>
```

The installer needs a git repo with `package.json`, `tsconfig.json`, `architecture.yaml` and the blueprint [`scripts/ci-local`](../../core/references/ci-local.sh). It:

1. Copies `scripts/checks/`, `rules/`, `rule-tests/` and `sgconfig.yml`. It stops if the repo has a different `sgconfig.yml`.
2. Adds the package scripts `arch`, `slop` and `repo`, and the dev dependencies of `@ast-grep/cli`, `archunit`, `yaml` and `typescript` that the repo does not have yet (a pinned one is never bumped; `--skip-deps` leaves all to you).
3. Appends `arch slop repo` to the single-line arrays of the `REPO CONFIG` block (names, commands, and tools and stages when they are set). A check with the same name is left alone.
4. Adds one step per new check to the `static` job of `.github/workflows/ci.yml` when it exists (CI-43: the drift guard fails the repo's `workflow-lint` when `ci-local` has a check the workflow has no step for). Without that file it prints the step to add.
5. Writes `.fitness/baseline.json` with today's violations (`--no-baseline` skips it), then runs each check once. It exits non-zero when one is still red: NEXT-STR-3, cycles and NEXT-ARCH-2 are never baselined, so a repo that has one must fix it before the gate can pass.

Running it again is a no-op: the copies are replaced, an existing baseline section and an existing step are kept.

Then run `scripts/ci-local --check arch --check slop --check repo`, and commit the pack, the `ci-local` change and the baseline in one PR: baseline first, gate second, both in one change ([ARCH-12](../../core/references/architecture.md)). Add `rules/*`, `rule-tests/*`, `sgconfig.yml` and `.fitness/*` to the repo's `.github/ci-paths.json` as code that runs every job ([CI-44](../../core/references/ci.md)).

### The policy keys the checks read

| Key | Used for |
| --- | --- |
| `delivery[]`, `modules[]`, `shared[]`, `tooling[]` | Areas: `name`, `path`, `may_depend_on`; modules also `door.server` and `door.public` |
| `shared[].allowed_packages` | The explicit package allowlist of a leaf (NEXT-UI-2) |
| `shared[]` named `ui` (or `role: ui`) | The UI leaf: exempt from DSG-7, subject to NEXT-UI-2 |
| `shared[].io: true` | A leaf that may do I/O: STR-18 skips it |
| `env_reader` | The one file that may read `process.env` (STR-9) |
| `server_only[]` | Folders whose files must start with `import "server-only"` (NEXT-STR-3), besides module `*.service.ts` and `*.repository.ts` |
| `test_paths[]` | Test folders whose files do not end in `.test` or `.spec` |

Root `*.config.ts` files need no entry. TypeScript files come from `tsc --showConfig`, so an `extends` chain and the real `include` are honoured.

## The checks and the rules they enforce

Each rule links to the text it comes from; the finding names the rule id, what is wrong and the fix.

### `arch` (`scripts/checks/arch-check.mjs`)

Takes the import graph from ArchUnitTS and adds the edges it does not emit (`export ... from`, side-effect imports), so a re-export chain counts.

| Rule | Checks | Text |
| --- | --- | --- |
| ARCH-6, STR-3 | Every cross-area import is a declared `may_depend_on` edge | [architecture](../../core/references/architecture.md), [structure](../../core/references/structure.md) |
| STR-2 | Other areas import a module only through its door; a module never imports its own door | [structure](../../core/references/structure.md) |
| ARCH-7 | Score of violating cross-area edges, at least 90 and never below the recorded or merge-base score; a cycle between areas or files fails outright | [architecture](../../core/references/architecture.md) |
| NEXT-STR-2 | A module declares both doors; the server door starts with `import "server-only"`; the public door has no `"use client"` | [structure](../../nextjs/references/structure.md) |
| NEXT-STR-3 | No runtime path from a client entry or public door to server-only code. A `"use server"` file ends the walk: a client gets a reference to the action, not its code. Type-only imports are not runtime. Never baselined | [structure](../../nextjs/references/structure.md) |
| NEXT-STR-6 | `proxy.ts` / `middleware.ts` imports no module | [structure](../../nextjs/references/structure.md) |
| NEXT-UI-2 | A leaf with `allowed_packages` imports no other package, type imports included | [UI](../../nextjs/references/ui.md) |
| NEXT-ARCH-2 | The policy matches the folders; every file belongs to an area. Never baselined | [architecture and quality](../../nextjs/references/architecture-and-quality.md) |
| STR-24 | A file over 400 lines | [structure](../../core/references/structure.md) |

### `slop` (`scripts/checks/slop-check.mjs`)

Runs `ast-grep test` first (a rule that fails its own fixtures fails the check), then scans each rule's scope.

| Rule | Checks | Scope | Text |
| --- | --- | --- | --- |
| CQ-1 | `typeof x === "..."` to learn what a value is (`typeof document` probes are fine) | all | [code quality](../../core/references/code-quality.md) |
| CQ-2 | `unknown`, `object` or an open dictionary in a parameter, return type or alias. Exempt: the one parameter a type predicate is about (`isFoo(x: unknown, y: unknown): x is Foo` exempts `x` only) | all | [code quality](../../core/references/code-quality.md) |
| CQ-4, CQ-5, CQ-5-chain | A value widened to `unknown` and asserted back; `as X` without a `// SAFETY:` comment; `as X as Y` | all | [code quality](../../core/references/code-quality.md) |
| CQ-6, CQ-8, CQ-10 | `Reflect.get/apply`; a symbol named `...Shape`, `...Data`, `...Info`; a field dropped with a conditional spread | all | [code quality](../../core/references/code-quality.md) |
| CQ-7 | `vi.mock`, `jest.mock`, `mock.module` | tests | [code quality](../../core/references/code-quality.md) |
| CQ-9 | The reducer's own accumulator copied (`[...acc]`, `acc.concat`, `acc.slice`, `Object.assign({}, acc)`). Copying an element is linear and passes | all | [code quality](../../core/references/code-quality.md) |
| CQ-9-chain | An eager `.filter().map()`. A lazy iterator (`map.values().filter(f).map(g)`) and an array literal pass | all | [code quality](../../core/references/code-quality.md) |
| DSG-7-literals | A whole-string colour or pixel size, or one inside a `style` attribute. A URL fragment or an anchor is not a colour | production outside the ui leaf | [design](../../core/references/design.md) |
| DSG-7-arbitrary | An arbitrary Tailwind value (`w-[2rem]`) in `className` or `cn(...)`, `clsx(...)` | production outside the ui leaf | [design](../../core/references/design.md) |
| DSG-7-controls, DSG-7-css | A native `input`, `select`, `textarea`, `button`; a raw colour or pixel size in a stylesheet | outside the ui leaf | [design](../../core/references/design.md) |
| NEXT-UI-2 | `process.env` or `import.meta.env` in the ui leaf | ui leaf | [UI](../../nextjs/references/ui.md) |
| STR-9 | `process.env` outside the `env_reader` | production | [structure](../../core/references/structure.md) |
| STR-2 | `export * from` | all | [structure](../../core/references/structure.md) |
| STR-5, STR-5-ambient | A `*.rules.ts` imports a package, or reads the clock, randomness, the environment or the network | `*.rules.ts` | [structure](../../core/references/structure.md) |
| STR-13, STR-13-nested, STR-14 | A repository opens a transaction; a transaction inside a transaction; an external call inside one | repositories, all | [structure](../../core/references/structure.md) |
| STR-16 | Database or repository import in delivery | delivery | [structure](../../core/references/structure.md) |
| STR-18 | `fetch` or a Node I/O import in a pure shared leaf | shared leaves without `io: true` | [structure](../../core/references/structure.md) |
| NEXT-STR-1 | A page or layout `fetch`es the app's own `/api/` | delivery pages | [structure](../../nextjs/references/structure.md) |
| NEXT-STR-3 (marker) | A service, repository or `server_only` file without `import "server-only"` | server code | [structure](../../nextjs/references/structure.md) |
| NEXT-STR-5, NEXT-STR-5-actions | `"use server"` in a door or service; a non-async export from a `"use server"` file | doors and services, production | [structure](../../nextjs/references/structure.md) |
| TEST-2 | A test reads a source file (`readFileSync("src/a.ts")`, `readFile(new URL("./page.tsx", ...))`). Fixtures and temp files are fine; a `*.guard.test.ts` may scan the tree (TEST-8) | tests | [testing](../../core/references/testing.md) |
| TEST-6 | A fixed sleep (`new Promise(r => setTimeout(r, n))`, `await sleep(n)`, `page.waitForTimeout(n)`); a skipped, `fixme` or `todo` test | tests | [testing](../../core/references/testing.md) |

### `repo` (`scripts/checks/repo-check.mjs`)

| Rule | Checks | Text |
| --- | --- | --- |
| STK-1, NEXT-ARCH-6 | Next.js and TypeScript installed; strict in the effective tsconfig (inherited counts); an app router folder; `typecheck` runs `tsc`; `build` is `next build`; `scripts/ci-local` has a check whose command resolves to `next build` (a comment does not count) | [stack](../../core/references/stack.md), [architecture and quality](../../nextjs/references/architecture-and-quality.md) |
| STK-4, STK-11, STK-12, STK-14, STK-21, NEXT-ARCH-5 | zod; vitest or jest; one committed lockfile and no pre-release; one package manager named in `AGENTS.md`; Biome wired and no ESLint | [stack](../../core/references/stack.md) |
| STR-22 | A junk-drawer folder (`utils`, `helpers`, `hooks`, `types`, `lib`, `common`) at the root or the top of `src/` | [structure](../../core/references/structure.md) |
| TEST-9, NEXT-TEST-1 | A `*.rules.ts` has its unit test; a test sits beside the source it tests (for the folders of the policy) | [testing](../../core/references/testing.md), [Next.js testing](../../nextjs/references/testing.md) |
| ARCH-11 | `decision4` in a workflow, `package.json` or `architecture.yaml` | [architecture](../../core/references/architecture.md) |

STK-22 (the Node LTS pin) is not in the pack: a frozen list of supported majors goes stale. Read the dated release schedule in [sources](../../core/references/sources.md) and add the check to the repo. (The blueprint runner [`ci-local.sh`](../../core/references/ci-local.sh) still carries its own list of Node majors; that is the runner's, not the pack's.)

## How the baseline works

`.fitness/baseline.json` holds today's violations, per check, as `key: count`:

```json
{ "version": 1, "arch": {}, "arch_score": 100,
  "slop": { "CQ-5|src/a.ts|x as Foo": 2 }, "repo": { "STK-4|package.json": 1 } }
```

- **A count, not a flag.** The key is rule, file and matched text. Two identical casts in one file are 2; a third is new debt and fails, as does the first in another file.
- **It only shrinks.** A count above the merge base's (`CI_LOCAL_BASE_TREE`) fails: "baseline grew".
- **Paid debt leaves the file.** A count above what the code has fails too, so a fixed line cannot come back. Run `node scripts/checks/<check>-check.mjs --shrink`; it lowers counts and raises `arch_score`, never the other way.
- **Never baselined:** NEXT-STR-3, cycles and NEXT-ARCH-2 always fail.
- **Editing a baselined line makes it new.** The key contains the matched text, so a changed line is a new finding: fix it instead.
- **First adoption:** `--init` writes a check's section once; it refuses to overwrite one. The installer runs it for you.

## Add a rule (a miss becomes a check)

Lauren's ladder: when an agent or a reviewer misses a violation of a documented rule, the miss becomes a check, never a longer prompt.

1. **Find the rule text** in a reference, with its id. No id, no check: write the rule first.
2. **Write the miss as a failing fixture** in `rule-tests/<ID>-test.yml` (`invalid:`), and the nearest legitimate code as a passing one (`valid:`). The passing case is the part that prevents false positives.
3. **Write `rules/<ID>.yml`** until `node_modules/.bin/ast-grep test --skip-snapshot-tests` passes. Give it `metadata.scope` (see `scope-lib.mjs` for the names: `all`, `production`, `tests`, `delivery`, `ui`, `non-ui`, ...). A rule that needs the import graph, a policy key or a config file goes into `arch-lib.mjs` or `repo-lib.mjs` with a test in `tests/`.
4. **Run `bash tests/run.sh`.** The clean `features/` sample must still report nothing. If it does, the rule has a false positive: narrow it.
5. **Try it on a real repo.** What a new rule finds there is that repo's debt: fix it, or let it into the baseline. A rule whose file the merge base does not have may add its first-day findings to the baseline in the same PR (the baseline never grows for an existing rule). Then run `--shrink` once the debt is paid.
6. **Add the row to the tables above** and name the text it enforces.

Keep rule messages generic: no project folder, no product word.

## Proof and limits

`bash nextjs/rule-pack/tests/run.sh` runs the library tests, the ast-grep fixtures, the installer and the checks against a sample app (`features/` and a root `app/`, no `src/`) that must report nothing, and against the same sample with seeded violations that must fail on exactly the seeded rules. It installs its own dependencies unless `PACK_NODE_MODULES` points at a `node_modules` with `@ast-grep/cli`, `archunit`, `yaml` and `typescript`. Last run with `@ast-grep/cli` 0.51.4, `archunit` 2.5.5 and `typescript` 7.0.2, and again against a fresh install of the latest. The installer's dependency step (`pnpm add -D ...`) is not run by `tests/run.sh`, which passes `--skip-deps`; the sample is committed under `tests/fixtures/` because the proof has to be reproducible.

Known limits: ast-grep sees syntax, not types, so a rule is a predicate on shape (CQ-9-chain cannot tell a large array from a small one). `.ts` files are parsed as TSX, so `<T>x` assertions are not seen. Import specifiers are read with a regular expression, not a parser, and `baseUrl` resolution is the first path segment only. `tsc --showConfig` is the project source; a repo with several tsconfigs is read through `tsconfig.json` alone.
