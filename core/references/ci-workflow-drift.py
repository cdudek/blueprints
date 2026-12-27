#!/usr/bin/env python3
"""CI-43/CI-44 drift guard: the workflow's `--check` steps must match the runner's config, and `changes` must select the jobs.

Usage: python3 scripts/ci/ci-workflow-drift.py [--root DIR] [--workflow PATH]
Reads the REPO CONFIG of scripts/ci-local, .github/ci-paths.json and .github/workflows/ci.yml (needs PyYAML). Fails unless
  - every check in CHECK_NAMES (plus docs-format and docs-links, which the runner adds) except
    LOCAL_ONLY_CHECKS has exactly one `scripts/ci-local ... --check <id>` step,
  - that step sits in the job named after the check's CHECK_STAGES entry (e2e-smoke runs in `build`); docs-format and docs-links
    sit in `changes`,
  - the `changes` job (`if` not a draft) runs the canonical select step (CI-44) and every stage job needs it and runs only when
    `changes` selected it; the jobs in .github/ci-paths.json (default static, unit, build, extras) are the stage jobs,
  - no step runs another check, or runs ci-local without --check, and `ci` needs every job with check steps,
  - the `ci` job (`if: always()`) needs exactly the jobs with check steps and has one step: env exactly NEEDS, DRAFT and JOBS,
    run exactly the canonical gate text (GATE_RUN), whose jq asserts `keys == want` (the sorted JSON list of those jobs, literal),
    `changes` succeeded, every selected job `success` and every unselected job `skipped`, so a dropped job fails closed,
  - no check step runs under another shell, directory or environment: no `shell` (or only `bash`), no `working-directory`, no env
    that sets PATH, BASH_ENV, ENV, SHELLOPTS, NODE_OPTIONS, PYTHONPATH, PYTHONSTARTUP, PYTHONHOME, PERL5OPT, RUBYOPT,
    GIT_CONFIG_GLOBAL, GIT_CONFIG_SYSTEM or a BASH_FUNC_, LD_ or DYLD_ name (any case), on the step, its job or the workflow (`defaults.run` too),
  - no check step is neutralised: its run is exactly `bash scripts/ci-local --ci --check <id>` (repeatable), its `if` is
    absent or exactly `${{ !cancelled() }}`, and neither it nor its job sets a truthy `continue-on-error`.
Wire it into the repo's workflow-lint check, next to actionlint and zizmor.
"""
import argparse
import importlib.machinery
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import yaml

