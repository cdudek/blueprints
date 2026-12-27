---
name: factory
description: The process every change runs through: the Factory's setup, change folder, questions, approval, milestones, merge and issue rules.
read-when: starting or changing any non-trivial change, or setting up the Factory in a product.
skip-when: the work is a typo or copy tweak that needs no change folder (see decisions).
---

# Factory

The Factory is the default tool that runs a change from a ticket or an idea to merged code. Start it with `/factory:run`. Decision records and rules are in [decisions](decisions.md).

## Rules

### Setup

- **FAC-1: The engine is pinned.** `.factory/factory.yaml` holds `engine: 2.x`. Setup: enable the `factory@cct` plugin, install the engine, run `factory init` and `factory verify-setup`.
- **FAC-2: `.factory/factory.yaml` is the config.** Keys: `engine`, `tracker` (linear, github, beads or beans; Linear is the default), `roles`, `checks` (default `scripts/ci-local --cheap`), `ci`, `autoMerge`, `design`. Everything else under `.factory/` is run state and stays gitignored.
- **FAC-3: `ARCHITECTURE.md` exists,** at the root or in `docs/`. `factory go` refuses without it.
- **FAC-4: The repo has a verify skill,** `.claude/skills/verify/`, with a feature map. `factory verify-setup` writes it.

### Records

- **FAC-5: Each change has a folder** (DEC-13) with `intent.md`, `delta.md`, `design.md` (M and L changes only) and `plan.md`, which carries a `json factory` block.
- **FAC-6: Living specs sit in `specs/<YYYY-MM>/<YYYY-MM-DD>__<feature>.md`.** Requirement ids are `req-<n>`.
- **FAC-7: Holdout scenarios live outside the repo** and are never committed.

### Plan and approval

- **FAC-8: Questions come in rounds** of at most 5 numbered questions, each with a recommendation, until nothing is open.
- **FAC-9: One approval, only for a high-tier plan.** Below that, the PR with its proof is the approval.
- **FAC-10: `factory check` plus that approval is the whole plan review.** There is no separate review pass.

### Build and merge

- **FAC-11: Milestone PRs merge into `integration/<slug>`;** one release PR goes to main.
- **FAC-12: The Factory arms auto-merge on every non-release PR once CI is green.** The release PR, migrations, vetoed PRs and PRs that touch `terraform/**`, permissions, secrets or CI gates are never auto-armed and go to the owner (see [ci](ci.md) CI-21).
- **FAC-13: Issue titles are `[project] - [type] - [Rn…] - subject`,** plus a `change:<name>` label.

## How to apply

1. Set up once per product (FAC-1 to FAC-4). Do not run a second process beside it.
2. Per change: run `/factory:run`, answer the questions, approve a high-tier plan, review the release PR.

## Checks

- Automatic: `factory check` checks the plan; `factory go` refuses without `ARCHITECTURE.md`.
- Review: whether a recommendation is safe, and whether the PR's proof covers the requirements.

## Mistakes to avoid

- Committing holdout scenarios or run state.
- Two process tools in one repo, each with its own folder and gate.
