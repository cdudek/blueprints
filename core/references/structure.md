---
name: structure
description: The stack-agnostic layout and boundaries of a product: modules, operations, data ownership, delivery layers and the quality ratchet.
read-when: setting up a new product, adding a module, a table, an operation or a delivery layer, or when a boundary check fails.
skip-when: changing copy, styling or content that touches no module or boundary.
---

# Structure

Build every product as a modular monolith: one deployable, split inside into modules that each own one business capability and its data. Delivery layers (routes, actions, webhooks, jobs, MCP) are thin and call modules. The one idea: an agent can change one capability without silently changing another capability's data or bypassing its rules, and tests, not prose, keep it that way.

## Rules

### Modules

- **STR-1 One module per business capability.** Name it after the domain (orders, billing, accounts), not after a framework or its first consumer. Opening the modules folder shows what the product does.
- **STR-2 A module has a public door and a private inside.** The door lists, by name, everything other code may use. Repositories, tables and helpers stay private. No wildcard re-exports. Inside a module use relative imports, never its own door.
- **STR-3 Dependencies are declared, point one way and never cycle.** A cycle means two modules are one module with two names. Declare allowed edges in one machine-readable policy file, `architecture.yaml`, and gate it with the fitness checks (see [architecture](architecture.md)).
- **STR-4 A module has a fixed inside, from the first file.** `modules/<capability>/` holds the public door, role-suffixed files (`*.service`, `*.repository`, `*.rules`, `*.schema`, `*.types`, table definitions) with their tests, and `ui/` with `components/` (and `screens/` where the router does not hold them). It may have topic subfolders, one level deep and no deeper, for example `comments/sessions/`. No folder in `src/modules/`, `scripts/` or `tests/` holds more than 12 files; tests count, fixtures do not. In Python the file name is the role (`service.py`).
- **STR-5 Rules are pure.** Pricing, eligibility and allowed transitions are functions of their inputs: no database, network, clock, randomness or environment. The service passes those in. Pure code is tested without mocks.

### Operations

- **STR-6 Every operation declares its access.** One of `user` (signed-in caller, names the resource permission it checks), `public` (anyone, declares validation and abuse controls), `webhook` (called only by a route that verified the sender) or `job` (called only by a trusted scheduler or worker). A function's name grants nothing. Reads are operations too.
- **STR-7 System operations are called from the outside edge only.** `webhook` and `job` operations are never called by a page, action, component or user operation.
- **STR-8 Expected failures are typed results, unexpected ones throw.** Validation, not found, conflict, not allowed and not signed in come back as a result whose error is a closed set of codes, so the UI branches on the kind. Bugs and outages throw.
- **STR-9 Parse at the edge, then trust the types.** Untrusted input (forms, webhook bodies, env) is parsed once where it enters. Code behind the edge does not re-check it.
- **STR-10 State changes are safe under concurrency and retries.** Status is an enum. Transitions are conditional updates on the expected current state, and the code checks that a row changed. A lost update is reloaded, never reported as success.

### Data

- **STR-11 One owning module per table.** Only the owner writes it, through its repository. Other modules ask the owner. A direct read by another module is a declared exception: one file, one table, a reason.
- **STR-12 Foreign keys across modules are kept.** Do not drop a constraint to avoid an import edge. Owners of both tables review it together.
- **STR-13 One place owns each transaction.** The service operation that needs atomicity opens it. Repositories run inside the transaction they are given and never open, commit or roll back one.
- **STR-14 No external call inside a transaction.** The transaction records what must happen, a retryable job does it. See [clients](clients.md) and [data-and-migrations](data-and-migrations.md).
- **STR-15 A process that spans modules is a named workflow.** One owner, and it answers four questions in its header: is it retry-safe, what happens on duplicates, how does it recover, does it survive a restart. A workflow sequences operations, each its own atomic step, and never opens a transaction.

### Delivery layers

- **STR-16 Routes, actions, webhooks, jobs and MCP tools are thin.** Each parses input, reads the session, calls one operation or one workflow, and returns a small result. No database access and no business rules there. MCP is one more layer on the same operations, see [mcp](mcp.md).
- **STR-17 Raw records never reach the client.** Operations return domain records, the delivery layer maps them to small DTOs.

