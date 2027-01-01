"""Shared runner behavioural fixtures; Git is real, checks and transport are local."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.work = self.root / 'work'
        self.work.mkdir()
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        self.env.pop('GITHUB_ACTIONS', None)
        self.env.update(PATH=f'{self.bin}:{os.environ["PATH"]}', CI_LOCAL_BASE_REF='origin/main',
                        GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_SYSTEM='/dev/null',
                        CI_LOCAL_LOCK=str(self.root / 'heavy.lock'))  # no test waits for this machine's real lock
        self.factory('exit 127')  # not installed: nor in its real line
        (self.work / 'scripts').mkdir()
        source = (ROOT / 'references/ci-local.sh').read_text().split('# END REPO CONFIG\n', 1)[1]
        config = "#!/usr/bin/env bash\nset -euo pipefail\nCHECK_NAMES=(code heavy)\nCHECK_COMMANDS=('test \"${FAIL_CODE:-}\" != 1' 'echo ran >> \"${HEAVY_LOG:-/dev/null}\"')\nCHECK_TOOLS=('' '')\nLOCAL_ONLY_CHECKS=(heavy)\n# END REPO CONFIG\n"
        (self.work / 'scripts/ci-local').write_text(config + source)
        (self.work / 'scripts/ci-local').chmod(0o755)
        # CI-44: docs-only is the base commit's selector picking no job, so the fixture carries the selector and a docs rule.
        shutil.copy(ROOT / 'references/ci-select.py', self.work / 'scripts/ci-select')
        (self.work / '.github').mkdir()
        (self.work / '.github/ci-paths.json').write_text(json.dumps({'rules': [{'paths': ['*.md', '*.txt'], 'tier': 'ship', 'run': []}]}))
        (self.work / 'README.md').write_text('# Example\n')
        (self.work / 'boundary-map.yaml').write_text('version: 1\n')
        self.git('init', '-b', 'main')
        self.git('config', 'user.name', 'Test')
        self.git('config', 'user.email', 'test@example.invalid')
        self.commit()
        self.git('init', '--bare', str(self.root / 'remote.git'))
        self.git('remote', 'add', 'origin', str(self.root / 'remote.git'))
        self.git('push', '-u', 'origin', 'main')

    def factory(self, body):
        stub = self.bin / 'factory'
        stub.write_text('#!/usr/bin/env bash\n' + body + '\n')
        stub.chmod(0o755)

    def run_cmd(self, *args, **env):
        return subprocess.run(args, cwd=self.work, env={**self.env, **env}, text=True, capture_output=True)

    def git(self, *args):
        r = self.run_cmd('git', *args)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def commit(self):
        self.git('add', '.')
        self.git('commit', '-m', 'fixture')

    def edit(self, path, text):
        file = self.work / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
        self.commit()

    def configure(self, checks, extra=''):
        """Replace the repo config block with `checks` ({name: command}) plus extra bash lines, and commit."""
        script = self.work / 'scripts/ci-local'
        body = script.read_text().split('# END REPO CONFIG\n', 1)[1]
        names = ' '.join(checks)
        commands = ' '.join(shlex.quote(c) for c in checks.values())
        script.write_text(f"#!/usr/bin/env bash\nset -euo pipefail\nCHECK_NAMES=({names})\nCHECK_COMMANDS=({commands})\n"
                          f"CHECK_TOOLS=({' '.join([chr(39)*2] * len(checks))})\n{extra}\n# END REPO CONFIG\n{body}")
        self.commit()

    def gate(self, *args, **env):
        return self.run_cmd('bash', 'scripts/ci-local', *args, **env)

    def test_docs_positive_runs_only_format_and_links(self):
        self.edit('README.md', '# Docs\n[Map](boundary-map.yaml)\n')
        r = self.gate(FAIL_CODE='1')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('PASS docs-format', r.stdout)
        self.assertIn('PASS docs-links', r.stdout)
        self.assertNotIn('PASS code', r.stdout)

    def test_explicit_full_suite_overrides_docs_scope_without_leaking_to_checks(self):
        script = self.work / 'scripts/ci-local'
        lines = script.read_text().splitlines()
        lines = [
            'CHECK_COMMANDS=(\'test "${FAIL_CODE:-}" != 1 && test "${CI_LOCAL_FULL_SUITE-unset}" = unset\' true)'
            if line.startswith('CHECK_COMMANDS=') else line for line in lines
        ]
        script.write_text('\n'.join(lines) + '\n')
        self.commit()
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.edit('README.md', '# Docs-only audit comparison\n')
        failed = self.gate(CI_LOCAL_FULL_SUITE='1', FAIL_CODE='1')
        self.assertEqual(failed.returncode, 1, failed.stdout + failed.stderr)
        self.assertIn('FAIL code', failed.stderr)
        passed = self.gate(CI_LOCAL_FULL_SUITE='1')
        self.assertEqual(passed.returncode, 0, passed.stdout + passed.stderr)
        self.assertIn('PASS code', passed.stdout)
        import json
        evidence = self.work / '.git/ci-local' / self.git('rev-parse', 'HEAD') / 'checks.json'
        self.assertEqual(json.loads(evidence.read_text())['selection'], 'full')
        self.assertEqual(self.gate(CI_LOCAL_FULL_SUITE='invalid').returncode, 2)

    def test_mixed_and_unknown_paths_run_full_gate(self):
        for path in ['docs/tool.py', 'changes/policy.json', 'src/code.ts', 'unrecognised.config']:
            with self.subTest(path=path):
                self.edit(path, 'code\n')
                r = self.gate(FAIL_CODE='1')
                self.assertEqual(r.returncode, 1)
                self.assertIn('FAIL code', r.stderr)

    def test_a_markdown_path_that_a_rule_selects_a_job_for_runs_the_full_gate(self):
        rules = self.work / '.github/ci-paths.json'
        rules.write_text(json.dumps({'rules': [{'paths': ['*.md'], 'tier': 'ship', 'run': ['unit']}]}))
        self.commit()
        self.git('push', 'origin', 'main')
        self.edit('README.md', '# Docs\n')
        r = self.gate(FAIL_CODE='1')
        self.assertEqual(r.returncode, 1)
        self.assertIn('FAIL code', r.stderr)

    def test_no_selector_on_the_base_runs_the_full_gate(self):
        self.git('rm', '-q', 'scripts/ci-select')
        self.commit()
        self.git('push', 'origin', 'main')
        self.edit('README.md', '# Docs\n')
        self.assertEqual(self.gate(FAIL_CODE='1').returncode, 1)

    def test_empty_diff_runs_full_gate(self):
        self.assertEqual(self.gate(FAIL_CODE='1').returncode, 1)

    def test_bad_format_and_links_fail_docs_gate(self):
        self.edit('README.md', '# Missing newline')
        self.assertIn('FAIL docs-format', self.gate().stderr)
        self.edit('README.md', '# Docs\n[Broken](missing-file.md)\n')
        self.assertIn('FAIL docs-links', self.gate().stderr)

    def test_deleted_link_target_is_not_hidden_by_baseline(self):
        self.edit('target.md', '# Target\n')
        self.edit('README.md', '# Docs\n[Target](target.md)\n')
        self.git('push', 'origin', 'main')
        self.git('rm', 'target.md')
        self.edit('README.md', '# Updated\n[Target](target.md)\n')
        self.assertIn('FAIL docs-links', self.gate().stderr)

    def test_dirty_worktree_fails(self):
        (self.work / 'untracked').write_text('dirty')
        self.assertEqual(self.gate().returncode, 1)

    def test_plain_run_runs_every_check_including_local_only(self):
        log = self.root / 'heavy.log'
        r = self.gate(HEAVY_LOG=str(log))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('PASS code', r.stdout)
        self.assertIn('PASS heavy', r.stdout)
        self.assertEqual(log.read_text(), 'ran\n')

    def test_ci_skips_local_only_checks(self):
        log = self.root / 'heavy.log'
        r = self.gate('--ci', HEAVY_LOG=str(log))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('PASS code', r.stdout)
        self.assertIn('SKIP heavy (local only)', r.stdout)
        self.assertNotIn('PASS heavy', r.stdout)
        self.assertFalse(log.exists())

    def test_ci_needs_no_clean_worktree_and_no_branch(self):
        (self.work / 'untracked').write_text('from an Actions setup step')
        self.git('checkout', '--detach')
        self.assertEqual(self.gate('--ci').returncode, 0)

    def test_failing_check_fails_both_modes(self):
        for args in ([], ['--ci']):
            with self.subTest(args=args):
                r = self.gate(*args, FAIL_CODE='1')
                self.assertEqual(r.returncode, 1)
                self.assertIn('FAIL code', r.stderr)

    def test_missing_tool_warns_locally_and_fails_in_ci(self):
        script = self.work / 'scripts/ci-local'
        script.write_text(script.read_text().replace("CHECK_TOOLS=('' '')", "CHECK_TOOLS=('no-such-tool-xyz' '')"))
        self.commit()
        self.assertEqual(self.gate().returncode, 0)
        r = self.gate('--ci')
        self.assertEqual(r.returncode, 1)
        self.assertIn('FAIL code: no-such-tool-xyz is not installed', r.stderr)

    def test_removed_and_unknown_flags_are_refused(self):
        for flag in ('--no-push', '--decision4', '--proposed-body', '--bogus'):
            with self.subTest(flag=flag):
                self.assertEqual(self.gate(flag).returncode, 2)
        self.assertEqual(self.gate('--help').returncode, 0)

    def test_no_mode_calls_gh_or_pushes(self):
        marker = self.root / 'gh-called'
        gh = self.bin / 'gh'
        gh.write_text(f'#!/bin/sh\ntouch {marker}\nexit 99\n')
        gh.chmod(0o755)
        hook = self.root / 'remote.git/hooks/pre-receive'
        hook.write_text('#!/bin/sh\nexit 1\n')
        hook.chmod(0o755)
        self.git('checkout', '-b', 'feature')
        self.edit('src/code.ts', 'code\n')
        for args in ([], ['--ci']):
            with self.subTest(args=args):
                self.assertEqual(self.gate(*args).returncode, 0)
        self.assertFalse(marker.exists())
        self.assertEqual(self.git('ls-remote', 'origin', 'refs/heads/feature'), '')

    def test_failing_check_prints_the_last_80_log_lines(self):
        self.configure({'code': 'for i in $(seq 100); do echo "line$i"; done; exit 1'})
        r = self.gate()
        self.assertEqual(r.returncode, 1)
        self.assertIn('line100\n', r.stdout)
        self.assertIn('line21\n', r.stdout)
        self.assertNotIn('line20\n', r.stdout)
        self.assertNotIn('::group::', r.stdout)
        r = self.gate('--ci', GITHUB_ACTIONS='true')
        self.assertIn('::group::code log (last 80 lines)\nline21\n', r.stdout)
        self.assertRegex(r.stdout, r'line100\n::endgroup::')

    def test_checks_run_cheapest_first_and_serial_checks_keep_their_slot(self):
        log = self.root / 'order.log'
        self.configure({n: f'echo {n} >> "$ORDER_LOG"' for n in 'abc'})
        durations = self.work / '.git/ci-local/durations.json'
        durations.parent.mkdir(exist_ok=True)
        durations.write_text(json.dumps({'a': 9, 'b': 5, 'c': 3}))
        self.assertEqual(self.gate(ORDER_LOG=str(log)).returncode, 0)
        self.assertEqual(log.read_text().split(), ['c', 'b', 'a'])
        self.assertEqual(sorted(json.loads(durations.read_text())), ['a', 'b', 'c', 'docs-format', 'docs-links'])
        log.unlink()
        durations.write_text(json.dumps({'a': 9, 'b': 5, 'c': 3}))
        self.configure({n: f'echo {n} >> "$ORDER_LOG"' for n in 'abc'}, 'CHECK_SERIAL=(a)')
        self.assertEqual(self.gate(ORDER_LOG=str(log)).returncode, 0)
        self.assertEqual(log.read_text().split(), ['a', 'c', 'b'])
        log.unlink()
        durations.unlink()
        self.assertEqual(self.gate(ORDER_LOG=str(log)).returncode, 0)
        self.assertEqual(log.read_text().split(), ['a', 'b', 'c'])

    def test_first_failure_stops_the_run_unless_keep_going(self):
        log = self.root / 'ran.log'
        self.configure({'first': 'exit 1', 'second': 'echo second >> "$RAN_LOG"'})
        r = self.gate(RAN_LOG=str(log))
        self.assertEqual(r.returncode, 1)
        self.assertIn('STOP at the first failure', r.stderr)
        self.assertFalse(log.exists())
        r = self.gate('--keep-going', RAN_LOG=str(log))
        self.assertEqual(r.returncode, 1)
        self.assertNotIn('STOP', r.stderr)
        self.assertEqual(log.read_text(), 'second\n')
        self.assertIn('Seconds per check: first=', r.stdout)

    def test_clean_start_removes_declared_paths_runner_leftovers_and_relative_env(self):
        self.configure({'code': 'test ! -e test-results && test -z "${PYTHONPATH:-}"'}, "CI_LOCAL_CLEAN_PATHS=(test-results)")
        (self.work / 'test-results').mkdir()
        (self.work / 'test-results/old.xml').write_text('stale')
        leftover = self.work / '.git/ci-local/containers/auth.json'
        leftover.parent.mkdir(parents=True)
        leftover.write_text('{}')
        r = self.gate(PYTHONPATH='relative/dir')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(leftover.exists())
        self.configure({'code': 'true'}, "CI_LOCAL_CLEAN_PATHS=(../outside)")
        self.assertEqual(self.gate().returncode, 2)

    def heavy_gate(self, lock, **env):
        self.configure({'code': 'echo ran >> "$HEAVY_LOG"'}, 'HEAVY_CHECKS=(code)')
        return subprocess.Popen(['bash', 'scripts/ci-local'], cwd=self.work, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                env={**self.env, 'CI_LOCAL_LOCK': str(lock), 'CI_LOCAL_LOCK_POLL': '0.1', **env})

    def hold(self, lock, pid):
        lock.mkdir()
        (lock / 'pid').write_text(str(pid))

    def test_heavy_check_waits_for_a_live_holder_then_runs(self):
        lock, log = self.root / 'heavy.lock', self.root / 'heavy.log'
        holder = subprocess.Popen(['sleep', '60'])
        self.addCleanup(holder.kill)
        self.hold(lock, holder.pid)
        p = self.heavy_gate(lock, HEAVY_LOG=str(log))
        self.addCleanup(p.kill)
        time.sleep(1)
        self.assertIsNone(p.poll())
        self.assertFalse(log.exists())
        shutil.rmtree(lock)
        out, err = p.communicate(timeout=20)
        self.assertEqual(p.returncode, 0, out + err)
        self.assertIn(f'waiting for heavy lock held by pid {holder.pid}', out)
        self.assertEqual(log.read_text(), 'ran\n')
        self.assertFalse(lock.exists())

    def test_heavy_check_takes_over_a_dead_holders_lock(self):
        lock, log = self.root / 'heavy.lock', self.root / 'heavy.log'
        dead = subprocess.Popen(['true'])
        dead.wait()
        self.hold(lock, dead.pid)
        out, err = self.heavy_gate(lock, HEAVY_LOG=str(log)).communicate(timeout=20)
        self.assertNotIn('waiting', out)
        self.assertEqual(log.read_text(), 'ran\n')
        self.assertFalse(lock.exists())

    def test_heavy_lock_is_skipped_in_actions(self):
        lock, log = self.root / 'heavy.lock', self.root / 'heavy.log'
        holder = subprocess.Popen(['sleep', '60'])
        self.addCleanup(holder.kill)
        self.hold(lock, holder.pid)
        p = self.heavy_gate(lock, HEAVY_LOG=str(log), GITHUB_ACTIONS='true')
        out, err = p.communicate(timeout=20)
        self.assertEqual(p.returncode, 0, out + err)
        self.assertEqual(log.read_text(), 'ran\n')
        self.assertTrue(lock.exists())

    # `factory heavy --wait N -- command...`, as the runner calls it: it writes down the call, then does what LINE says.
    LINE = """if [[ $* == 'heavy --help' ]]; then echo '--wait --turn'; exit; fi
