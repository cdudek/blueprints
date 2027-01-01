#!/usr/bin/env bash
set -euo pipefail

# BEGIN REPO CONFIG — copy this file; adapt only this block to the repo's former PR CI.
CHECK_NAMES=(format lint typecheck test)
CHECK_COMMANDS=('make format-check' 'make lint' 'make typecheck' 'make test')
CHECK_TOOLS=('' '' '' '')
# Names from CHECK_NAMES that run on your machine but not in GitHub Actions (e2e, docker, macOS builds).
LOCAL_ONLY_CHECKS=()
# Optional. Checks that run one at a time per machine (e2e, docker, anything memory-hungry): no lock in Actions, skipped by --cheap.
# In the line of `factory heavy` a check is stopped after 30 minutes: split a longer one.
# A check that needs the output of a heavy check (it runs against its build, reads its report) belongs in HEAVY_CHECKS too:
# --cheap cannot tell the dependency, so an unlisted dependent fails there.
HEAVY_CHECKS=()
# Optional. Checks that must keep their config position because they depend on an earlier check.
CHECK_SERIAL=()
# Optional. One stage per check, parallel to CHECK_NAMES: static | unit | build | extras | e2e-smoke.
# Without it every check is in `static`, so a repo can adopt stages whenever it likes.
CHECK_STAGES=()
# Optional. Repo-relative test output dirs deleted before every run (test-results, coverage).
CI_LOCAL_CLEAN_PATHS=()
# END REPO CONFIG