# The e2e-smoke stage runs after the build in the same job; every other stage is a job of its own name.
JOB_OF_STAGE = {"e2e-smoke": "build"}
CHANGES = "changes"
STAGE_JOBS = ["static", "unit", "build", "extras"]  # the default stage jobs, in the order the template lists them
RUNNER_CHECKS = ("docs-format", "docs-links")  # they run in `changes`, so a docs-only change needs no toolchain
RULES = ".github/ci-paths.json"
STEP_RUN = re.compile(r"bash scripts/ci-local --ci(?: --check [\w.-]+)+")
STEP_IF = "${{ !cancelled() }}"
JOB_IF = "github.event.pull_request.draft == false"
STAGE_IF = "contains(fromJSON(needs.changes.outputs.jobs || '[]'), '{job}')"
SELECT_ENV = {"BASE_REF": "${{ github.base_ref }}"}
SELECT_OUTPUTS = {"jobs": "${{ steps.select.outputs.jobs }}", "tier": "${{ steps.select.outputs.tier }}"}
# The one canonical text of the select step run; {all} is the compact JSON list of the stage jobs. A change to the workflow or the
# rules runs every stage of this workflow as ask, because the base rules do not know a changed stage list.
SELECT_RUN = (
    "set -euo pipefail",
    'base=$(git merge-base "origin/$BASE_REF" HEAD)',
    'if git cat-file -e "$base:scripts/ci-select" 2>/dev/null; then',
    'git show "$base:scripts/ci-select" > "$RUNNER_TEMP/ci-select"',
    'out=$(python3 -I "$RUNNER_TEMP/ci-select" --base "$base")',
    'if [ -n "$(git diff --name-only "$base" HEAD -- .github/workflows .github/ci-paths.json)" ]; then '
    "out=$(printf '%s\\n' 'jobs={all}' 'tier=ask'); fi",
    'printf \'%s\\n\' "$out" | tee -a "$GITHUB_OUTPUT"',
    "else",
    "printf '%s\\n' 'jobs={all}' 'tier=ask' | tee -a \"$GITHUB_OUTPUT\"",
    "fi",
)
OLD_WORKFLOW = (
    "ci.yml predates CI-44 (path rules): it has no `changes` job. Copy core/references/ci.yml, keep your SLOT lines, add "
    f"{RULES} (see the stack example) and scripts/ci-select from core/references/ci-select.py"
)
UNSAFE_ENV = {"PATH", "BASH_ENV", "ENV", "SHELLOPTS", "NODE_OPTIONS", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONHOME", "PERL5OPT",
              "RUBYOPT", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM"}
UNSAFE_ENV_PREFIXES = ("BASH_FUNC_", "LD_", "DYLD_")
GATE_ENV = {"NEEDS": "${{ toJSON(needs) }}", "DRAFT": "${{ github.event.pull_request.draft }}", "JOBS": "${{ needs.changes.outputs.jobs }}"}
# The one canonical text of the `ci` gate run; {want} is the sorted compact JSON list of the check jobs.
GATE_RUN = (
    'if [ "$DRAFT" = true ]; then echo "draft: CI runs once the PR is ready"; exit 1; fi',
    """echo "$NEEDS" | jq -r 'to_entries[] | "\\(.key): \\(.value.result)"'""",
    """echo "$NEEDS" | jq -e --argjson want '{want}' --argjson jobs "$JOBS" '([keys[]] | sort) == $want and .changes.result == "success" and ($jobs - ($want - ["changes"]) == []) and all(to_entries[] | select(.key != "changes"); .value.result == (if (.key | IN($jobs[])) then "success" else "skipped" end))' >/dev/null""",
)
DUMP = 'echo "${CHECK_NAMES[*]:-}"; echo "${CHECK_STAGES[*]:-}"; echo "${LOCAL_ONLY_CHECKS[*]:-}"'


def read_config(script):
    source = script.read_text()
    if "# END REPO CONFIG\n" not in source:
        raise ValueError("ci-local has no REPO CONFIG block")
    config = source.split("# END REPO CONFIG\n", 1)[0]
    result = subprocess.run(["bash", "-euo", "pipefail", "-c", config + DUMP], capture_output=True, text=True)
    if result.returncode:
        raise ValueError(f"cannot read the ci-local config: {result.stderr.strip()}")
    names, stages, local_only = (line.split() for line in result.stdout.splitlines())
    stages = stages or ["static"] * len(names)  # the runner's default: no CHECK_STAGES means all static
    if len(stages) != len(names):
        raise ValueError(f"CHECK_STAGES has {len(stages)} entries for {len(names)} checks")
    names += [n for n in RUNNER_CHECKS if n not in names]
    stages += [CHANGES] * (len(names) - len(stages))
    return dict(zip(names, stages)), set(local_only)


def stage_jobs(root):
    """The stage jobs named by the rules file (default static, unit, build, extras); ValueError when it is invalid.

    The selector (scripts/ci-select) validates the rules itself, so a rule it would reject cannot land."""
    if not (root / RULES).exists():
        raise ValueError(f"{RULES} is missing: CI-44 needs the path rules (see the stack example next to ci.yml)")
    selector = root / "scripts/ci-select"
    if not selector.exists():
        raise ValueError("scripts/ci-select is missing: copy it from core/references/ci-select.py")
    loader = importlib.machinery.SourceFileLoader("ci_select", str(selector))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    try:
        return module.load(None, str(root / RULES))[0]
    except module.Unreadable as error:
        raise ValueError(str(error))


def lenient(value):
    """True when a continue-on-error value is anything but a literal false (an expression cannot be proven false)."""
    return not (value is False or (isinstance(value, str) and value.strip().lower() == "false"))


def environment_problems(where, scope):
    """Findings for a step, job or workflow mapping that could change how a check step runs."""
    found = []
    shells = [scope.get("shell"), ((scope.get("defaults") or {}).get("run") or {}).get("shell")]
    if any(shell is not None and str(shell).strip() != "bash" for shell in shells):
        found.append(f"{where} sets a shell other than bash")
    directories = [scope.get("working-directory"), ((scope.get("defaults") or {}).get("run") or {}).get("working-directory")]
    if any(directory is not None for directory in directories):
        found.append(f"{where} sets a working-directory")
    env = scope.get("env")
    for name in sorted(k for k in (env if isinstance(env, dict) else {}) if str(k).upper() in UNSAFE_ENV or str(k).upper().startswith(UNSAFE_ENV_PREFIXES)):
        found.append(f"{where} sets env {name}")
    if env is not None and not isinstance(env, dict):
        found.append(f"{where} sets env as an expression")
    return found


def workflow_steps(jobs):
    """Yield (job, job body, step index, step, check ids in the step; None when it runs ci-local without --check)."""
    for job, body in jobs.items():
        for index, step in enumerate((body or {}).get("steps") or []):
            run = str(step.get("run") or "")
            if "ci-local" in run:
                yield job, body, index, step, re.findall(r"--check[ =]+(\S+)", run) or None


def gate_problems(ci, check_jobs, loaded):
    """Findings for the `ci` job: it must assert the literal, sorted set of check jobs, so a dropped job fails closed."""
    found, steps = [], ci.get("steps") or []
    if str(ci.get("if", "")).strip() != "always()":
        found.append("job ci must keep `if: always()`")
    if "continue-on-error" in ci and lenient(ci["continue-on-error"]):
        found.append("job ci sets continue-on-error")
    found += environment_problems("job ci", ci)
    if len(steps) != 1 or not isinstance(steps[0], dict):
        return found + ["job ci must have exactly one step, the gate"]
    step = steps[0]
    found += [f"the ci gate step sets {key}; only env and run are allowed" for key in sorted(set(step) - {"name", "env", "run"})]
    found += environment_problems("the ci gate step", step)
    if step.get("env") != GATE_ENV:
        found.append(f"the ci gate step env must be exactly {GATE_ENV}")
    want = json.dumps(check_jobs, separators=(",", ":"))
    expected = [line.replace("{want}", want) for line in GATE_RUN]
    actual = [" ".join(line.split()) for line in str(step.get("run") or "").strip().splitlines()]
    if actual != expected:
        found.append("the ci gate run must be exactly the canonical text, with want = " + want + ":\n" + "\n".join(expected))
    return found


def select_problems(job, jobs):
    """Findings for the `changes` job: it must run the canonical select step and expose its two outputs."""
    found = []
    if job.get("outputs") != SELECT_OUTPUTS:
        found.append(f"job changes must expose exactly the outputs {SELECT_OUTPUTS}")
    steps = [s for s in job.get("steps") or [] if isinstance(s, dict) and s.get("id") == "select"]
    if len(steps) != 1:
        return found + ["job changes must have exactly one step with id select"]
    step = steps[0]
    found += [f"the select step sets {key}; only id, name, env and run are allowed" for key in sorted(set(step) - {"id", "name", "env", "run"})]
    found += environment_problems("the select step", step)
    if step.get("env") != SELECT_ENV:
        found.append(f"the select step env must be exactly {SELECT_ENV}")
    expected = [line.replace("{all}", json.dumps(jobs, separators=(",", ":"))) for line in SELECT_RUN]
    if [" ".join(line.split()) for line in str(step.get("run") or "").strip().splitlines()] != expected:
        found.append("the select step run must be exactly the canonical text, with the stage jobs " + json.dumps(jobs, separators=(",", ":")) + ":\n" + "\n".join(expected))
    return found


def problems(root, workflow):
    stages, local_only = read_config(root / "scripts/ci-local")
    expected = {n: JOB_OF_STAGE.get(s, s) for n, s in stages.items() if n not in local_only}
    found, errors, jobs, holding, loaded = {}, [], set(), set(), yaml.safe_load(workflow.read_text())
    if CHANGES not in (loaded.get("jobs") or {}):
        return [OLD_WORKFLOW]
    rule_jobs = stage_jobs(root)
    for job, body, index, step, ids in workflow_steps(loaded.get("jobs") or {}):
        where = f"{job} step {index + 1}"
        holding.add(job)
        if ids is None:
            errors.append(f"{where} runs ci-local without --check")
        if not STEP_RUN.fullmatch(str(step["run"]).strip()):
            errors.append(f"{where} must run exactly `bash scripts/ci-local --ci --check <id>` and nothing else (no ||, ;, &, set +e)")
        for scope, label in ((step, where), (body, f"job {job}"), (loaded, "the workflow")):
            errors += environment_problems(f"{label} (check steps)" if scope is not step else label, scope)
        if "if" in step and (not isinstance(step["if"], str) or step["if"].strip() != STEP_IF):
            errors.append(f"{where} has an if other than `{STEP_IF}`")
        if "continue-on-error" in step and lenient(step["continue-on-error"]):
            errors.append(f"{where} sets continue-on-error")
        if "continue-on-error" in body and lenient(body["continue-on-error"]):
            errors.append(f"job {job} holds check steps and sets continue-on-error")
        needs = body.get("needs") or []
        needs = [needs] if isinstance(needs, str) else needs
        want_if = JOB_IF if job == CHANGES else STAGE_IF.format(job=job)
        if not isinstance(body.get("if"), str) or body["if"].strip() != want_if:
            errors.append(f"job {job} holds check steps and needs `if: {want_if}`")
        if job != CHANGES and CHANGES not in needs:
            errors.append(f"job {job} holds check steps and must need {CHANGES}")
        for check in ids or []:
            jobs.add(job)
            if check in found:
                errors.append(f"check {check} has more than one step ({found[check]} and {job})")
            found.setdefault(check, job)
    for check, job in expected.items():
        if check not in found:
            errors.append(f"check {check} has no step; add one to job {job}")
        elif found[check] != job:
            errors.append(f"check {check} runs in job {found[check]}, but its stage puts it in {job}")
    for check in sorted(set(found) - set(expected)):
        errors.append(f"step for {check} matches no CI check (unknown name or LOCAL_ONLY_CHECKS)")
    ci = loaded["jobs"].get("ci") or {}
    gate = ci.get("needs") or []
    gate = {gate} if isinstance(gate, str) else set(gate)
    errors += [f"job ci does not need {job}" for job in sorted(holding - gate)]
    errors += [f"job ci needs {job}, which holds no check steps" for job in sorted(gate - holding)]
    errors += select_problems(loaded["jobs"][CHANGES], rule_jobs)
    if sorted(holding - {CHANGES}) != sorted(rule_jobs):
        errors.append(f"the stage jobs holding check steps are {sorted(holding - {CHANGES})}, but {RULES} lists {sorted(rule_jobs)} (`jobs`, default {STAGE_JOBS})")
    errors += gate_problems(ci, sorted(holding), loaded)
    return list(dict.fromkeys(errors))  # a job-level finding repeats per step


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--workflow", type=Path)
    args = parser.parse_args()
    workflow = args.workflow or args.root / ".github/workflows/ci.yml"
    try:
        errors = problems(args.root, workflow)
    except (OSError, ValueError, yaml.YAMLError) as error:
        errors = [str(error)]
    for error in errors:
        print(f"FAIL ci-workflow-drift: {error}", file=sys.stderr)
    if not errors:
        print("PASS ci-workflow-drift")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
