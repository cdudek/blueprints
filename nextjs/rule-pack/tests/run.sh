#!/usr/bin/env bash
# Usage: tests/run.sh
# Proves the pack: the unit tests of the libraries, the ast-grep fixtures, and an install into a
# sample Next.js app that uses features/ and a root app/ (no src/, no modules/): the sample must
# pass with no finding, and a second copy with seeded violations must fail on exactly the rules
# seeded. PACK_NODE_MODULES=<dir> reuses an install of @ast-grep/cli, archunit, yaml and typescript.
set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

nm=${PACK_NODE_MODULES:-}
if [[ -z $nm ]]; then
  echo "installing test dependencies into $work/deps"
  (cd "$work" && mkdir deps && cd deps && npm init -y >/dev/null && npm install --silent @ast-grep/cli archunit yaml typescript)
  nm=$work/deps/node_modules
fi

echo "== unit tests"
node --test "$here"/tests/*.test.mjs

new_repo() {
  local dir=$1; shift
  cp -R "$here/tests/fixtures/$1" "$dir"
  ln -s "$nm" "$dir/node_modules"
  (cd "$dir" && git init -q && git add -A && git -c user.email=t@t -c user.name=t commit -qm fixture)
}

echo "== install into the features/ + app/ sample"
good=$work/good
new_repo "$good" features-layout
bash "$here/install.sh" "$good" --skip-deps
grep -q "CHECK_NAMES=(format lint typecheck test build arch slop repo)" "$good/scripts/ci-local" || { echo "FAIL ci-local not wired"; exit 1; }
for c in arch slop repo; do
  (cd "$good" && node "scripts/checks/$c-check.mjs") || { echo "FAIL $c reported a finding on the clean sample"; exit 1; }
done
echo "baseline: $(tr -d ' \n' < "$good/.fitness/baseline.json")"
grep -q '"arch_score":100' <(tr -d ' \n' < "$good/.fitness/baseline.json") || { echo "FAIL baseline has no arch_score 100"; exit 1; }

awk '/^  static:/{s=1} /^  unit:/{s=0} s&&/--check (arch|slop|repo)/{n++} END{exit n==3?0:1}' "$good/.github/workflows/ci.yml" || { echo "FAIL ci.yml static job lacks the three steps"; exit 1; }
bash "$here/install.sh" "$good" --skip-deps >/dev/null || { echo "FAIL a second install must be a no-op"; exit 1; }
[[ $(grep -c -e "--check arch" "$good/.github/workflows/ci.yml") == 1 ]] || { echo "FAIL the second install duplicated the step"; exit 1; }
echo "== the baseline counts occurrences and only shrinks"
cast=$good/features/orders/cast.ts
printf 'import type { Order } from "./orders.rules";\nexport const a = JSON.parse("{}") as Order;\n' > "$cast"
key='CQ-5|features/orders/cast.ts|JSON.parse("{}") as Order'
node -e 'const f=process.argv[1];const b=JSON.parse(require("fs").readFileSync(f));b.slop={[process.argv[2]]:1};require("fs").writeFileSync(f,JSON.stringify(b))' "$good/.fitness/baseline.json" "$key"
(cd "$good" && node scripts/checks/slop-check.mjs >/dev/null) || { echo "FAIL a baselined cast should pass"; exit 1; }
printf 'export const b = JSON.parse("{}") as Order;\n' >> "$cast"
out=$(cd "$good" && node scripts/checks/slop-check.mjs 2>&1 || true)
grep -q "the baseline allows 1 of this line, the code has 2" <<<"$out" || { echo "FAIL a second identical cast must be new debt"; echo "$out"; exit 1; }
rm "$cast"
out=$(cd "$good" && node scripts/checks/slop-check.mjs 2>&1 || true)
grep -q "baseline is looser than the code" <<<"$out" || { echo "FAIL a paid-off line must leave the baseline"; echo "$out"; exit 1; }
(cd "$good" && node scripts/checks/slop-check.mjs --shrink >/dev/null && node scripts/checks/slop-check.mjs >/dev/null) || { echo "FAIL --shrink did not settle the baseline"; exit 1; }
echo "ok count, slack and --shrink"

echo "== an install on a repo with a never-baselined finding exits non-zero"
ghost=$work/ghost
new_repo "$ghost" features-layout
printf '  - name: ghost\n    path: ghost\n    may_depend_on: []\n' >> "$ghost/architecture.yaml"
if bash "$here/install.sh" "$ghost" --skip-deps >/dev/null 2>&1; then echo "FAIL install exited 0 on a repo whose arch check is red"; exit 1; fi
echo "ok install reports a red check"

echo "== the same sample with seeded violations"
bad=$work/bad
new_repo "$bad" features-layout
cp -R "$here/tests/fixtures/features-layout-violations/." "$bad/"
(cd "$bad" && git add -A && git -c user.email=t@t -c user.name=t commit -qm seeded)
bash "$here/install.sh" "$bad" --skip-deps --no-baseline
(cd "$bad" && git add -A && git -c user.email=t@t -c user.name=t commit -qm pack)
expect() { # <check> <rule>...
  local check=$1; shift
  local out
  out=$(cd "$bad" && node "scripts/checks/$check-check.mjs" 2>&1 || true)
  for rule in "$@"; do
    grep -q "FAIL $rule " <<<"$out" || { echo "FAIL $check did not report $rule"; echo "$out"; exit 1; }
  done
  echo "ok $check reports: $*"
}
expect arch NEXT-STR-3 NEXT-UI-2
expect slop CQ-5 DSG-7-arbitrary DSG-7-controls NEXT-UI-2 TEST-6
echo "PASS rule pack"