echo "$1 $2 $3 $4" >> "$CALLS"
shift 4
eval "${LINE:-}"
"$@\""""

    def test_heavy_check_takes_its_turn_in_the_line_and_not_the_lock(self):
        log, calls = self.root / 'heavy.log', self.root / 'calls'
        self.factory(self.LINE)
        self.configure({'code': 'true', 'big': 'test ! -e "$CI_LOCAL_LOCK"\necho "a  b" >> "$HEAVY_LOG"'}, 'HEAVY_CHECKS=(big)')
        r = self.gate(HEAVY_LOG=str(log), CALLS=str(calls), LINE='sleep 3')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(calls.read_text(), 'heavy --wait 86400 --\n')  # the light check asks for no turn
        self.assertEqual(log.read_text(), 'a  b\n')
        self.assertIn('big takes its turn', r.stdout)
        seconds = json.loads((self.work / '.git/ci-local/durations.json').read_text())
        self.assertLess(seconds['big'], 3)  # the wait is not the check's time

    def test_a_check_that_got_no_turn_or_ran_over_it_fails(self):
        self.factory(self.LINE)
        self.configure({'big': 'true'}, 'HEAVY_CHECKS=(big)')
        self.assertEqual(self.gate(CALLS='/dev/null').returncode, 0)  # leaves the start of an older run behind
        time.sleep(2)
        for code in ('75', '124'):
            with self.subTest(code):
                r = self.gate(CALLS='/dev/null', LINE=f'echo HEAVY; exit {code}')
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertRegex(r.stderr, r'FAIL big \([01]s;')  # not since the older run
                self.assertIn('HEAVY', r.stdout)  # the log says why

    def test_a_factory_without_turns_leaves_the_lock_as_it_was(self):
        lock, log = self.root / 'heavy.lock', self.root / 'heavy.log'
        self.factory('if [[ $* == "heavy --help" ]]; then echo "--wait WAIT"; exit; fi; exit 9')
        out, err = self.heavy_gate(lock, HEAVY_LOG=str(log)).communicate(timeout=20)
        self.assertEqual(log.read_text(), 'ran\n', out + err)
        self.assertNotIn('takes its turn', out)

    def test_actions_and_cheap_never_ask_for_a_turn(self):
        calls = self.root / 'calls'
        self.factory('echo "$*" >> "$CALLS"; echo "--turn"')
        self.configure({'big': 'true'}, 'HEAVY_CHECKS=(big)')
        self.assertEqual(self.gate('--cheap', CALLS=str(calls)).returncode, 0)
        self.assertEqual(self.gate(CALLS=str(calls), GITHUB_ACTIONS='true').returncode, 0)
        self.assertFalse(calls.exists())

    def cheap_config(self):
        self.configure({'a': 'echo a >> "$ORDER_LOG"; test "${FAIL_A:-}" != 1', 'big': 'echo big >> "$ORDER_LOG"', 'c': 'echo c >> "$ORDER_LOG"'},
                       'HEAVY_CHECKS=(big)')

    def test_cheap_skips_heavy_checks_keeps_order_and_ends_with_a_pass_line(self):
        log = self.root / 'order.log'
        self.cheap_config()
        durations = self.work / '.git/ci-local/durations.json'
        durations.parent.mkdir(exist_ok=True)
        durations.write_text(json.dumps({'a': 9, 'c': 3}))
        lock = self.root / 'heavy.lock'
        r = self.gate('--cheap', ORDER_LOG=str(log), CI_LOCAL_LOCK=str(lock))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(log.read_text().split(), ['c', 'a'])
        self.assertIn('SKIP big (heavy)', r.stdout)
        self.assertEqual(r.stdout.splitlines()[-1], f'CHEAP PASS {self.git("rev-parse", "HEAD")}')
        self.assertFalse(lock.exists())

    def test_cheap_writes_no_receipt(self):
        self.cheap_config()
        self.assertEqual(self.gate('--cheap', ORDER_LOG='/dev/null').returncode, 0)
        self.assertFalse((self.work / '.git/ci-local' / self.git('rev-parse', 'HEAD') / 'checks.json').exists())
        self.assertEqual(self.gate(ORDER_LOG='/dev/null').returncode, 0)
        self.assertTrue((self.work / '.git/ci-local' / self.git('rev-parse', 'HEAD') / 'checks.json').exists())

    def test_cheap_failure_stops_names_the_check_and_honours_keep_going(self):
        log = self.root / 'order.log'
        self.cheap_config()
        r = self.gate('--cheap', ORDER_LOG=str(log), FAIL_A='1')
        self.assertEqual(r.returncode, 1)
        self.assertIn('STOP at the first failure', r.stderr)
        self.assertEqual(r.stdout.splitlines()[-1], 'CHEAP FAIL check=a')
        self.assertEqual(log.read_text().split(), ['a'])
        log.unlink()
        r = self.gate('--cheap', '--keep-going', ORDER_LOG=str(log), FAIL_A='1')
        self.assertEqual(r.returncode, 1)
        self.assertEqual(log.read_text().split(), ['a', 'c'])
        self.assertEqual(r.stdout.splitlines()[-1], 'CHEAP FAIL check=a')

    def test_cheap_with_ci_is_an_error(self):
        r = self.gate('--cheap', '--ci')
        self.assertEqual(r.returncode, 2)
        self.assertIn('cannot be combined', r.stderr)

    def staged(self, **checks):
        """Configure checks as {name: (stage, command)}; every command appends its name to $RAN_LOG."""
        self.configure({n: f'echo {n} >> "$RAN_LOG"; {c}' for n, (_, c) in checks.items()},
                       f"CHECK_STAGES=({' '.join(st for st, _ in checks.values())})")

    def test_stage_runs_only_its_checks_and_combines_with_ci_and_keep_going(self):
        log = self.root / 'ran.log'
        self.staged(lint=('static', 'exit 1'), format=('static', 'true'), unit=('unit', 'true'), smoke=('e2e-smoke', 'true'))
        r = self.gate('--ci', '--keep-going', '--stage', 'static', RAN_LOG=str(log))
        self.assertEqual(r.returncode, 1)
        self.assertEqual(sorted(log.read_text().split()), ['format', 'lint'])
        self.assertIn('PASS docs-format', r.stdout)
        log.unlink()
        r = self.gate('--ci', '--stage', 'unit', RAN_LOG=str(log))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(log.read_text(), 'unit\n')
        self.assertNotIn('docs-format', r.stdout)

    def test_stage_without_checks_says_so_and_passes(self):
        self.staged(unit=('unit', 'true'))
        r = self.gate('--ci', '--stage', 'build')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('no checks in stage build', r.stdout)

    def test_config_without_stages_is_all_static(self):
        log = self.root / 'ran.log'
        self.configure({'a': 'echo a >> "$RAN_LOG"', 'b': 'echo b >> "$RAN_LOG"'})
        self.assertIn('no checks in stage unit', self.gate('--stage', 'unit', RAN_LOG=str(log)).stdout)
        self.assertFalse(log.exists())
        self.assertEqual(self.gate('--stage', 'static', RAN_LOG=str(log)).returncode, 0)
        self.assertEqual(sorted(log.read_text().split()), ['a', 'b'])

    def test_docs_only_diff_runs_its_checks_in_static_only(self):
        self.staged(unit=('unit', 'true'))
        self.git('push', 'origin', 'main')
        self.edit('README.md', '# Docs\n')
        self.assertIn('no checks in stage unit', self.gate('--stage', 'unit').stdout)
        self.assertIn('PASS docs-format', self.gate('--stage', 'static').stdout)

    def test_bad_stage_names_and_counts_are_refused(self):
        self.staged(unit=('unit', 'true'))
        self.assertEqual(self.gate('--stage', 'bogus').returncode, 2)
        self.assertEqual(self.gate('--stage').returncode, 2)
        self.configure({'a': 'true', 'b': 'true'}, "CHECK_STAGES=(unit)")
        self.assertEqual(self.gate().returncode, 2)
        self.configure({'a': 'true'}, "CHECK_STAGES=(bogus)")
        self.assertEqual(self.gate().returncode, 2)

    def test_stage_run_leaves_the_full_receipt_alone(self):
        self.staged(unit=('unit', 'true'))
        self.assertEqual(self.gate(RAN_LOG='/dev/null').returncode, 0)
        sha = self.git('rev-parse', 'HEAD')
        receipt = self.work / '.git/ci-local' / sha / 'checks.json'
        before = receipt.read_text()
        self.assertEqual(self.gate('--stage', 'static', RAN_LOG='/dev/null').returncode, 0)
        self.assertEqual(receipt.read_text(), before)

    def test_check_runs_only_that_check_with_stage_setup_and_no_receipt(self):
        log = self.root / 'ran.log'
        self.staged(lint=('static', 'true'), unit=('unit', 'true'), smoke=('e2e-smoke', 'true'))
        r = self.gate('--ci', '--check', 'unit', RAN_LOG=str(log))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(log.read_text(), 'unit\n')
        self.assertIn('PASS unit', r.stdout)
        self.assertNotIn('docs-format', r.stdout)
        sha = self.git('rev-parse', 'HEAD')
        self.assertFalse((self.work / '.git/ci-local' / sha / 'checks.json').exists())
        self.assertTrue((self.work / '.git/ci-local/check' / sha / 'unit.log').exists())
        log.unlink()
        r = self.gate('--check', 'lint', '--check', 'smoke', RAN_LOG=str(log))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(sorted(log.read_text().split()), ['lint', 'smoke'])
        self.assertEqual(self.gate('--check', 'docs-links').returncode, 0)

    def test_check_failure_fails_and_unknown_name_fails(self):
        self.staged(lint=('static', 'exit 1'), unit=('unit', 'true'))
        r = self.gate('--ci', '--check', 'lint', RAN_LOG='/dev/null')
        self.assertEqual(r.returncode, 1)
        self.assertIn('FAIL lint', r.stderr)
        r = self.gate('--ci', '--check', 'lnt', RAN_LOG='/dev/null')
        self.assertEqual(r.returncode, 2)
        self.assertIn("Unknown check 'lnt'", r.stderr)
        self.assertEqual(self.gate('--check', 'unit', '--check', 'lnt', RAN_LOG='/dev/null').returncode, 2)
        self.assertEqual(self.gate('--check').returncode, 2)
        self.assertEqual(self.gate('--check', 'unit', '--stage', 'unit').returncode, 2)

    def test_check_names_match_exactly_never_as_globs_or_substrings(self):
        self.staged(lint=('static', 'true'), format=('static', 'true'))
        for bad in ('*', '?', 'l*', 'lint format', 'format lint', ' lint', 'lint ', ''):
            with self.subTest(name=bad):
                r = self.gate('--check', bad, RAN_LOG='/dev/null')
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn('Unknown check', r.stderr)
        r = self.gate('--stage', '*')
        self.assertEqual(r.returncode, 2)
        self.assertIn('Unknown stage', r.stderr)

    def test_check_selection_that_runs_nothing_fails_unless_docs_only(self):
        self.staged(lint=('static', 'true'))
        r = self.gate('--check', 'lint', RAN_LOG='/dev/null')
        self.assertEqual(r.returncode, 0, r.stderr)
        # A selected check that is skipped (here: its tool is missing locally) leaves nothing executed.
        script = self.work / 'scripts/ci-local'
        script.write_text(script.read_text().replace("CHECK_TOOLS=('')", "CHECK_TOOLS=('no-such-tool-xyz')"))
        self.commit()
        r = self.gate('--check', 'lint', RAN_LOG='/dev/null')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('ran no checks', r.stderr)
        # Docs-only: every selected check is skipped for that reason and the run still passes.
        self.git('push', 'origin', 'main')
        self.edit('README.md', '# Docs\n')
        r = self.gate('--check', 'lint')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('SKIP lint (not selected for a docs-only change)', r.stdout)

    def test_ci_refuses_a_local_only_check_but_a_local_run_allows_it(self):
        log = self.root / 'heavy.log'
        r = self.gate('--ci', '--check', 'heavy', HEAVY_LOG=str(log))
        self.assertEqual(r.returncode, 2)
        self.assertIn('local only', r.stderr)
        self.assertFalse(log.exists())
        self.assertEqual(self.gate('--check', 'heavy', HEAVY_LOG=str(log)).returncode, 0)
        self.assertEqual(log.read_text(), 'ran\n')

    def test_check_in_a_docs_only_diff_is_skipped_not_a_typo(self):
        self.staged(unit=('unit', 'true'))
        self.git('push', 'origin', 'main')
        self.edit('README.md', '# Docs\n')
        r = self.gate('--check', 'unit', RAN_LOG='/dev/null')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('SKIP unit (not selected for a docs-only change)', r.stdout)
        self.assertEqual(self.gate('--ci', '--check', 'docs-format').returncode, 0)

    def test_ci_check_runs_the_named_check_even_in_a_docs_only_diff(self):
        # `changes` already chose the jobs; a selected stage must never pass by skipping its own check.
        log = self.root / 'ran.log'
        self.staged(unit=('unit', 'true'))
        self.git('push', 'origin', 'main')
        self.edit('README.md', '# Docs\n')
        r = self.gate('--ci', '--check', 'unit', RAN_LOG=str(log))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn('SKIP', r.stdout)
        self.assertEqual(log.read_text(), 'unit\n')

    def test_the_docs_checks_need_no_matching_node(self):
        self.edit('.nvmrc', '99\n')
        self.git('push', 'origin', 'main')
        self.edit('README.md', '# Docs\n')
        self.assertEqual(self.gate('--ci', '--check', 'docs-format', '--check', 'docs-links').returncode, 0)
        r = self.gate('--ci')
        self.assertEqual(r.returncode, 1)
        self.assertIn('Node', r.stderr + r.stdout)

    def test_script_has_no_publication_code(self):
        source = (ROOT / 'references/ci-local.sh').read_text()
        for needle in ('gh ', 'git push', '/statuses', 'AI_REVIEW', 'CI_LOCAL_PR'):
            self.assertNotIn(needle, source)


