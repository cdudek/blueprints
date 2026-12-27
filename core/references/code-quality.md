---
name: code-quality
description: Code-level rules against low-evidence code and slow decay, enforced by the anti-slop rules and slop metrics in their own CI step
read-when: setting up linting in a new product, adding or changing a lint rule, or reviewing generated code
skip-when: docs-only changes
---

# Code quality

Agents produce code that compiles but hides what it knows: values widened to `unknown`, types asserted back without proof, modules mocked instead of given a real seam. The rule behind this file is simple: code keeps the evidence it has, parses at the boundary, and justifies every place it overrides the type system. In TypeScript products a vendored lint ruleset, [anti-slop](https://github.com/dmmulroy/anti-slop) (MIT), enforces most of it through Oxlint. Biome handles general TypeScript linting and formatting; it cannot run the Oxlint JavaScript plugins used by anti-slop.

## Rules

### Evidence

- **CQ-1 Parse at the boundary, never narrow ad hoc.** Untrusted input (requests, env, files, third-party responses, tool arguments) is parsed once at the edge with a schema (see [structure](structure.md) STR-9). Inside the product, values are typed. No scattered `typeof` checks to find out what something is. Existence probes (is `document` defined) are fine.
- **CQ-2 No `unknown` in contracts.** Function parameters, return types and type aliases do not resolve to `unknown`, `object` or an open dictionary of `unknown`/`any`. Exceptions: the subject of a type predicate, and an error's `cause`.
- **CQ-3 Never widen what you know.** Do not assign a known value to a broader type and lose its keys or shape. Use `satisfies` to check against a type while keeping inference.
- **CQ-4 Never widen then assert back.** Moving a value to `unknown` or a broad record and later asserting the narrow type fabricates evidence. Keep the narrow type, or parse.
- **CQ-5 Every type assertion carries a reason.** A non-const assertion has a comment right above it: `SAFETY: <the invariant that makes this true>`. No chained assertions (`as X as Y`).
- **CQ-6 Typed access, not reflection.** No `Reflect.get` or `Reflect.apply` where a typed property access or call works.

### Tests

- **CQ-7 No module mocking.** Tests do not replace modules (`vi.mock`, `jest.mock` and friends). Dependencies get a real seam: the fake provider of a client ([clients](clients.md)), a passed-in function, or a real Postgres ([testing](testing.md)). A test that needs a module mock is pointing at a missing seam.

### Readability and cost

- **CQ-8 Names say what a thing is**, not its form. No `Shape`, `Data`, `Info` suffixes on locally owned symbols.
- **CQ-9 No accidental quadratic work.** No accumulator copies inside reducers (spread, `concat`, `slice`, `Object.assign({}, acc, ...)`). Mutate a fresh local accumulator and return it. No eager `filter().map()` chains on large arrays where a single pass or a lazy iterator works.
- **CQ-10 Omit fields explicitly.** No `...(cond ? { a } : {})` to drop a field; decide whether the field is absent or `undefined` and write that.
- **CQ-11 Blank lines carry structure.** Blank lines between top-level declarations, around multiline bindings and before control flow. The lint autofix inserts them; the formatter handles the rest.

### Slop metrics

Agents degrade code over many iterations while tests stay green. SlopCodeBench (Orlanski et al., arXiv 2603.24755) measured agent code getting worse in about 80% of multi-step tasks (complexity concentrating in a few functions, duplication growing), at roughly double the erosion and verbosity of human-maintained repos. Quality prompts lowered the starting level but did not change the slope, and raised cost. So the trend is enforced in CI, not asked for in a prompt.

- **CQ-18 Measure erosion.** Per function, mass = cyclomatic complexity x sqrt(lines of code). Erosion is the share of total mass held by functions with complexity above 10. Compute complexity and lines of code with a metrics collector, separately from the Biome and Oxlint rule runs. A PR may not raise erosion above the merge base.
- **CQ-19 No new complex functions.** Track every function above complexity 10 by an exact fingerprint: file, symbol, metric and function-content digest. The committed baseline may only shrink against the merge base: no added fingerprint, replaced digest or raised metric. An unchanged hotspot passes; a new complex function fails; a changed hotspot passes only when its measured complexity decreases (or falls below the threshold), with its old allowance removed or reduced. Report the count and maximum too; aggregate counts never substitute for the per-function check.
- **CQ-20 Measure verbosity and duplication.** Clone ratio (duplicated lines over all lines) and pattern hits from the vendored anti-slop rules run by Oxlint over lines of code. A PR may not raise either above the merge base. Repeated scaffolding (the same argument parsing in nine branches) is extracted, not copied.
- **CQ-21 Ratchet, not snapshot.** Metrics are compared with the merge base and stored per merge so the trend is visible. Hotspots found on adoption go into the baseline and may only shrink ([structure](structure.md) STR-35).
- **CQ-22 Refactor checkpoints.** After every few feature PRs to the same module, or when a dispatcher or entry function keeps growing, the next change in that module is a refactor that lowers its erosion before new behaviour lands.
- **CQ-23 Prompts are not the guardrail.** Agent instructions may ask for simple code, but the CI step decides. Never lower a metric gate because a prompt "already covers it".

- **CQ-24 AI review adds design questions.** Composability, hidden dependencies, surprising side effects, idiom and domain vocabulary are checked inside the existing review (see [ci](ci.md) CI-32). They are questions, not scores.

- **CQ-25 Structure is part of quality.** The file limit (STR-24), banned names (STR-22) and cleaning moved code (STR-35) are in [structure](structure.md) and fail the build like any other gate.

### The ruleset

- **CQ-12 TypeScript products vendor anti-slop.** Install it with its agent skill (`npx skills add dmmulroy/anti-slop --skill install-anti-slop`, then ask the agent to install anti-slop). It copies the rules into the repo (under `.config/checks/anti-slop/`; move them there if the skill writes elsewhere), adds Oxlint and its plugin package at matching exact versions, enables every generic rule as an error, and validates the result. Keep Biome as the general linter and formatter. Disable Oxlint's defaults and built-in rules except `oxc/no-accumulating-spread`: this one allowed built-in rejects quadratic work caused by spreading an accumulator inside a loop. Enable the vendored anti-slop JavaScript plugin rules (plus the Effect group only under CQ-14). Biome cannot load these Oxlint plugins.
- **CQ-13 The vendored rules are ours.** It is not an npm dependency. Read the rules, change them when a rule does not fit, and record every change as an ADR ([decisions](decisions.md)). Update through the same skill ("update anti-slop while preserving local customizations"), never by overwriting the folder.
- **CQ-14 Effect rules only with Effect.** The separate Effect rule group is enabled only in products that depend on Effect.
- **CQ-15 Agent folders and the vendored rules are excluded from linting and formatting.** `.claude/`, `.agents/`, `.codex/` and similar, plus the rules folder itself. Do not ignore every dot-folder.
- **CQ-16 Slop has its own CI step.** The `slop` target runs the anti-slop rules and the slop metrics in CQ-18 to CQ-23 as a separate job in the required check ([ci](ci.md) CI-24), next to the Biome `lint` job and the `arch` job, not folded into them. For TypeScript, the rule run is Oxlint with only the vendored anti-slop rules enabled; the metric collectors run separately within `slop`. TypeScript module boundaries stay with ArchUnitTS in the architecture checks in [structure](structure.md).
- **CQ-17 Python products apply CQ-1 to CQ-10 in spirit** with their own linters and type checker in strict mode, and the slop metrics with a complexity tool and a clone detector. There is no vendored ruleset for Python yet.

## How to apply

1. New TypeScript product: install anti-slop with its skill during step 3 of the build order, before the first feature, so nothing has to be grandfathered.
2. For TypeScript, run Biome lint with fix and format, then run Biome checks and the separate Oxlint anti-slop rules. Commit only when both pass.
3. Add the `slop` target (Oxlint restricted to vendored anti-slop rules, plus metric collectors against the merge base) and its own CI job in the required check.
4. Existing product: install it, then freeze today's violations in a baseline that can only shrink ([structure](structure.md) quality ratchet). New code passes every rule.
5. When a rule blocks correct code, fix the code first. If the rule is wrong for this product, change the vendored rule and write the ADR in the same PR. Never disable a rule inline.

## Checks

- Automated, in `lint` and `format-check`: Biome for general TypeScript linting and formatting.
- Automated, in the separate `slop` CI job: Oxlint with only the vendored anti-slop rules enabled, every generic rule as an error; erosion, complex-function count, max complexity, clone ratio and verbosity compared with the merge base. The installed ruleset matches its recorded provenance (no silent edits).
- Review: whether a parse happens at the right boundary, whether a `SAFETY` comment states a real invariant, whether a new seam replaces a mock properly. The rules are syntactic and local; they do not follow imported types across files.

## Mistakes to avoid

- `const x = input as unknown as User` to make a type error go away.
- `Record<string, unknown>` as a function contract, so every caller loses type checking.
- `vi.mock("./db")` in a test that should run against a real database.
- Installing anti-slop as a package or pinning it as a fixed dependency, then losing local changes on update.
- Enabling the Effect rules in a product that does not use Effect.
- Replacing Biome with Oxlint for general linting, leaving Oxlint defaults enabled, or trying to load the anti-slop Oxlint plugins into Biome.
- Trusting green tests as proof of quality: a 1,000-line `main()` with complexity in the hundreds can pass every test.
- Measuring slop once at the end instead of per PR, when the trend is already baked in.
