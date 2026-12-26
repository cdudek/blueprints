---
name: decisions
description: How decisions, rules and changes are recorded: class-aware decision records, Given/When/Then rules with a test, open decisions, and the change folder with a human gate before build.
read-when: making a decision with a real alternative, adding or changing a product rule, starting a change, or finding two documents that disagree.
skip-when: the work is a typo, a copy tweak or a change that touches no rule and no decision.
---

# Decisions

A product stays coherent when every decision, rule and change leaves a record an agent can find later. The idea: the Decision4 class of a decision (see [sources](sources.md)) sets how much record it needs; decisions say why, rules say what must be true and which test proves it, and a change folder says what this piece of work is for before any code is written.

## Rules

### ADRs

- **DEC-1: Write an ADR for any decision with a real alternative.** If someone could reasonably have chosen otherwise, record what was chosen, what was rejected and why. Not for obvious choices.
- **DEC-2: One file per ADR in `docs/adr/`, named `NNNN-short-title.md`, written as a class-aware record.** Frontmatter needs `status` (proposed, accepted, superseded, retired, rejected), `date` and `deciders`; a superseded ADR also needs `superseded_by: NNNN`. Add `id`, `supersedes`, `enforces` (the rule ids it backs) and `class`. Body: Title, Context, Decision, then every heading of DEC-18.
- **DEC-3: An accepted ADR is never edited to change its meaning.** A new ADR supersedes it, and the old one gets `status: superseded` and `superseded_by: NNNN`.
- **DEC-4: Keep a generated index at `docs/adr/README.md`.** It lists id, title, status and the rules enforced. Agents read the index first, then open only the ADRs they need. A check fails when the index is stale.
- **DEC-5: Link both ways.** The overriding rules in `CLAUDE.md` link to their ADR; the ADR links to the rule ids.

### Rules with tests

- **DEC-6: Product rules live in `docs/rules.md` as Given / When / Then with a stable id.**

```text
R7 - A deleted item can be restored for 30 days
Given an item the user deleted
When the user opens Trash within 30 days
Then the item is listed with a Restore action
Enforced by: tests/trash.restore.test (or "nothing enforces this yet")
```

- **DEC-7: Every rule names the test that fails when it breaks, or says plainly that nothing does.** A rule with no test is a rule on trust, and the file says so. See [testing](testing.md).
- **DEC-8: Numbers in a rule are measured ones, and the ADR that holds the measurement is named.**
- **DEC-9: Behaviour and its rule ship in one PR.** A new rule describes only what the branch's code does.

### Contradictions and open questions

- **DEC-10: Never resolve a contradiction silently.** When two documents, or a document and the code, disagree, keep both, write a decision record naming the conflict, and ask the owner. Do not pick one and move on.
- **DEC-11: An open decision states the default in force until it is answered.** "Open: captcha on the contact form. Default until decided: rate limit only." Work continues on the default; the answer then supersedes it.
- **DEC-12: A deviation from a shared platform rule cites the ADR it relies on.**

### Change folders

- **DEC-13: Every non-trivial change gets a folder `changes/<date>-<slug>/`.** Typo fixes and copy tweaks do not need one. The folder is the record of the work.
- **DEC-14: The folder holds these records, written in this order.**
  1. `intent.md`: the owner's asks verbatim and dated, job stories (see [ux](ux.md)), and the success measure.
  2. `delta.md`: what the change adds, changes or removes in the living specs, by requirement id (`req-<n>`, see [factory](factory.md)).
  3. `design.md`, for M and L changes only: how it will be built.
  4. `plan.md`: where the code goes, the steps or milestones, how "done" is checked, a `json factory` block, and a `Revisions` section for any later departure from the plan.
- **DEC-15: A high-tier plan needs one approval before build.** Below that tier, the PR with its proof is the approval. A plan that touches data safety, irreversible writes, security or money always needs the owner, never self-approval.
- **DEC-16: After approval the requirements are locked.** Changing one needs a line in `Revisions` and, for a high-tier plan, a new approval. A requirement is done only when its proof exists and passes.
- **DEC-17: The PR links the change folder and lists the rule ids it touches.** A change to a screen with no rule ids is a review finding (see [ci](ci.md)).