DRIFT = ROOT / 'references/ci-workflow-drift.py'
CONFIG = """#!/usr/bin/env bash
set -euo pipefail
CHECK_NAMES=(format lint unit build e2e-smoke gates heavy)
CHECK_COMMANDS=(true true true true true true true)
CHECK_STAGES=(static static unit build e2e-smoke extras extras)
LOCAL_ONLY_CHECKS=(heavy)
# END REPO CONFIG
"""
# The job and check ids a matching workflow holds; docs-format and docs-links are runner built-ins.
# They run in the `changes` job, which workflow() adds, so a stage job lists only its own checks.
MATCHING = {'static': ['format', 'lint'], 'unit': ['unit'], 'build': ['build', 'e2e-smoke'], 'extras': ['gates']}
STAGE_IF = "contains(fromJSON(needs.changes.outputs.jobs || '[]'), '{job}')"
UNIT_HEAD = '  unit:\n    needs: changes\n    if: ' + STAGE_IF.format(job='unit') + '\n'
SELECT_LINES = ['set -euo pipefail', 'base=$(git merge-base "origin/$BASE_REF" HEAD)',
                'if git cat-file -e "$base:scripts/ci-select" 2>/dev/null; then',
                'git show "$base:scripts/ci-select" > "$RUNNER_TEMP/ci-select"',
                'out=$(python3 -I "$RUNNER_TEMP/ci-select" --base "$base")',
                'if [ -n "$(git diff --name-only "$base" HEAD -- .github/workflows .github/ci-paths.json)" ]; then out=$(printf \'%s\\n\' \'jobs={all}\' \'tier=ask\'); fi',
                'printf \'%s\\n\' "$out" | tee -a "$GITHUB_OUTPUT"', 'else',
                "printf '%s\\n' 'jobs={all}' 'tier=ask' | tee -a \"$GITHUB_OUTPUT\"", 'fi']


