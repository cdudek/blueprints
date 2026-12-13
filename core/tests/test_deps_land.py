"""Auto-merge exclusions are evaluated from the proposed tree and body."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('deps_land', ROOT / 'references/deps-land.py')
deps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deps)
deps.SELECT = ROOT / 'references/ci-select.py'


class EligibilityTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / '.github').mkdir()
        self.rules([{'paths': ['package-lock.json', 'package.json'], 'tier': 'show', 'run': 'all'}])
        (self.root / 'sdlc.json').write_text('{"tiers": false}')
        self.pr = {'body': '**🟡 Repair** — Restore pins.', 'labels': []}

    def rules(self, rules):
        (self.root / '.github/ci-paths.json').write_text(json.dumps({'rules': rules}))

    def reason(self, paths=None):
        return deps.owner_reason(self.pr, paths or ['package-lock.json'], self.root)

    def test_repair_dependency_update_is_eligible(self):
        self.assertEqual(self.reason(), '')

    def test_terraform_paths_and_workflows_never_arm(self):
        for path in ['terraform/main.tf', '.github/workflows/terraform.yml', '.github/workflows/heapthat-terraform.yml']:
            self.assertIn('Terraform', self.reason([path]))

    def test_tiers_and_approval_labels_never_arm(self):
        self.pr['labels'] = [{'name': 'ask'}]
        self.assertIn('approval', self.reason())
        self.pr['labels'] = []
        (self.root / 'sdlc.json').write_text('{"tiers": true}')
        self.assertIn('approval', self.reason())

    def test_the_path_rules_tier_decides_not_the_boundary_map_or_the_declared_class(self):
        for body in ['**🟠 Migrate**', '**🔴 Answer**', 'unknown']:
            self.pr['body'] = body
            self.assertEqual(self.reason(), '')
        (self.root / 'boundary-map.yaml').write_text('entries:\n- select:\n    paths: ["**"]\n  floor: Answer\n')
        self.assertEqual(self.reason(), '')

    def test_ship_and_show_arm_but_ask_unmatched_and_unreadable_rules_do_not(self):
        self.rules([{'paths': ['package-lock.json'], 'tier': 'ship', 'run': []}])
        self.assertEqual(self.reason(), '')
        for rules in ([{'paths': ['package-lock.json'], 'tier': 'ask', 'run': 'all'}], [{'paths': ['src/*'], 'tier': 'show', 'run': 'all'}]):
            self.rules(rules)
            self.assertIn('ask', self.reason())
        (self.root / '.github/ci-paths.json').write_text('nope')
        self.assertIn('ask', self.reason())
        (self.root / '.github/ci-paths.json').unlink()
        self.assertIn('ask', self.reason())

    def test_a_bot_edit_to_the_rules_file_or_a_workflow_never_arms(self):
        self.rules([{'paths': ['*'], 'tier': 'ship', 'run': []}])
        for path in ['.github/ci-paths.json', '.github/workflows/ci.yml']:
            self.assertIn('ask', self.reason(['package-lock.json', path]))


if __name__ == '__main__':
    unittest.main()
