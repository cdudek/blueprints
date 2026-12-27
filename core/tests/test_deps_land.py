"""Auto-merge exclusions are evaluated from the proposed tree and body."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('deps_land', ROOT / 'references/deps-land.py')
deps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deps)


class EligibilityTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        self.env.update(GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_SYSTEM='/dev/null')
        self.git('init', '-b', 'main')
        self.git('config', 'user.name', 'Test')
        self.git('config', 'user.email', 'test@example.invalid')
        (self.root / 'scripts').mkdir()
        shutil.copy(ROOT / 'references/ci-select.py', self.root / 'scripts/ci-select')
        self.rules([{'paths': ['package-lock.json', 'package.json'], 'tier': 'show', 'run': 'all'}])
        # The remote `ci` has passed on the head unless a test says otherwise.
        self.pr = {'body': '**🟡 Repair** — Restore pins.', 'labels': [], 'statusCheckRollup': [{'name': 'ci', 'conclusion': 'SUCCESS'}]}

    def git(self, *args):
        r = subprocess.run(['git', *args], cwd=self.root, env=self.env, text=True, capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def commit(self, message):
        self.git('add', '.')
        self.git('commit', '-m', message)
        return self.git('rev-parse', 'HEAD')

    def rules(self, rules, text=None):
        """Make these rules (or this raw text, or no file for None) the base commit the head is judged against."""
        path = self.root / '.github/ci-paths.json'
        path.parent.mkdir(exist_ok=True)
        if rules is None and text is None:
            path.unlink(missing_ok=True)
        else:
            path.write_text(text if text is not None else json.dumps({'rules': rules}))
        self.base = self.commit('base')

    def reason(self, paths=None):
        """Commit the changed paths on top of the base commit, as the bot's head, and ask about them."""
        paths = paths or ['package-lock.json']
        for path in paths:
            file = self.root / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(f'changed {path} {self.git("rev-list", "--count", "HEAD")}\n')
        self.commit('bot head')
        return deps.owner_reason(self.pr, paths, self.root, self.base)

    def test_repair_dependency_update_is_eligible(self):
        self.assertEqual(self.reason(), '')

    def test_terraform_paths_and_workflows_never_arm(self):
        for path in ['terraform/main.tf', '.github/workflows/terraform.yml', '.github/workflows/heapthat-terraform.yml']:
            self.assertIn('Terraform', self.reason([path]))

    def test_gate_and_permission_paths_never_arm(self):
        for path in ['.github/dependabot.yml', '.claude/settings.json', 'scripts/ci/gates-test.py', '.config/checks/complexity.json', 'boundary-map.yaml']:
            self.assertIn('CI gate', self.reason([path]))

    def test_approval_labels_never_arm(self):
        self.pr['labels'] = [{'name': 'ask'}]
        self.assertIn('approval', self.reason())

    def test_remote_ci_must_be_green_on_the_head(self):
        for rollup in ([], [{'name': 'ci', 'conclusion': ''}], [{'name': 'ci', 'conclusion': 'FAILURE'}], [{'name': 'lint', 'conclusion': 'SUCCESS'}]):
            self.pr['statusCheckRollup'] = rollup
            self.assertIn('remote ci', self.reason())

    def test_no_selector_on_the_base_never_arms(self):
        self.git('rm', '-q', 'scripts/ci-select')
        self.base = self.commit('no selector')
        self.assertIn('ask', self.reason())

    def test_the_path_rules_tier_decides_not_the_boundary_map_or_the_declared_class(self):
        for body in ['**🟠 Migrate**', '**🔴 Answer**', 'unknown']:
            self.pr['body'] = body
            self.assertEqual(self.reason(), '')
        (self.root / 'boundary-map.yaml').write_text('entries:\n- select:\n    paths: ["**"]\n  floor: Answer\n')
        self.base = self.commit('map')
        self.assertEqual(self.reason(), '')

    def test_ship_and_show_arm_but_ask_unmatched_and_unreadable_rules_do_not(self):
        self.rules([{'paths': ['package-lock.json'], 'tier': 'ship', 'run': []}])
        self.assertEqual(self.reason(), '')
        for rules in ([{'paths': ['package-lock.json'], 'tier': 'ask', 'run': 'all'}], [{'paths': ['src/*'], 'tier': 'show', 'run': 'all'}]):
            self.rules(rules)
            self.assertIn('ask', self.reason())
        self.rules(None, text='nope')
        self.assertIn('ask', self.reason())
        self.rules(None)
        self.assertIn('ask', self.reason())

    def test_a_bot_edit_to_the_rules_file_or_a_workflow_never_arms(self):
        self.rules([{'paths': ['*'], 'tier': 'ship', 'run': []}])
        for path in ['.github/ci-paths.json', '.github/workflows/ci.yml']:
            self.assertIn('ask', self.reason(['package-lock.json', path]))


if __name__ == '__main__':
    unittest.main()
