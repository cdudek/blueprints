"""CI-44 selector fixtures; Git is real, the rules file lives in the base commit."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
SELECT = ROOT / 'references/ci-select.py'
ALL = ['static', 'unit', 'build', 'extras']
RULES = {'rules': [
    {'paths': ['CLAUDE.md'], 'tier': 'show', 'run': []},
    {'paths': ['*.md', 'docs/*.png'], 'tier': 'ship', 'run': []},
    {'paths': ['tests/*'], 'tier': 'ship', 'run': ['static', 'unit']},
    {'paths': ['src/*'], 'tier': 'show', 'run': 'all'},
    {'paths': ['migrations/*'], 'tier': 'ask', 'run': ['unit', 'extras']},
    {'paths': ['src/generated/*'], 'tier': 'ship', 'run': []},
]}


class SelectTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        self.env.update(GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_SYSTEM='/dev/null')
        self.count = 0
        self.git('init', '-b', 'main')
        self.git('config', 'user.name', 'Test')
        self.git('config', 'user.email', 'test@example.invalid')
        self.write('.github/ci-paths.json', json.dumps(RULES))
        self.write('README.md', '# Example\n')
        self.git('add', '.')
        self.git('commit', '-m', 'base')
        self.base = self.git('rev-parse', 'HEAD')

    def git(self, *args):
        r = subprocess.run(['git', *args], cwd=self.work, env=self.env, text=True, capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def write(self, path, text='x\n'):
        file = self.work / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)

    def select(self, *paths, base=None):
        """Commit `paths` on top of the base and run the selector; return (jobs, tier)."""
        for path in paths:
            self.count += 1
            self.write(path, f'changed {path} {self.count}\n')
        if paths:
            self.git('add', '.')
            self.git('commit', '-m', 'change')
        r = subprocess.run([sys.executable, '-I', str(SELECT), '--base', base or self.base], cwd=self.work, env=self.env, text=True, capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        values = dict(line.split('=', 1) for line in r.stdout.splitlines())
        return json.loads(values['jobs']), values['tier']

    def test_docs_only_runs_no_job_and_takes_the_rule_tier(self):
        self.assertEqual(self.select('docs/guide.md', 'docs/map.png'), ([], 'ship'))

    def test_a_show_rule_sets_the_tier(self):
        self.assertEqual(self.select('CLAUDE.md'), ([], 'show'))

    def test_first_matching_rule_wins(self):
        # CLAUDE.md also matches `*.md` (ship), and src/generated/x also matches `src/*` (show, all).
        self.assertEqual(self.select('CLAUDE.md'), ([], 'show'))
        self.assertEqual(self.select('src/generated/x.ts'), (ALL, 'show'))

    def test_union_of_jobs_and_strictest_tier(self):
        self.assertEqual(self.select('tests/a.py', 'migrations/1.sql'), (['static', 'unit', 'extras'], 'ask'))

    def test_a_job_list_keeps_the_rules_job_order(self):
        self.assertEqual(self.select('migrations/1.sql')[0], ['unit', 'extras'])

    def test_unknown_path_runs_everything_and_asks(self):
        self.assertEqual(self.select('docs/a.md', 'unrecognised.config'), (ALL, 'ask'))

    def test_empty_diff_runs_everything_and_asks(self):
        self.assertEqual(self.select(), (ALL, 'ask'))

    def test_gate_files_run_everything_and_ask_even_when_a_rule_matches(self):
        self.write('.github/ci-paths.json', json.dumps({'rules': [{'paths': ['*'], 'tier': 'ship', 'run': []}]}))
        self.git('commit', '-am', 'relax rules')
        base = self.git('rev-parse', 'HEAD')
        for path in ('.github/workflows/ci.yml', '.github/ci-paths.json', 'scripts/ci-select', 'scripts/ci-workflow-drift.py', 'scripts/ci/gates-test.py', 'scripts/ci/nested/x.py'):
            with self.subTest(path=path):
                self.assertEqual(self.select(path, base=base), (ALL, 'ask'))

    def test_a_change_cannot_relabel_its_own_paths(self):
        self.write('.github/ci-paths.json', json.dumps({'rules': [{'paths': ['src/*'], 'tier': 'ship', 'run': []}]}))
        self.assertEqual(self.select('src/a.ts'), (ALL, 'ask'))

    def test_the_base_rules_decide_not_the_head_rules(self):
        self.assertEqual(self.select('src/a.ts'), (ALL, 'show'))

    def test_unreadable_rules_run_everything_and_ask(self):
        bad = {'not json': 'nope', 'no rules': '{}', 'unknown tier': json.dumps({'rules': [{'paths': ['*'], 'tier': 'auto', 'run': []}]}),
               'unknown job': json.dumps({'rules': [{'paths': ['*'], 'tier': 'ship', 'run': ['lint']}]}),
               'empty paths': json.dumps({'rules': [{'paths': [], 'tier': 'ship', 'run': []}]})}
        for label, text in bad.items():
            with self.subTest(label):
                self.write('.github/ci-paths.json', text)
                self.git('commit', '-am', label)
                base = self.git('rev-parse', 'HEAD')
                self.assertEqual(self.select('README.md', base=base), (ALL, 'ask'))

    def test_missing_rules_file_and_unknown_base_run_everything_and_ask(self):
        self.git('rm', '-q', '.github/ci-paths.json')
        self.git('commit', '-m', 'drop rules')
        self.assertEqual(self.select('README.md', base=self.git('rev-parse', 'HEAD')), (ALL, 'ask'))
        self.assertEqual(self.select('README.md', base='0' * 40), (ALL, 'ask'))

    def test_the_rules_may_name_their_own_jobs(self):
        self.write('.github/ci-paths.json', json.dumps({'jobs': ['static', 'unit'], 'rules': [{'paths': ['src/*'], 'tier': 'show', 'run': 'all'}]}))
        self.git('commit', '-am', 'two jobs')
        base = self.git('rev-parse', 'HEAD')
        self.assertEqual(self.select('src/a.ts', base=base), (['static', 'unit'], 'show'))
        self.assertEqual(self.select('other.txt', base=base), (['static', 'unit'], 'ask'))

    def test_star_crosses_directories(self):
        self.assertEqual(self.select('src/deep/er/a.ts'), (ALL, 'show'))

    def test_a_rename_counts_both_paths(self):
        self.write('src/a.ts')
        self.git('add', '.')
        self.git('commit', '-m', 'add')
        base = self.git('rev-parse', 'HEAD')
        (self.work / 'docs').mkdir()
        self.git('mv', 'src/a.ts', 'docs/a.md')
        self.git('commit', '-m', 'move')
        self.assertEqual(self.select(base=base), (ALL, 'show'))

    def test_the_shipped_example_rules_are_readable(self):
        examples = sorted(ROOT.parent.glob('*/references/ci-paths*.json'))
        self.assertGreaterEqual(len(examples), 3)
        for example in examples:
            with self.subTest(example=str(example.relative_to(ROOT.parent))):
                self.write('.github/ci-paths.json', example.read_text())
                self.git('commit', '-am', 'example')
                base = self.git('rev-parse', 'HEAD')
                jobs, tier = self.select('README.md', 'CLAUDE.md', base=base)
                self.assertEqual((jobs, tier), ([], 'show'))
                self.assertEqual(self.select('unrecognised.config', base=base)[1], 'ask')
                self.assertEqual(self.select('.claude/settings.json', base=base), (ALL, 'ask'))
                self.assertEqual(self.select('terraform/README.md', base=base), (ALL, 'ask'))

    def test_the_stack_examples_send_each_test_to_the_job_that_runs_it(self):
        cases = {'nextjs': {'tests/e2e/checkout.spec.ts': 'build'},
                 'fastapi': {'tests/fixtures/gates/case.py': 'extras'}}
        for stack, paths in cases.items():
            self.write('.github/ci-paths.json', (ROOT.parent / stack / 'references/ci-paths.json').read_text())
            self.git('commit', '-am', stack)
            base = self.git('rev-parse', 'HEAD')
            for path, job in paths.items():
                with self.subTest(stack=stack, path=path):
                    jobs, tier = self.select(path, base=base)
                    self.assertIn(job, jobs)
                    self.assertNotEqual(tier, 'ask')

    def test_terraform_is_ask_even_where_a_broader_rule_matches_first(self):
        self.assertEqual(self.select('terraform/README.md'), (ALL, 'ask'))

    def test_a_submodule_set_to_ignore_all_still_counts(self):
        self.git('config', 'diff.ignoreSubmodules', 'all')
        self.write('README.md', 'changed\n')
        self.git('update-index', '--add', '--cacheinfo', f'160000,{self.base},vendor/dep')
        self.git('add', 'README.md')
        self.git('commit', '-m', 'bump')
        self.assertEqual(self.select(), (ALL, 'ask'))

    def test_a_malformed_tier_falls_back_instead_of_crashing(self):
        for tier in (['show'], {'a': 1}, None):
            self.write('.github/ci-paths.json', json.dumps({'rules': [{'paths': ['*.md'], 'tier': tier, 'run': []}]}))
            self.git('commit', '-am', 'bad tier')
            self.assertEqual(self.select('docs/x.md', base=self.git('rev-parse', 'HEAD')), (ALL, 'ask'))

    def test_a_workflow_or_rules_edit_runs_every_stage_of_the_running_workflow(self):
        # The base rules list two stages; the proposed workflow has four, so the select step must not trust the selector's list.
        workflow = yaml.safe_load((ROOT / 'references/ci.yml').read_text())
        step = next(s for s in workflow['jobs']['changes']['steps'] if s.get('id') == 'select')
        self.write('.github/ci-paths.json', json.dumps({'jobs': ['static', 'unit'], 'rules': []}))
        self.write('scripts/ci-select', SELECT.read_text())
        self.git('add', '.')
        self.git('commit', '-m', 'base with two stages')
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.write('.github/workflows/ci.yml', 'name: CI\n')
        self.git('add', '.')
        self.git('commit', '-m', 'add stages')
        output = self.work / 'out'
        env = {**self.env, 'BASE_REF': 'main', 'RUNNER_TEMP': self.temp.name, 'GITHUB_OUTPUT': str(output)}
        r = subprocess.run(['bash', '-c', step['run']], cwd=self.work, env=env, text=True, capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(output.read_text().splitlines(), ['jobs=["static","unit","build","extras"]', 'tier=ask'])


if __name__ == '__main__':
    unittest.main()