### Shared code

- **STR-18 `shared/` is generic and does no I/O.** Session type, access helper, result type, the one env reader. It imports no module and no client.
- **STR-19 Everything visual sits under a `ui/` folder, and what a piece knows decides which one.** It knows a feature (an order row): `modules/<capability>/ui/components/<name>/`, and other modules take it through that module's door. It knows no feature: the shared `ui/{components,layouts}/<name>/`. Size does not matter: there are no levels such as `primitives`, `elements` or `patterns`, because no test tells them apart (a stepper is made of two buttons, a toast of none). Theme, icons, motion and the styleguide sit beside `components/` and `layouts/`. Shared `ui/` imports no module. Each folder has an index that lists what it exports; there is no root barrel. See [design](design.md).
- **STR-20 `clients/` holds one folder per networked external service.** See [clients](clients.md).
- **STR-21 `i18n/` holds routing, message loading and typed keys.** It imports no module. See [i18n](i18n.md).
- **STR-22 No catch-all names, at any depth, for folders or files:** `parts`, `utils`, `utilities`, `misc`, `common`, `helpers`, `wrappers`, `stuff`, and names after a milestone or removed code (`m15`, `migration-parts`, `brand-v4`, `ux-redo`). Top-level `hooks`, `types` and `lib` are banned too. Such a name says what code is, or when it arrived, not what it is for. Put the code with the capability or piece it serves.
- **STR-23 Single-use helpers stay beside their caller.** Extract on the second consumer. Duplication is cheaper than the wrong abstraction.

### Boundary map

- **STR-25 `boundary-map.yaml` sits at the repo root, next to the architecture policy file.** It is the Decision4 boundary map (v1, see [sources](sources.md)): it sets a floor class per path, config key, data store, external API, credential and environment, so a class comes from where the ground changes, not from mood. It validates against the pinned schema URL (see [ci](ci.md)).
- **STR-26 Typical floors.**
  - Migrate: migration paths, schema definition files, published contracts (HTTP API schema, events, MCP tools, job payloads), auth configuration, public URLs. Every migration path and schema definition file (including module table definitions and ORM schema files) starts at Migrate in `boundary-map.yaml`. Explicit selectors cover them even when a broader module entry says Repair; use the actual stack paths and highest-floor-wins, and keep coverage current when files move.
  - Answer: production data and its credentials, legal pages, user email addresses, payments, deletion jobs, production IAM and DNS, signing keys.
  - Repair: an internal module, `clients/`, shared config. Undo: copy, styling, tests, docs.
- **STR-27 The map marks ground, not decisions.** Each entry gives the floor, one line of put-right and the answerer. An agent proposes a class at or above the floor and logs a map gap on unmapped ground. Changing the map needs the owner's review.
- **STR-28 The map covers its own trust ground at Migrate.** One entry (answerer: the owner) selects `boundary-map.yaml`, `.github/**`, the agent hooks and settings, and the repo's gate scripts. Restoring a floor or a gate needs the owner, so lowering one is never a side effect of a feature PR. List only paths that exist.

### Folders