### Class-aware records

- **DEC-18: A record carries these fields.**
  - **Class**, with its put-right answer (what it takes to undo it).
  - **Who answers**: the person or role who answers for it.
  - **Rejected alternative**: it must have been viable. A straw man is not an alternative.
  - **Provenance**: what the agent proposed against what the person chose. At Answer: the evidence and challenge the agent supplied.
  - **Class history**: escalations, recorded de-escalations, and any design that lowered the class.
  - **Commits us to**, in place of Consequences: what this ties the team to, and how it could fail later.
  - **Last validated**: a date.
  - **Revisit when**: a condition, not only a date.
- **DEC-19: Which class gets which record.**
  - Undo: a revert puts it right; return the result, with no Decision record.
  - Repair: real work, contained to this team; return the result and choice story (Chose / Over / Because / Commits us to) under `## Decision record` in the PR, not a separate ADR.
  - Migrate: coordinated change involving other people; a record with at least two real options, or one stated as forced with the constraint that forces it. Its ADR still carries every DEC-18 heading. An agent may draft Context and options; the accountable owner chooses. Class, Who answers and Commits us to are required.
  - Answer: the wrong outcome reached someone outside the team with standing to ask, and nothing unmakes it; a record with every field. The agent supplies evidence and challenge, labelled observed, inferred, asked or unknown, with no recommendation; only a person with standing writes the Decision and Commits us to.
- **DEC-20: A record is written before approval, never after.** A Migrate or Answer change is not approved, and an autonomous run does not start it, until the record exists.
- **DEC-21: Records are kept current.** An agent follows a stale record as faithfully as a current one. Mark each record superseded, retired or re-validated (update `Last validated`) when its `Revisit when` condition fires or the code moves on. Retiring a record is a recorded Repair decision; reversing what it decided takes the class of the original decision.

### Hand-backs

- **DEC-22: Implicit-choice and stakeholder questions ride in the Decision4 hand-back.** When handing back, the agent states the choices the change made without being asked (names, defaults, scope cuts) and who else is affected, as part of the hand-back it already writes. No extra record.

## How to apply

1. Create `docs/adr/` with an index and the first ADRs for the stack choices this blueprint set already made (record deviations, not the defaults).
2. Create `docs/rules.md` with the overriding rules first, each with its test or "nothing enforces this yet".
3. Add `changes/`; [factory](factory.md) writes the records.
4. Classify each change with the Decision4 question before anything else (see [compatibility](compatibility.md)). Write the record its class needs (DEC-19).
5. For each change: write the records of DEC-14, pass `factory check`, get approval if the plan is high tier, then build.
6. When a decision is made mid-change, write the record before approval and link it from the plan.

## Checks

- Automatic: ADR frontmatter has `status`, `date` and `deciders`, plus `superseded_by` when superseded; every `supersedes` target exists; the index is regenerated and compared; every rule id in `docs/rules.md` that names a test points to a file that exists; every rule id cited in code or PRs exists.
- Automatic: a change folder has its intent, delta and plan before source edits are allowed (a hook, see [agent-files](agent-files.md)).
- Automatic: every ADR has every DEC-18 heading; records past their `Revisit when` date are listed.
- Review: whether a decision really had an alternative, whether the rejected alternative was viable, whether a requirement is testable, whether a gate was passed by the owner.

## Mistakes to avoid

- Rules in `docs/rules.md` named tests that no longer existed, so the rule was enforced by nothing.
- Two documents that disagreed and an agent that silently followed the newer one.
- An ADR edited after the fact to fit what the code did, which erased the reason.
- A plan approved by the agent that wrote it, for a change that moved money.
- Requirements written as implementation steps, which cannot fail a test.
- An open question parked with no default, so each agent chose its own.
- An ADR written after approval to justify what was built.
- A record nobody revisited, followed by an agent long after its reasoning stopped holding.
- A Repair decision dressed up as an ADR, burying the ones that matter.
