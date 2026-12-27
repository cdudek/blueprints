---
name: core
description: The stack-agnostic briefing an AI agent follows to set up and grow a new product
read-when: starting a new product, or changing how an existing product is set up
skip-when: a one-line fix that touches no convention
---

# Core blueprint

This is the briefing you would otherwise repeat at the start of every project. Read this file first, then open a reference only when you reach its step. The references hold the rules, the reasons behind them and the checks that keep them true.

It describes, it does not implement. Use the latest stable version of every tool at build time and read its current docs before writing code. Where a stack blueprint exists ([Next.js](../nextjs/BLUEPRINT.md), [FastAPI](../fastapi/BLUEPRINT.md)), it applies this core to that stack and wins on stack details.

## Rules that override everything

1. **Classify, then ask before breaking once live.** Before any change, ask the Decision4 v1 question: "If this turns out to be wrong, what does it take to put right?" The answer is a class (Undo, Repair, Migrate, Answer) that fixes what you hand back. In the dev phase (no real users and no data worth keeping), break freely. The live phase starts on the first user outside the team, the first real customer data or the first public launch, whichever comes first; from then on every change to schema, APIs, events, job payloads, URLs or MCP tools stays backwards compatible, and a breaking change is at least Migrate. Before any breaking change, ask exactly: "This change breaks existing behaviour: <what breaks, for whom>. If this turns out wrong, it takes <what it takes to put right>, so I class it <Undo|Repair|Migrate|Answer>. Are we live, and may I break this? If yes, I will do it as a recorded exception and hand back what that class requires (<the hand-back for the class>). If no, I will do it in compatible steps (expand, migrate, contract)." See [compatibility](references/compatibility.md) and [sources](references/sources.md).
2. **Docs win over code.** When code and PRODUCT.md, DESIGN.md or a rule disagree, change the code or change the doc on purpose. Never let them drift.
3. **One way to do each thing.** One env module, one client per external service, one event registry, one head pipeline, one `ui/`. A second way is a defect.
4. **Every rule has a check or says it has none.** Enforce what can be enforced in CI. Write down what is left to review.
5. **Never read secret values.** Agents handle secret names and metadata, never values or `.env` files. See [env-and-secrets](references/env-and-secrets.md).

## Build order for a new product

Follow the steps in order. Each step names the references to read.

1. **Product.** Write PRODUCT.md with the owner: who it is for, their hopes and dreams, what it will not do, the vocabulary. [product](references/product.md), [copy](references/copy.md)
2. **Agent files and plugins.** Declare the workflow plugins in `.claude/settings.json`, set up the Factory (`factory init`, `factory verify-setup`), install anti-slop and add the Decision4 contract and boundary map, then check the result. Then add CLAUDE.md sections, `docs/rules.md` and `docs/adr/`. [agent-files](references/agent-files.md), [factory](references/factory.md), [decisions](references/decisions.md)
3. **Stack and structure.** Pick the stack blueprint, lay out modules, `ui/`, `clients/`, `i18n/`. Add the verify command and minimal CI (format, lint, typecheck, test, one required check) before any other code, with anti-slop and the slop metrics as their own CI step. Write `ARCHITECTURE.md`, then `architecture.yaml` and the `fitness` target with its baseline in the same step, so boundaries and the architecture score are gated from the first commit. Add the structure test (STR-34) with the first folders. [stack](references/stack.md), [structure](references/structure.md), [architecture](references/architecture.md), [naming](references/naming.md), [ci](references/ci.md), [code-quality](references/code-quality.md)
4. **Design and UX.** Write DESIGN.md and `docs/ux/` (interaction, information architecture, glossary, sitemap). Build the central `ui/` before the first screen. [design](references/design.md), [ux](references/ux.md), [interaction](references/interaction.md)
5. **Data.** Postgres, the ORM, repositories per module, the first migration. [data-and-migrations](references/data-and-migrations.md)
6. **Config and secrets.** One env module, `.env.example`, Secret Manager, keyless CI. [env-and-secrets](references/env-and-secrets.md)
7. **External services.** Every networked vendor behind an interface and a factory with a fake provider. [clients](references/clients.md), [email](references/email.md)
8. **Sign-in and access.** Magic link, email and password, Google. Access checks in layers. [auth](references/auth.md), [security](references/security.md)
9. **Public surface.** Forms, SEO and GEO, i18n, tracking, legal pages. [forms](references/forms.md), [seo](references/seo.md), [i18n](references/i18n.md), [tracking](references/tracking.md), [legal](references/legal.md)
10. **Full quality gates.** Every test layer in the verify command, scanners, the required `ci` check complete. [testing](references/testing.md), [ci](references/ci.md)
11. **Ship.** Container, health endpoints, staging, production, logs. [release-and-deploy](references/release-and-deploy.md), [observability](references/observability.md)
12. **MCP, when the product exposes one.** [mcp](references/mcp.md)

A product is ready for its first user when every step is done, the verify command passes, the legal pages are filled and reviewed, and production serves the expected build.

## Files every product carries

```text
CLAUDE.md, AGENTS.md      how agents work here; links everything below
REVIEW.md                 what the AI reviewer checks
PRODUCT.md                who, why, what not, vocabulary
DESIGN.md                 tokens, type, components, do and don't
docs/rules.md             product rules as Given/When/Then, each naming its test
docs/adr/                 class-aware decision records with their rejected alternatives
ARCHITECTURE.md           how the system is built, at the root or in docs/; `factory go` needs it
architecture.yaml         modules, doors, allowed edges, table owners, fitness gates and budgets
boundary-map.yaml         Decision4 floors per path, key, store, API, credential, environment
docs/working-agreements.md  dated owner decisions
specs/, changes/          the Factory's living specs and change folders
.config/checks/           gate rules and baselines
tests/, scripts/          fixed layouts (TEST-22, STR-33)
docs/ux/                  interaction.md, information-architecture.md, glossary, sitemap
.env.example              every config key, explained
```

## Changing an existing product

Run the change through the per-change process in [factory](references/factory.md) (`/factory:run`). Find the reference for the area you touch, follow its "How to apply" for changes, and run its checks. When a rule here no longer fits a product, record the exception as an ADR in that product. When it no longer fits any product, change this blueprint.

## All references

product, design, ux, interaction, copy, structure, architecture, clients, stack, data-and-migrations, compatibility, auth, security, forms, email, env-and-secrets, naming, code-quality, i18n, tracking, seo, legal, agent-files, decisions, testing, ci, release-and-deploy, observability, mcp, factory, sources. All live in [references/](references/).