- **STR-29 The top level is a fixed allowed list.** Visible folders: `src/` (or `apps/` and `packages/`, STR-37), `public/`, `tests/`, `scripts/`, `docs/`, `changes/`, `specs/` (the Factory's living specs, FAC-6) and named stack folders such as `drizzle/` or `alembic/`. Dot-folders: `.github/`, `.claude/`, `.config/`, `.factory/` and the tracker's folder. Root files only from a named list: `README.md`, `CLAUDE.md`, `AGENTS.md`, `REVIEW.md`, `PRODUCT.md`, `DESIGN.md`, `ARCHITECTURE.md`, `architecture.yaml`, `boundary-map.yaml`, `.env.example`, `.gitignore`, `Makefile`, plus the manifests, lockfiles, container files and tool configs the stack names. Gate rules and baselines live in `.config/checks/`. Forbidden at the root: `test/`, `e2e/`, `quality/`, `.fitness/`, `lint/`, `tools/`, `ops/`, `vendor/` and similar. A new top folder needs an ADR amendment.
- **STR-30 `src/` holds a fixed set of folders, and routing holds delivery only.** The routing folder (`app/`) has routes and private `_` folders for the app frame, request helpers, workflows and page composition. Business code lives in `modules/`. Imports go downward, from `app/` to a module to shared code, always through the door, and never in a cycle.
- **STR-31 One folder per component.** `components/<name>/`, shared or in a module, holds a file named after the folder, plus its test, styles, private parts and the hooks only it uses. A hook that several components use gets its own folder. `components/` holds folders only.
- **STR-32 A folder serves one thing.** No loose files next to component folders: `components/`, `layouts/` and `screens/` hold folders only.
- **STR-37 The number of apps and repos decides where shared `ui/` lives.** The inside is the same every time.
  - **One app:** `src/ui/`.
  - **Several apps in one repo:** `apps/<app>/src/` and `packages/<name>/` take the place of the root `src/`. What two apps use is in `packages/ui/src/`, what one app alone shares is in `apps/<app>/src/ui/`.
  - **Apps in several repos:** one library repo, published as a versioned package, with the same inside. Each app keeps its own `src/ui/` for what only it shares. The rules are in [design](design.md) DSG-17.
  - **Choosing:** start with one app. Apps that change together belong in one repo. Take a library repo only when the products must stay in separate repos and really share pieces.
- **STR-33 Scripts live only in `scripts/`, in subfolders by job:** `ci/`, `dev/`, `release/`, `ops/`, `quality/`, `migrations/`. The only files at the root of `scripts/` are these blueprint-synced entry points: `ci-local`, `ci-select`, `deps-land`, `harness-audit`, `legacy-guards-test.py`. They stay there because the Factory, CI, checksum locks and each other name those paths. A script test sits in the subfolder of what it tests and its name ends in `-test` (`gates-test.py`, `gates-test.mjs`); it need not share a script's name. Tests of the root entry points sit in `scripts/ci/`. Default pytest and Vitest patterns do not collect `-test` files, so the required test job runs them by name.
- **STR-34 A structure test runs in the required test job.** It checks the root, `src/`, `tests/`, `scripts/`, component folders, names, folder and file limits, and where test files sit. Test files count and are never skipped. It reads the real tree with `git ls-files --cached --others --exclude-standard`, so it speaks before the commit, and drops deleted files. It has three lists: allowed names; pending names, each with the milestone that removes it (only shrinks); forbidden names (only grows). Every check has a self-test that plants a violation and proves the check fails.
- **STR-35 No baseline names a production file.** Clean code when you move it; do not record the debt again at its new path. A new product starts and stays with empty baselines. An existing product adopting a gate may freeze what it finds. Baselines only shrink.
- **STR-36 Moves are scripted.** One map of old path to new path, one script that applies it and rewrites the imports. It can be run again on a branch that is behind.

### Size

- **STR-24 No source or test file is longer than 400 lines.** Split by responsibility. Files a tool generates, or the repo syncs unchanged from a blueprint, are not the product's source. No dead code: unused files, exports and dependencies fail the build.

The per-repository Decision4 set is exactly the AGENTS.md upstream contract, the PR template section and `boundary-map.yaml`. It has no job, workflow or check; checker code and `tests/decision4/*` belong only in the shared host (CI-26).

## How to apply

Generic layout (names are defaults, the stack blueprint maps them to real folders):

```text
src/
  app/            delivery layer only: pages, actions, route handlers, webhooks, MCP
    _workflows/   named cross-module processes
  worker/         job entry point, calls job operations
  modules/
    orders/
      door        public surface, listed by name (browser-safe and server-only variants)
      service     operations with declared access, transaction boundary
      repository  this module's queries, private
      rules       pure decisions
      schema      input parsing
      types       result and error codes
      tables      tables this module owns
      ui/components/<name>/  one folder per business component, built from the shared ui/
  clients/<svc>/  interface, factory, providers (real, fake, noop)
  shared/         result, session, access, env: generic, no I/O
  ui/             components, layouts, styleguide, theme, icons, motion
  db/             client, transaction gateway, schema composition
  i18n/           routing, messages, typed keys
architecture.yaml  the policy file: modules, doors, allowed edges, table owners, read exceptions, fitness rows
boundary-map.yaml  Decision4 floors by path, key, store, API, credential, environment
.config/checks/    gate rules and baselines (only shrink)
tests/            the fixed tree of TEST-22
scripts/          grouped by job (STR-33)
```

New product:

1. Write the policy file first: modules, edges, table owners. An empty module list is fine. Write `boundary-map.yaml` with the typical floors of STR-26 for the ground the product has.
2. Add the architecture tests before the first feature, so every rule is a hard failure from the first commit and the baselines are empty.
3. Add a module by creating its door, service, repository and tables, then declare its edges and its tables in the policy file.
4. Wire delivery layers last, each calling one operation.

Put the structure test (STR-34) in place with the tree, before the first feature. On adoption, list today's wrong names as pending, each with a milestone, then move with a script (STR-36).

Changing later: touch one module at a time. If a change needs another module's data, call its operation or add a declared read exception. Moving a file with baselined findings means fixing them in the same change (STR-35).

## Checks

Enforced automatically, in the required CI job:

- `boundary-map.yaml` validates against the pinned schema, and every module path, table and credential the policy names is covered by an entry or a logged gap. A coverage check enumerates migration and schema definition files from the migration/ORM configuration and verifies their effective floor is at least Migrate; a missing or lower entry fails, rather than merely logging a gap.
- Imports respect doors, declared edges and the one-way rule, with no cycles at module and file level.
- Only a table's owner imports its definition and writes it. Read exceptions match their declared file and table exactly.
- Delivery layers contain no database access. System operations are called only from the outside edge.
- Every operation declares an access policy. A test lists them all and fails on a missing one.
- Rules files import nothing impure. `shared/` and `ui/` import no module, client or database.
- No external call and no nested transaction inside a transaction callback.
- File size limit, unused code, duplicated code.
- The structure test (STR-34): root, `src/`, `tests/`, `scripts/`, component folders, catch-all names and test placement.
- Architecture tests include deliberate-violation fixtures to prove each rule fails when it should.

The quality ratchet: new violations fail the build. Existing ones, found on adoption, are frozen in a baseline file under `.config/checks/`, one line per finding, and a PR may only delete lines from it (STR-35). The check compares with the merge base of the target branch and fails closed on a parse or git error. A tool upgrade that changes detection goes in its own PR that regenerates the baseline. A greenfield product has an empty baseline. Leaks of server code or secrets into browser code are never baselined.

Left to review: that a callee given the transaction really uses it, isolation level choices, indirect call paths, and whether a module name matches the domain.

## Rejected

- **Flat `components/` folders.** Unrelated files, tests and styles pile up side by side.
- **Levels of components** (primitives, components, patterns). People and agents sort the same piece differently, and the split answers no question. The styleguide shows the kinds as headings instead (DSG-9).
- **Catch-all folders and files** (STR-22).
- **Exceptions by line, folder or pattern** in a structure or quality gate. Fix the code, or change the rule with an ADR.
- **Recording debt instead of cleaning moved code** (STR-35).
- **Moving files by hand** (STR-36).
- **A second checker or a second policy file.** One checker reads `architecture.yaml`.

## Mistakes to avoid

- Business logic placed in a route to satisfy an import checker. The check passes and the boundary is gone.
- Dropping a foreign key so two modules need no shared import.
- A repository importing an HTTP error type because the first consumer was a route.
- A baseline that grows "just this once". It never shrinks again.
- A policy file edited to allow a new edge without a reason recorded next to it.
- Checks written but not wired into the required CI job. They are decoration.
- Inventing ports and interfaces for the database or for code with one implementation.
- Top-level folders named after technical roles, so every feature is spread across all of them.
- A map with one catch-all Repair entry, so nothing was ever classed higher.