usage() { echo 'Usage: scripts/ci-local [--ci | --cheap] [--keep-going] [--stage <name> | --check <name>...] | --help  (no flag: every check, locally, stopping at the first failure; --ci: all but LOCAL_ONLY_CHECKS, for Actions; --cheap: all but HEAVY_CHECKS, no lock, no receipt, ends with CHEAP PASS <sha> or CHEAP FAIL check=<name>; --keep-going: run every check after a failure; --stage: only that stage (static, unit, build, extras, e2e-smoke), logs apart from the receipt folder; --check: only that check (repeatable; an unknown name or, with --ci, a LOCAL_ONLY_CHECKS name fails), same setup as --stage, no receipt)'; }
ci=false
cheap=false
keep_going=false
stage=
only=()
while (( $# > 0 )); do
  case $1 in
    --ci) ci=true ;;
    --cheap) cheap=true ;;
    --keep-going) keep_going=true ;;
    --stage)
      if (( $# < 2 )); then usage >&2; exit 2; fi
      stage=$2
      shift
      ;;
    --check)
      if (( $# < 2 )); then usage >&2; exit 2; fi
      only+=("$2")
      shift
      ;;
    --help|-h) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
  esac
  shift
done
STAGES=(static unit build extras e2e-smoke)
# Exact membership: a glob character or a space in a user-supplied name must never match by substring.
has() { local needle=$1 item; shift; for item in "$@"; do if [[ $item == "$needle" ]]; then return 0; fi; done; return 1; }
if [[ -n $stage ]] && ! has "$stage" "${STAGES[@]}"; then echo "Unknown stage '$stage'; use one of: ${STAGES[*]}." >&2; exit 2; fi
if (( ${#only[@]} > 0 )); then
  if [[ -n $stage ]]; then echo '--check and --stage cannot be combined.' >&2; exit 2; fi
  for check in "${only[@]}"; do
    # A typo must fail: an empty selection would otherwise pass.
    if ! has "$check" "${CHECK_NAMES[@]}" docs-format docs-links; then echo "Unknown check '$check'; use one of: ${CHECK_NAMES[*]} docs-format docs-links." >&2; exit 2; fi
    if [[ $ci == true ]] && has "$check" "${LOCAL_ONLY_CHECKS[@]+"${LOCAL_ONLY_CHECKS[@]}"}"; then echo "Check '$check' is local only (LOCAL_ONLY_CHECKS); --ci refuses it." >&2; exit 2; fi
  done
fi
if [[ $ci == true && $cheap == true ]]; then echo '--cheap and --ci cannot be combined.' >&2; usage >&2; exit 2; fi

cd "$(git rev-parse --show-toplevel)"
# Clean start: a relative path inherited from the caller breaks once checks run elsewhere.
unset PYTHONPATH PYTHONSTARTUP PYTHONPYCACHEPREFIX NODE_PATH COVERAGE_FILE COVERAGE_RCFILE PYTEST_ADDOPTS
# Leftovers of an earlier run: its container temp files and the repo's declared test output.
rm -rf "$(git rev-parse --absolute-git-dir)/ci-local/containers"
for clean_path in "${CI_LOCAL_CLEAN_PATHS[@]+"${CI_LOCAL_CLEAN_PATHS[@]}"}"; do
  case $clean_path in
    ''|/*|..|../*|*/..|*/../*) echo "CI_LOCAL_CLEAN_PATHS needs repo-relative paths; got '$clean_path'." >&2; exit 2 ;;
  esac
  rm -rf -- "$clean_path"
done
# Shared runner: validate the runtime before dependencies, checks or GitHub calls. The Python-only docs checks need no Node, so
# the `changes` job (no toolchain yet) can run them on a repo pinned to another major.
node_needed=true
if (( ${#only[@]} > 0 )); then
  node_needed=false
  for check in "${only[@]}"; do if ! has "$check" docs-format docs-links; then node_needed=true; fi; done
fi
if [[ $node_needed == true && ( -f .nvmrc || -f package.json ) ]]; then
  if ! command -v node >/dev/null 2>&1; then
    echo 'ci-local needs Node from .nvmrc/engines; Node is missing. Run `nvm use`.' >&2
    exit 1
  fi
  node <<'NODE'
const fs = require('node:fs');
const fail = (message) => { console.error(message); process.exit(1); };
const engines = fs.existsSync('package.json') ? JSON.parse(fs.readFileSync('package.json', 'utf8')).engines?.node : undefined;
const hasNvmrc = fs.existsSync('.nvmrc');
if (!hasNvmrc && !engines) process.exit(0);
const source = hasNvmrc ? '.nvmrc' : 'engines.node';
const version = hasNvmrc ? fs.readFileSync('.nvmrc', 'utf8').trim() : engines;
const majorOf = (value) => /^(?:v|\^|~)?(\d+)(?:\.(?:\d+|x|\*)){0,2}$/.exec(value)?.[1];
const expected = majorOf(version);
if (!['24', '26'].includes(expected)) fail(`ci-local needs a supported Node LTS pin (24 or 26) in ${source}; found ${version}`);
if (engines && majorOf(engines) !== expected) fail(`ci-local needs engines.node to match Node ${expected} (from ${source}); found ${engines}`);
if (process.versions.node.split('.')[0] !== expected) fail(`ci-local needs Node ${expected} (from ${source}); you have ${process.version}; run \`nvm use\``);
console.log(`PASS node ${process.version} (from ${source})`);
NODE
fi
# Actions starts from a clean checkout and its own setup steps; only a local run needs the refusal.
if [[ $ci == false && -n "$(git status --porcelain --untracked-files=normal)" ]]; then
  echo 'Refusing a dirty worktree; commit or remove changes first.' >&2
  exit 1
fi
sha=$(git rev-parse HEAD)
git_dir=$(git rev-parse --absolute-git-dir)
log_dir="$git_dir/ci-local/$sha"
# A cheap pass is not evidence for the head: its logs stay apart from the receipt folder.
if [[ $cheap == true ]]; then log_dir="$git_dir/ci-local/cheap/$sha"; fi
# Likewise a single stage or check: it must not overwrite the receipt of a full run.
if [[ -n $stage ]]; then log_dir="$git_dir/ci-local/stage-$stage/$sha"; fi
if (( ${#only[@]} > 0 )); then log_dir="$git_dir/ci-local/check/$sha"; fi
mkdir -p "$log_dir"
export CI_LOCAL_EVIDENCE="$log_dir"

# A fresh base snapshot makes ratchets independent of changes in another checkout.
base_ref=${CI_LOCAL_BASE_REF:-$(git symbolic-ref --quiet refs/remotes/origin/HEAD)} || {
  echo 'Set the default branch with git remote set-head origin --auto, or set CI_LOCAL_BASE_REF.' >&2
  exit 1
}
base_sha=$(git merge-base HEAD "$base_ref")
started=$SECONDS
passed=0
failed=0
export CI_LOCAL_BASE_TREE="$log_dir/base"
rm -rf "$CI_LOCAL_BASE_TREE"
mkdir -p "$CI_LOCAL_BASE_TREE"
git archive "$base_sha" | tar -x -C "$CI_LOCAL_BASE_TREE"
if [[ -d node_modules ]]; then ln -s "$PWD/node_modules" "$CI_LOCAL_BASE_TREE/node_modules"; fi
# CI-44: docs-only means the base commit's scripts/ci-select picked no job, the same answer the `changes` job gives, so a job
# CI selected never skips itself here. No selector or rules on the base (the adoption PR), or any error: the full gate.
docs_only=false
if [[ -f $CI_LOCAL_BASE_TREE/scripts/ci-select ]] && selection=$(python3 -I "$CI_LOCAL_BASE_TREE/scripts/ci-select" --base "$base_sha" 2>/dev/null) && grep -qx 'jobs=\[\]' <<<"$selection"; then docs_only=true; fi
# `changes` already picked the jobs, so an explicit --ci --check runs the named check or fails, never SKIP-and-pass.
if [[ $ci == true ]] && (( ${#only[@]} > 0 )); then docs_only=false; fi
# Whole-harness audits need every checker even for a documentation-only comparison.
case ${CI_LOCAL_FULL_SUITE:-0} in
  0) ;;
  1) docs_only=false ;;
  *) echo 'CI_LOCAL_FULL_SUITE must be 0 or 1.' >&2; exit 2 ;;
esac
# The override belongs to this invocation, never nested runner/test fixtures.
unset CI_LOCAL_FULL_SUITE

# Baseline-aware Markdown checks avoid turning old unrelated debt into a blocker.
# Check only documents in the diff; never open environment or credential files.
ci_docs() {
  python3 - "$base_sha" "$1" <<'DOCS'
import pathlib, re, subprocess, sys, urllib.parse
base, mode = sys.argv[1:]
root = pathlib.Path.cwd()
paths = subprocess.check_output(['git', 'diff', '--name-only', '--no-renames', '-z', base, 'HEAD']).decode().split('\0')
errors = []
def issues(text, path, old=False):
    if mode == 'format':
        return set(['missing final newline'] if text and not text.endswith('\n') else []) | {
            'trailing whitespace: ' + line.rstrip() for line in text.splitlines()
            if line.rstrip(' \t') != line and not line.endswith('  ')}
    text = re.sub(r'(?ms)^```.*?^```[^\n]*|^~~~.*?^~~~[^\n]*', '', text)
    text = re.sub(r'`[^`\n]*`', '', text)
    links = re.findall(r'!?\[[^\]\n]*\]\(([^)\s]+)(?:\s+"[^"]*")?\)', text)
    links += re.findall(r'(?m)^\s*\[[^\]]+\]:\s*(\S+)', text)
    broken = set()
    for link in links:
        link = link.strip('<>')
        url = urllib.parse.urlsplit(link)
        if url.scheme or url.netloc or not url.path: continue
        target = urllib.parse.unquote(url.path)
        candidate = (root / target.lstrip('/') if target.startswith('/') else root / path.parent / target).resolve()
        # Local links are verified without making network requests or reading targets.
        exists = candidate.exists()
        if old:
            try: relative = candidate.relative_to(root).as_posix()
            except ValueError: relative = ''
            exists = bool(relative) and subprocess.run(['git', 'cat-file', '-e', f'{base}:{relative}'], capture_output=True).returncode == 0
        if not exists: broken.add('broken local link: ' + link)
    return broken
for value in paths:
    if not value.endswith(('.md', '.mdx', '.txt')): continue
    path = pathlib.Path(value)
    if not path.is_file(): continue
    text = path.read_text()
    previous = subprocess.run(['git', 'show', f'{base}:{value}'], capture_output=True, text=True)
    old = issues(previous.stdout, path, True) if previous.returncode == 0 else set()
    errors.extend(f'{value}: {error}' for error in sorted(issues(text, path) - old))
if errors:
    print('\n'.join(errors), file=sys.stderr)
    sys.exit(1)
print(f'PASS docs {mode}')
DOCS
}
# Stages: a config without CHECK_STAGES is all static, so the stage workflow still covers it.
CHECK_STAGES=("${CHECK_STAGES[@]+"${CHECK_STAGES[@]}"}")
if (( ${#CHECK_STAGES[@]} == 0 )); then
  for _ in "${CHECK_NAMES[@]}"; do CHECK_STAGES+=(static); done
elif (( ${#CHECK_STAGES[@]} != ${#CHECK_NAMES[@]} )); then
  echo "CHECK_STAGES needs one stage per check: ${#CHECK_STAGES[@]} stages, ${#CHECK_NAMES[@]} checks." >&2
  exit 2
fi
for check_stage in "${CHECK_STAGES[@]}"; do
  if [[ " ${STAGES[*]} " != *" $check_stage "* ]]; then echo "Unknown stage '$check_stage' in CHECK_STAGES; use one of: ${STAGES[*]}." >&2; exit 2; fi
done
if [[ $docs_only == true ]]; then
  CHECK_NAMES=(docs-format docs-links)
  CHECK_STAGES=(static static)
  CHECK_COMMANDS=('ci_docs format' 'ci_docs links')
  CHECK_TOOLS=('' '')
else
  CHECK_NAMES+=(docs-format docs-links)
  CHECK_STAGES+=(static static)
  CHECK_COMMANDS+=('ci_docs format' 'ci_docs links')
  CHECK_TOOLS+=('' '')
fi
export -f ci_docs
export base_sha
# A docs-only diff drops the repo's own checks; a named check that is gone is not a typo.
docs_skipped=0
for check in "${only[@]+"${only[@]}"}"; do
  if ! has "$check" "${CHECK_NAMES[@]}"; then echo "SKIP $check (not selected for a docs-only change)"; docs_skipped=$((docs_skipped + 1)); fi
done
if [[ -n $stage ]] && ! has "$stage" "${CHECK_STAGES[@]}"; then echo "no checks in stage $stage"; exit 0; fi


# Container checks share the selected engine with build, scanner and smoke subprocesses.
ci_container_setup() {
  if [[ -z ${DOCKER:-} ]]; then
    if command -v docker >/dev/null 2>&1; then DOCKER=docker
    elif command -v podman >/dev/null 2>&1; then DOCKER=podman
    else echo 'WARNING: container build, scan and smoke checks SKIPPED: install Docker or Podman, or set DOCKER.' >&2; return 2
    fi
  fi
  command -v "$DOCKER" >/dev/null 2>&1 || { echo "Container engine DOCKER=$DOCKER is not installed" >&2; return 1; }
  export DOCKER
  export CI_LOCAL_CONTAINER_DIR="${CI_LOCAL_CONTAINER_DIR:-$(git rev-parse --absolute-git-dir)/ci-local/containers}"
  mkdir -p "$CI_LOCAL_CONTAINER_DIR"
  if [[ ${DOCKER##*/} == podman ]]; then
    if [[ $(uname -s) == Darwin ]] && ! "$DOCKER" info >/dev/null 2>&1; then
      "$DOCKER" machine start || return 1
    fi
    # Public base/scanner images must not invoke a contributor's registry credential helpers.
    export REGISTRY_AUTH_FILE="$CI_LOCAL_CONTAINER_DIR/auth.json"
    printf '{"auths":{}}\n' > "$REGISTRY_AUTH_FILE"
  fi
  "$DOCKER" info >/dev/null || return 1
  echo "Container engine: $DOCKER"
}

# Prefer the local scanner; its container fallback sees the same paths as the host.
trivy() {
  if type -P trivy >/dev/null 2>&1; then command trivy "$@"; return; fi
  ci_container_setup || return 1
  "$DOCKER" run --rm -v "$PWD:$PWD:ro" -w "$PWD" \
    -v "$CI_LOCAL_CONTAINER_DIR:$CI_LOCAL_CONTAINER_DIR" \
    ghcr.io/aquasecurity/trivy:0.72.0 "$@"
}

# A saved archive works with Podman's VM and does not require a Docker socket.
ci_trivy_image() (
  set -euo pipefail
  image=$1
  shift
  archive=$(mktemp "$CI_LOCAL_CONTAINER_DIR/image-XXXXXX")
  trap 'rm -f "$archive"' EXIT
  if [[ ${DOCKER##*/} == podman ]]; then
    "$DOCKER" save --format docker-archive -o "$archive" "$image"
  else
    "$DOCKER" save -o "$archive" "$image"
  fi
  trivy image --input "$archive" "$@"
  echo "PASS image scan $image"
)
export -f ci_container_setup trivy ci_trivy_image

if [[ $cheap == false ]]; then python3 - "$log_dir/checks.json" "$sha" "$base_sha" "$docs_only" <<'PY'
import json, pathlib, subprocess, sys
paths = subprocess.check_output(["git", "diff", "--name-only", "--no-renames", "-z", sys.argv[3], "HEAD"]).decode().split("\0")
pathlib.Path(sys.argv[1]).write_text(json.dumps({"head": sys.argv[2], "base": sys.argv[3], "checks": {},
    "selection": "docs-only" if sys.argv[4] == "true" else "full", "changed_paths": [p for p in paths if p]}))
PY
fi
record_check() {
  [[ $cheap == false ]] || return 0
  python3 - "$log_dir" "$1" "$2" <<'PY'
import hashlib, json, pathlib, sys
folder, name, status = sys.argv[1:]
folder = pathlib.Path(folder)
path = folder / 'checks.json'
data = json.loads(path.read_text())
log = folder / (name + '.log')
data['checks'][name] = {'exit_code': int(status), 'kind': 'actual-check', 'log': log.name,
                        'sha256': hashlib.sha256(log.read_bytes()).hexdigest()}
path.write_text(json.dumps(data, indent=2) + '\n')
PY
}
# Cheapest first, from the last run's seconds (none in Actions: config order); CHECK_SERIAL names keep their slot.
durations="$(git rev-parse --path-format=absolute --git-common-dir)/ci-local/durations.json"
read -r -a order <<< "$(python3 - "$durations" "${CHECK_SERIAL[*]:-}" "${CHECK_NAMES[@]}" <<'PY'
import json, pathlib, sys
path, serial, *names = sys.argv[1:]
try: seen = json.loads(pathlib.Path(path).read_text())
except (OSError, ValueError): seen = {}
serial = serial.split()
movable = iter(sorted((i for i, n in enumerate(names) if n not in serial), key=lambda i: (names[i] not in seen, seen.get(names[i], 0))))
print(*(i if names[i] in serial else next(movable) for i in range(len(names))))
PY
)"
# Heavy checks wait in the machine's one line when `factory heavy` is installed and gives turns (--turn).
in_line=false
if [[ ${GITHUB_ACTIONS:-} != true && $cheap == false && -n ${HEAVY_CHECKS[*]:-} ]] && factory heavy --help 2>/dev/null | grep -- --turn >/dev/null; then in_line=true; fi
# Else they share one lock per machine; a dead holder's lock is taken over (shortcut: pid reuse is not detected).
lock=${CI_LOCAL_LOCK:-${TMPDIR:-/tmp}/ci-local-heavy.lock}
holding=false
heavy_unlock() { if [[ $holding == true ]]; then rm -rf "$lock"; holding=false; fi; }
heavy_lock() {
  local pid waited=false
  until mkdir "$lock" 2>/dev/null; do
    pid=$(cat "$lock/pid" 2>/dev/null || true)
    if [[ -n $pid ]] && ! ps -p "$pid" >/dev/null 2>&1; then
      if mv "$lock" "$lock.stale.$$" 2>/dev/null; then rm -rf "$lock.stale.$$"; fi
      continue
    fi
    if [[ $waited == false ]]; then echo "waiting for heavy lock held by pid ${pid:-unknown}"; fi
    waited=true
    sleep "${CI_LOCAL_LOCK_POLL:-2}"
  done
  echo $$ > "$lock/pid"
  holding=true
}
trap heavy_unlock EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
# The log stays on the runner, so a failing job prints what it needs to show the error.
log_tail() {
  if [[ ${GITHUB_ACTIONS:-} == true ]]; then echo "::group::$1 log (last 80 lines)"; else echo "--- $1 log (last 80 lines) ---"; fi
  tail -n 80 "$log_dir/$1.log"
  if [[ ${GITHUB_ACTIONS:-} == true ]]; then echo '::endgroup::'; fi
}
timings=()
first_failed=
for i in "${order[@]}"; do
  if [[ -n $stage && ${CHECK_STAGES[$i]} != "$stage" ]]; then continue; fi
  if (( ${#only[@]} > 0 )) && ! has "${CHECK_NAMES[$i]}" "${only[@]}"; then continue; fi
  if (( failed > 0 )) && [[ $keep_going == false ]]; then
    echo 'STOP at the first failure; later checks did not run (--keep-going runs them all).' >&2
    break
  fi
  name=${CHECK_NAMES[$i]}
  tool=${CHECK_TOOLS[$i]:-}
  if [[ $cheap == true && " ${HEAVY_CHECKS[*]:-} " == *" $name "* ]]; then
    echo "SKIP $name (heavy)" | tee "$log_dir/$name.log"
    continue
  fi
  if [[ $ci == true && " ${LOCAL_ONLY_CHECKS[*]:-} " == *" $name "* ]]; then
    echo "SKIP $name (local only)" | tee "$log_dir/$name.log"
    continue
  fi
  if [[ -n $tool && $tool != docker ]] && ! command -v "$tool" >/dev/null 2>&1; then
    # A required check must not go green because Actions lacks its tool.
    if [[ $ci == true ]]; then failed=$((failed + 1)); echo "FAIL $name: $tool is not installed" >&2; continue; fi
    echo "WARN $name skipped: $tool is not installed" | tee "$log_dir/$name.log"
    continue
  fi
  if [[ $tool == docker ]]; then
    engine_result=0
    ci_container_setup > "$log_dir/$name.log" 2>&1 || engine_result=$?
    if (( engine_result == 2 )); then cat "$log_dir/$name.log"; continue; fi
    if (( engine_result != 0 )); then
      failed=$((failed + 1))
      first_failed=${first_failed:-$name}
      echo "FAIL $name engine setup (see $log_dir/$name.log)" >&2
      log_tail "$name"
      continue
    fi
  fi
  run=(bash -euo pipefail -c "${CHECK_COMMANDS[$i]}")
  turn=
  if [[ ${GITHUB_ACTIONS:-} != true && " ${HEAVY_CHECKS[*]:-} " == *" $name "* ]]; then
    if [[ $in_line == true ]]; then
      turn="$log_dir/$name.started"
      rm -f "$turn"
      echo "$name takes its turn in the machine's line (factory heavy --list shows it)"
      run=(factory heavy --wait 86400 -- bash -c 'date +%s > "$0"; exec "$@"' "$turn" "${run[@]}")
    else
      heavy_lock
    fi
  fi
  check_started=$SECONDS
  check_result=0
  "${run[@]}" > "$log_dir/$name.log" 2>&1 || check_result=$?
  # The seconds count from the turn, not from the wait for it.
  if [[ -n $turn ]]; then now=$(date +%s); check_started=$((SECONDS - now + $(cat "$turn" 2>/dev/null || echo "$now"))); fi
  if (( check_result == 0 )); then
    record_check "$name" 0
    passed=$((passed + 1))
    echo "PASS $name ($((SECONDS - check_started))s)"
  else
    record_check "$name" 1
    failed=$((failed + 1))
    first_failed=${first_failed:-$name}
    echo "FAIL $name ($((SECONDS - check_started))s; $log_dir/$name.log)" >&2
    log_tail "$name"
  fi
  timings+=("$name=$((SECONDS - check_started))")
  heavy_unlock
done
python3 - "$durations" "${timings[@]+"${timings[@]}"}" <<'PY'
import json, pathlib, sys
path = pathlib.Path(sys.argv[1])
try: data = json.loads(path.read_text())
except (OSError, ValueError): data = {}
data.update({n: int(s) for n, _, s in (kv.partition('=') for kv in sys.argv[2:])})
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps(data, indent=2) + '\n')
PY
# Never attest files changed by a check (a clean Actions checkout does not need this).
if [[ $ci == false && -n "$(git status --porcelain --untracked-files=normal)" ]]; then
  echo 'FAIL worktree changed during checks' >&2
  failed=$((failed + 1))
  first_failed=${first_failed:-worktree}
fi
# A --check selection that ran nothing must not go green; only a docs-only skip of every selected name may.
if (( ${#only[@]} > 0 && passed + failed == 0 && docs_skipped < ${#only[@]} )); then
  echo 'FAIL --check selection ran no checks' >&2
  failed=$((failed + 1))
  first_failed=${first_failed:-selection}
fi
printf '%s checks passed in %ss; %s failed. Logs: %s\n' "$passed" "$((SECONDS - started))" "$failed" "$log_dir"
echo "Seconds per check: ${timings[*]:-none}"
if [[ $cheap == true ]]; then
  if (( failed > 0 )); then echo "CHEAP FAIL check=$first_failed"; else echo "CHEAP PASS $sha"; fi
fi
exit $(( failed > 0 ))