GATE_LINES = ['if [ "$DRAFT" = true ]; then echo "draft: CI runs once the PR is ready"; exit 1; fi',
              """echo "$NEEDS" | jq -r 'to_entries[] | "\\(.key): \\(.value.result)"'""",
              """echo "$NEEDS" | jq -e --argjson want '{want}' --argjson jobs "$JOBS" '([keys[]] | sort) == $want and .changes.result == "success" and ($jobs - ($want - ["changes"]) == []) and all(to_entries[] | select(.key != "changes"); .value.result == (if (.key | IN($jobs[])) then "success" else "skipped" end))' >/dev/null"""]


def gate_run(want):
    return ''.join(f'          {line.replace("{want}", json.dumps(sorted(want), separators=(",", ":")))}\n' for line in GATE_LINES)


def workflow(jobs, needs=None, want=None):
    everything = json.dumps(list(jobs), separators=(',', ':'))
    lines = ['name: CI', 'on: pull_request', 'jobs:', '  changes:', '    if: github.event.pull_request.draft == false', '    runs-on: ubuntu-latest',
             '    outputs:', '      jobs: ${{ steps.select.outputs.jobs }}', '      tier: ${{ steps.select.outputs.tier }}', '    steps:',
             '      - uses: actions/checkout@v7', '      - id: select', '        env:', '          BASE_REF: ${{ github.base_ref }}', '        run: |']
    lines += [f'          {line.replace("{all}", everything)}' for line in SELECT_LINES]
    for check in ('docs-format', 'docs-links'):
        lines += [f'      - name: Step {check}', '        if: ${{ !cancelled() }}', f'        run: bash scripts/ci-local --ci --check {check}']
    for job, checks in jobs.items():
        lines += [f'  {job}:', '    needs: changes', f'    if: {STAGE_IF.format(job=job)}', '    runs-on: ubuntu-latest', '    steps:', '      - uses: actions/checkout@v7']
        for check in checks:
            lines += [f'      - name: Step {check}', '        if: ${{ !cancelled() }}', f'        run: bash scripts/ci-local --ci --check {check}']
    needs = ['changes', *jobs] if needs is None else needs
    want = ['changes', *jobs] if want is None else want
    return '\n'.join(lines + ['  ci:', f'    needs: [{", ".join(needs)}]', '    if: always()', '    runs-on: ubuntu-latest', '    steps:',
                              '      - env:', '          NEEDS: ${{ toJSON(needs) }}', '          DRAFT: ${{ github.event.pull_request.draft }}',
                              '          JOBS: ${{ needs.changes.outputs.jobs }}', '        run: |']) + '\n' + gate_run(want)


class DriftGuardTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'scripts').mkdir()
        (self.root / 'scripts/ci-local').write_text(CONFIG)
        shutil.copy(ROOT / 'references/ci-select.py', self.root / 'scripts/ci-select')
        (self.root / '.github').mkdir()
        self.rules({'rules': []})

    def rules(self, data):
        (self.root / '.github/ci-paths.json').write_text(json.dumps(data))

    def drift(self, text):
        path = self.root / 'ci.yml'
        path.write_text(text)
        return subprocess.run([sys.executable, str(DRIFT), '--root', str(self.root), '--workflow', str(path)], text=True, capture_output=True)

    def changed(self, edit):
        jobs = {job: list(checks) for job, checks in MATCHING.items()}
        edit(jobs)
        return self.drift(workflow(jobs))

    def test_matching_pair_passes(self):
        r = self.drift(workflow(MATCHING))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('PASS', r.stdout)

    def test_missing_step_fails(self):
        r = self.changed(lambda jobs: jobs['unit'].remove('unit'))
        self.assertEqual(r.returncode, 1)
        self.assertIn('check unit has no step', r.stderr)

    def test_extra_step_fails_whether_unknown_or_local_only(self):
        for extra in ('typo', 'heavy'):
            with self.subTest(extra=extra):
                r = self.changed(lambda jobs: jobs['extras'].append(extra))
                self.assertEqual(r.returncode, 1)
                self.assertIn(f'step for {extra} matches no CI check', r.stderr)

    def test_step_in_the_wrong_job_fails(self):
        def move(jobs):
            jobs['unit'].remove('unit')
            jobs['static'].append('unit')
        r = self.changed(move)
        self.assertEqual(r.returncode, 1)
        self.assertIn('check unit runs in job static, but its stage puts it in unit', r.stderr)

    def test_duplicate_step_and_bulk_step_fail(self):
        r = self.changed(lambda jobs: jobs['static'].append('lint'))
        self.assertIn('check lint has more than one step', r.stderr)
        bulk = workflow(MATCHING).replace('--check format', '--stage static')
        r = self.drift(bulk)
        self.assertEqual(r.returncode, 1)
        self.assertIn('without --check', r.stderr)

    def test_ci_job_must_need_every_job_with_checks(self):
        r = self.drift(workflow(MATCHING, needs=['static', 'unit', 'build']))
        self.assertEqual(r.returncode, 1)
        self.assertIn('job ci does not need extras', r.stderr)

    def test_stages_default_to_static_and_local_only_may_be_absent(self):
        (self.root / 'scripts/ci-local').write_text(CONFIG.replace('CHECK_STAGES=(static static unit build e2e-smoke extras extras)\n', ''))
        self.rules({'jobs': ['static'], 'rules': []})
        r = self.drift(workflow({'static': ['format', 'lint', 'unit', 'build', 'e2e-smoke', 'gates']}))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_neutralised_check_steps_fail(self):
        base = workflow(MATCHING)
        step = '        run: bash scripts/ci-local --ci --check lint\n'
        cases = {
            'step continue-on-error': (step, step + '        continue-on-error: true\n', 'sets continue-on-error'),
            'step continue-on-error expression': (step, step + "        continue-on-error: ${{ github.event_name == 'pull_request' }}\n", 'sets continue-on-error'),
            'wrong if': ('if: ${{ !cancelled() }}\n        run: bash scripts/ci-local --ci --check lint', 'if: ${{ always() }}\n        run: bash scripts/ci-local --ci --check lint', 'an if other than'),
            'if false': ('if: ${{ !cancelled() }}\n        run: bash scripts/ci-local --ci --check lint', 'if: false\n        run: bash scripts/ci-local --ci --check lint', 'an if other than'),
            'or true': ('--check lint\n', '--check lint || true\n', 'must run exactly'),
            'or colon': ('--check lint\n', '--check lint || :;\n', 'must run exactly'),
            'semicolon true': ('--check lint\n', '--check lint; true\n', 'must run exactly'),
            'set +e': ('run: bash scripts/ci-local --ci --check lint\n', 'run: set +e; bash scripts/ci-local --ci --check lint\n', 'must run exactly'),
            'background': ('--check lint\n', '--check lint &\n', 'must run exactly'),
            'extra command': ('--check lint\n', '--check lint && echo done\n', 'must run exactly'),
            'multiline': ('run: bash scripts/ci-local --ci --check lint\n', 'run: |\n          bash scripts/ci-local --ci --check lint\n          echo done\n', 'must run exactly'),
        }
        for label, (old, new, message) in cases.items():
            with self.subTest(label):
                self.assertIn(old, base)
                r = self.drift(base.replace(old, new, 1))
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn(message, r.stderr)

    def test_job_level_continue_on_error_fails_but_false_is_fine(self):
        base = workflow(MATCHING)
        marker = UNIT_HEAD
        self.assertIn(marker, base)
        r = self.drift(base.replace(marker, marker + '    continue-on-error: true\n', 1))
        self.assertEqual(r.returncode, 1)
        self.assertIn('job unit holds check steps and sets continue-on-error', r.stderr)
        r = self.drift(base.replace(marker, marker + '    continue-on-error: false\n', 1))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_check_steps_need_ci_flag_and_jobs_need_the_draft_condition(self):
        base = workflow(MATCHING)
        r = self.drift(base.replace('scripts/ci-local --ci --check lint', 'scripts/ci-local --check lint'))
        self.assertEqual(r.returncode, 1)
        self.assertIn('must run exactly', r.stderr)
        for label, old, new in (('missing', UNIT_HEAD, '  unit:\n    needs: changes\n'),
                                ('wrong', UNIT_HEAD, '  unit:\n    needs: changes\n    if: always()\n')):
            with self.subTest(label):
                r = self.drift(base.replace(old, new, 1))
                self.assertEqual(r.returncode, 1)
                self.assertIn('job unit holds check steps and needs `if: ' + STAGE_IF.format(job='unit') + '`', r.stderr)

    def test_ci_job_needs_exactly_the_check_jobs(self):
        r = self.drift(workflow(MATCHING).replace('needs: [changes, static, unit, build, extras]', 'needs: [changes, static, unit, build, extras, other]'))
        self.assertEqual(r.returncode, 1)
        self.assertIn('job ci needs other, which holds no check steps', r.stderr)

    def test_dropping_a_job_from_the_gate_fails_even_when_want_follows(self):
        for label, needs, want in (('needs only', ['static', 'unit', 'build'], None),
                                   ('needs and want', ['static', 'unit', 'build'], ['static', 'unit', 'build']),
                                   ('want only', None, ['static', 'unit', 'build']),
                                   ('extra in want', None, ['static', 'unit', 'build', 'extras', 'other'])):
            with self.subTest(label):
                r = self.drift(workflow(MATCHING, needs=needs, want=want))
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertTrue('job ci does not need extras' in r.stderr or 'the ci gate run must be exactly' in r.stderr, r.stderr)

    def test_any_change_to_the_gate_run_fails(self):
        base = workflow(MATCHING)
        last = "then \"success\" else \"skipped\" end))' >/dev/null\n"
        cases = {
            'or true': (last, last.replace('\n', ' || true\n')),
            'extra line': (last, last + '          true\n'),
            'dropped assertion': (' and .changes.result == "success"', ''),
            'dropped skipped rule': (' else "skipped" end', ' else "success" end'),
            'draft check': ('exit 1; fi', 'exit 0; fi'),
            'unsorted want': ('["build","changes","extras","static","unit"]', '["static","unit","build","extras","changes"]'),
            'spaced want': ('["build","changes","extras","static","unit"]', '["build", "extras", "static", "unit"]'),
        }
        for label, (old, new) in cases.items():
            with self.subTest(label):
                self.assertIn(old, base)
                r = self.drift(base.replace(old, new, 1))
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn('the ci gate run must be exactly the canonical text', r.stderr)

    def test_gate_step_and_job_cannot_be_neutralised(self):
        base = workflow(MATCHING)
        step = '      - env:\n          NEEDS: ${{ toJSON(needs) }}\n'
        job = '    if: always()\n'
        cases = {
            'step if': (step, step.replace('- env:', '- if: false\n        env:'), 'the ci gate step sets if'),
            'step continue-on-error': (step, step.replace('- env:', '- continue-on-error: true\n        env:'), 'the ci gate step sets continue-on-error'),
            'step shell': (step, step.replace('- env:', '- shell: sh\n        env:'), 'the ci gate step sets a shell other than bash'),
            'step working-directory': (step, step.replace('- env:', '- working-directory: /tmp\n        env:'), 'the ci gate step sets a working-directory'),
            'step PATH': (step, step + '          PATH: /tmp/evil\n', 'the ci gate step sets env PATH'),
            'extra env': (step, step + '          EXTRA: 1\n', 'the ci gate step env must be exactly'),
            'job continue-on-error': (job, job + '    continue-on-error: true\n', 'job ci sets continue-on-error'),
            'job if': (job, '    if: success()\n', 'job ci must keep `if: always()`'),
            'no job if': (job, '', 'job ci must keep `if: always()`'),
            'job defaults shell': (job, job + '    defaults:\n      run:\n        shell: sh\n', 'job ci sets a shell other than bash'),
            'job env LD_PRELOAD': (job, job + '    env:\n      LD_PRELOAD: /tmp/x.so\n', 'job ci sets env LD_PRELOAD'),
        }
        for label, (old, new, message) in cases.items():
            with self.subTest(label):
                self.assertIn(old, base)
                r = self.drift(base.replace(old, new, 1))
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn(message, r.stderr)
        two = base + '      - run: echo hi\n'
        self.assertIn('exactly one step', self.drift(two).stderr)

    @unittest.skipUnless(shutil.which('jq'), 'jq is not installed')
    def test_the_gate_jq_fails_closed(self):
        base = workflow(MATCHING)
        want = json.dumps(sorted(['changes', *MATCHING]), separators=(',', ':'))
        filter_ = [line for line in GATE_LINES if '--argjson' in line][0].replace('{want}', want)
        stages = list(MATCHING)
        ok = {job: {'result': 'success'} for job in ['changes', *stages]}
        skipped = {**ok, 'unit': {'result': 'skipped'}, 'extras': {'result': 'skipped'}}
        selected = ['static', 'build']
        cases = {'all selected and green': (ok, stages, 0), 'two selected, two skipped': (skipped, ['static', 'build'], 0),
                 'nothing selected': ({**{j: {'result': 'skipped'} for j in stages}, 'changes': {'result': 'success'}}, [], 0),
                 'selected job failed': ({**ok, 'unit': {'result': 'failure'}}, stages, 1),
                 'selected job skipped': ({**ok, 'unit': {'result': 'skipped'}}, stages, 1),
                 'unselected job ran': (ok, selected, 1),
                 'changes failed': ({**ok, 'changes': {'result': 'failure'}}, stages, 1),
                 'changes skipped': ({**ok, 'changes': {'result': 'skipped'}}, stages, 1),
                 'static missing': ({k: v for k, v in ok.items() if k != 'static'}, stages, 1), 'empty': ({}, stages, 1),
                 'extra job': ({**ok, 'other': {'result': 'success'}}, stages, 1),
                 'selected job not in needs': (ok, [*stages, 'lint'], 1),
                 'selected name is the changes job': (ok, [*stages, 'changes'], 1),
                 'no jobs output': (ok, None, 1)}
        self.assertIn(want, base)
        for label, (needs, jobs, code) in cases.items():
            with self.subTest(label):
                env = {**os.environ, 'NEEDS': json.dumps(needs), 'JOBS': '' if jobs is None else json.dumps(jobs)}
                r = subprocess.run(['bash', '-c', filter_], env=env, text=True, capture_output=True)
                self.assertEqual(r.returncode == 0, code == 0, r.stderr)  # jq exits 2 on an unreadable JOBS, still a failure

    def test_rules_the_selector_would_reject_fail_the_guard(self):
        for rules in ({'rules': [{'paths': ['*.md'], 'tier': ['show'], 'run': []}]}, {'rules': [{'paths': ['*.md'], 'tier': 'ship', 'run': ['nope']}]}):
            self.rules(rules)
            r = self.drift(workflow(MATCHING))
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertIn('rule 1 needs', r.stderr)

    def test_an_old_workflow_without_changes_gets_a_clear_message(self):
        old = workflow(MATCHING).split('  changes:')[0] + '  static:\n    if: github.event.pull_request.draft == false\n    steps: []\n'
        r = self.drift(old)
        self.assertEqual(r.returncode, 1)
        self.assertIn('predates CI-44', r.stderr)

    def test_a_missing_or_wrong_rules_file_fails(self):
        (self.root / '.github/ci-paths.json').unlink()
        self.assertIn('ci-paths.json is missing', self.drift(workflow(MATCHING)).stderr)
        self.rules({'jobs': ['static', 'unit'], 'rules': []})
        r = self.drift(workflow(MATCHING))
        self.assertEqual(r.returncode, 1)
        self.assertIn('but .github/ci-paths.json lists', r.stderr)

    def test_the_select_step_and_changes_job_cannot_be_neutralised(self):
        base = workflow(MATCHING)
        cases = {'wrong draft if': ('  changes:\n    if: github.event.pull_request.draft == false\n', '  changes:\n    if: always()\n', 'job changes holds check steps and needs `if:'),
                 'stage without needs': ('  unit:\n    needs: changes\n', '  unit:\n', 'job unit holds check steps and must need changes'),
                 'select or true': ('tee -a "$GITHUB_OUTPUT"\n          else', 'tee -a "$GITHUB_OUTPUT" || true\n          else', 'the select step run must be exactly the canonical text'),
                 'select tier ship': ("'tier=ask'", "'tier=ship'", 'the select step run must be exactly the canonical text'),
                 'select head script': ('git show "$base:scripts/ci-select"', 'cat scripts/ci-select', 'the select step run must be exactly the canonical text'),
                 'select env': ('BASE_REF: ${{ github.base_ref }}', 'BASE_REF: main', 'the select step env must be exactly'),
                 'outputs': ('jobs: ${{ steps.select.outputs.jobs }}', 'jobs: ${{ \'["static"]\' }}', 'job changes must expose exactly the outputs'),
                 'select if': ('      - id: select\n', '      - id: select\n        if: false\n', 'the select step sets if')}
        for label, (old, new, message) in cases.items():
            with self.subTest(label):
                self.assertIn(old, base)
                r = self.drift(base.replace(old, new, 1))
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn(message, r.stderr)

    def test_shell_directory_and_environment_overrides_fail_at_every_level(self):
        base = workflow(MATCHING)
        step = '        run: bash scripts/ci-local --ci --check lint\n'
        job = UNIT_HEAD
        head = 'jobs:\n'
        cases = {
            'step shell': (step, step + '        shell: sh\n', 'sets a shell other than bash'),
            'step shell expression': (step, step + '        shell: "true {0}"\n', 'sets a shell other than bash'),
            'step working-directory': (step, step + '        working-directory: /tmp\n', 'sets a working-directory'),
            'step PATH': (step, step + '        env:\n          PATH: /tmp/evil\n', 'sets env PATH'),
            'step BASH_ENV': (step, step + '        env:\n          BASH_ENV: /tmp/x\n', 'sets env BASH_ENV'),
            'step ENV': (step, step + '        env:\n          ENV: /tmp/x\n', 'sets env ENV'),
            'step SHELLOPTS': (step, step + '        env:\n          SHELLOPTS: xtrace\n', 'sets env SHELLOPTS'),
            'step LD_PRELOAD': (step, step + '        env:\n          LD_PRELOAD: /tmp/x.so\n', 'sets env LD_PRELOAD'),
            'step NODE_OPTIONS': (step, step + '        env:\n          NODE_OPTIONS: --require /tmp/x.js\n', 'sets env NODE_OPTIONS'),
            'step PYTHONPATH': (step, step + '        env:\n          PYTHONPATH: /tmp\n', 'sets env PYTHONPATH'),
            'step lowercase ld_library_path': (step, step + '        env:\n          ld_library_path: /tmp\n', 'sets env ld_library_path'),
            'step DYLD_INSERT_LIBRARIES': (step, step + '        env:\n          DYLD_INSERT_LIBRARIES: /tmp/x\n', 'sets env DYLD_INSERT_LIBRARIES'),
            'step BASH_FUNC': (step, step + '        env:\n          BASH_FUNC_git%%: () { :; }\n', 'sets env BASH_FUNC_git%%'),
            'job GIT_CONFIG_GLOBAL': (job, job + '    env:\n      GIT_CONFIG_GLOBAL: /tmp/x\n', 'sets env GIT_CONFIG_GLOBAL'),
            'job RUBYOPT': (job, job + '    env:\n      RUBYOPT: -r/tmp/x\n', 'sets env RUBYOPT'),
            'workflow PERL5OPT': (head, 'env:\n  PERL5OPT: -M/tmp/x\n' + head, 'sets env PERL5OPT'),
            'job defaults shell': (job, job + '    defaults:\n      run:\n        shell: sh\n', 'sets a shell other than bash'),
            'job defaults directory': (job, job + '    defaults:\n      run:\n        working-directory: sub\n', 'sets a working-directory'),
            'job env PATH': (job, job + '    env:\n      PATH: /tmp/evil\n', 'sets env PATH'),
            'workflow defaults shell': (head, 'defaults:\n  run:\n    shell: sh\n' + head, 'the workflow'),
            'workflow env BASH_ENV': (head, 'env:\n  BASH_ENV: /tmp/x\n' + head, 'sets env BASH_ENV'),
        }
        for label, (old, new, message) in cases.items():
            with self.subTest(label):
                self.assertIn(old, base)
                r = self.drift(base.replace(old, new, 1))
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn(message, r.stderr)

    def test_bash_shell_and_ordinary_env_are_fine(self):
        base = workflow(MATCHING)
        step = '        run: bash scripts/ci-local --ci --check lint\n'
        r = self.drift(base.replace(step, step + '        shell: bash\n        env:\n          CI_LOCAL_BASE_REF: origin/main\n', 1)
                       .replace('jobs:\n', 'defaults:\n  run:\n    shell: bash\n' + 'jobs:\n', 1))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_a_step_without_an_if_still_passes(self):
        r = self.drift(workflow(MATCHING).replace('        if: ${{ !cancelled() }}\n', ''))
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_the_shipped_template_matches_its_own_check_ids(self):
        names = ['format', 'lint', 'typecheck', 'arch', 'slop', 'secrets', 'workflow-lint', 'unit', 'build', 'e2e-smoke', 'gates', 'migrate']
        stages = ['static'] * 7 + ['unit', 'build', 'e2e-smoke', 'extras', 'extras']
        (self.root / 'scripts/ci-local').write_text(CONFIG.replace('(format lint unit build e2e-smoke gates heavy)', f'({" ".join(names)})')
                                                    .replace('(true true true true true true true)', '(' + ' '.join(['true'] * len(names)) + ')')
                                                    .replace('(static static unit build e2e-smoke extras extras)', f'({" ".join(stages)})')
                                                    .replace('(heavy)', '()'))
        r = subprocess.run([sys.executable, str(DRIFT), '--root', str(self.root), '--workflow', str(ROOT / 'references/ci.yml')], text=True, capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == '__main__':
    unittest.main()
