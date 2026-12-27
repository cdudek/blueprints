#!/usr/bin/env python3
"""CI-44 selector: which CI jobs run and which tier (ship, show, ask) a change takes.

Usage: python3 -I scripts/ci-select --base <commit> [--rules PATH]
Prints `jobs=<compact JSON list>` and `tier=<ship|show|ask>` for $GITHUB_OUTPUT; the reasons go to stderr.
Reads the rules (default .github/ci-paths.json) from the BASE commit, so a change cannot relabel its own paths.
  - For each path in `git diff --name-only --no-renames --ignore-submodules=none <base> HEAD` the first matching rule wins; `*` crosses `/`.
  - The jobs are the union over the paths and the tier is the strictest (ask > show > ship).
  - A path no rule matches runs every job and is ask; so does an empty diff, an unknown base or unreadable rules.
  - Workflows, the rules file, scripts/ci-*, scripts/ci/** and terraform/* always run every job and are ask, whatever the rules say.
Rules file: {"jobs": [optional list of the repo's stage jobs], "rules": [{"paths": [glob], "tier": "ship", "run": "all" | [job] | []}]}
"""
import argparse
import fnmatch
import json
import subprocess
import sys

STAGES = ["static", "unit", "build", "extras"]
TIERS = {"ship": 0, "show": 1, "ask": 2}
RULES = ".github/ci-paths.json"
# Checked before the rules: the files that decide what runs can never relax themselves.
# Terraform is never ship or show, even where a broader rule (such as `*.md`) would match first.
PROTECTED = (".github/workflows/*", RULES, "scripts/ci-*", "scripts/ci/*", "terraform/*")


class Unreadable(Exception):
    pass


def git(*args):
    result = subprocess.run(["git", *args], capture_output=True)
    if result.returncode:
        raise Unreadable(f"git {' '.join(args)} failed: {result.stderr.decode().strip()}")
    return result.stdout.decode()


def load(base, rules_path):
    """Return (jobs, rules) from the base commit (the working tree when base is None, for the drift guard), or raise Unreadable."""
    try:
        data = json.loads(git("show", f"{base}:{rules_path}") if base else open(rules_path).read())
    except OSError as error:
        raise Unreadable(f"{rules_path} is unreadable: {error}")
    except json.JSONDecodeError as error:
        raise Unreadable(f"{rules_path} is not JSON: {error}")
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
        raise Unreadable(f"{rules_path} must be an object with a `rules` list")
    jobs = data.get("jobs", STAGES)
    if not (isinstance(jobs, list) and jobs and all(isinstance(j, str) for j in jobs)):
        raise Unreadable("`jobs` must be a nonempty list of job names")
    for number, rule in enumerate(data["rules"], 1):
        ok = isinstance(rule, dict) and isinstance(rule.get("tier"), str) and rule["tier"] in TIERS
        ok = ok and isinstance(rule.get("paths"), list) and rule["paths"] and all(isinstance(p, str) for p in rule["paths"])
        run = rule.get("run") if ok else None
        ok = ok and (run == "all" or (isinstance(run, list) and all(j in jobs for j in run)))
        if not ok:
            raise Unreadable(f"rule {number} needs `paths` (globs), `tier` (ship, show, ask) and `run` (\"all\" or a list of {jobs})")
    return jobs, data["rules"]


def matches(path, patterns):
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in patterns)


def select(paths, jobs, rules):
    """Return (jobs, tier, reasons) for the changed paths."""
    if not paths:
        return jobs, "ask", ["empty diff: every job, ask"]
    chosen, tier, reasons = set(), "ship", []
    for path in paths:
        if matches(path, PROTECTED):
            run, level, why = jobs, "ask", "gate file"
        else:
            hit = next((r for r in rules if matches(path, r["paths"])), None)
            if hit is None:
                run, level, why = jobs, "ask", "no rule"
            else:
                run, level, why = (jobs if hit["run"] == "all" else hit["run"]), hit["tier"], f"rule {rules.index(hit) + 1}"
        chosen.update(run)
        if TIERS[level] > TIERS[tier]:
            tier = level
        reasons.append(f"{path}: {why} -> {level}, {list(run)}")
    return [job for job in jobs if job in chosen], tier, reasons


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", required=True)
    parser.add_argument("--rules", default=RULES)
    args = parser.parse_args()
    jobs = STAGES
    try:
        jobs, rules = load(args.base, args.rules)
        # A submodule configured `ignore=all` must still show its pointer change.
        paths = git("diff", "--name-only", "--no-renames", "--ignore-submodules=none", "-z", args.base, "HEAD").split("\0")
        paths = [p for p in paths if p]
        chosen, tier, reasons = select(paths, jobs, rules)
    except Unreadable as error:
        chosen, tier, reasons = jobs, "ask", [f"{error}: every job, ask"]
    print("\n".join(reasons), file=sys.stderr)
    print(f"jobs={json.dumps(chosen, separators=(',', ':'))}")
    print(f"tier={tier}")


if __name__ == "__main__":
    main()
