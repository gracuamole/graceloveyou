import unittest
from unittest.mock import Mock, patch

from test_gate import GateError, WORKFLOW, require_tested_commit, get_json


class TestGate(unittest.TestCase):
    def setUp(self):
        self.sha = 'a' * 40
        self.repo = 'gracuamole/graceloveyou'
        self.run = dict(id=8, workflow_id=4, path=WORKFLOW, head_sha=self.sha,
                        head_branch='main', event='push', head_repository={'full_name': self.repo},
                        status='completed', conclusion='success', run_attempt=1)

    def gate(self, runs, detail=None, timeout=0):
        def get(path):
            if path == '/actions/workflows/phase2-tests.yml':
                return dict(id=4, path=WORKFLOW, state='active')
            if '/runs?' in path:
                return {'workflow_runs': runs}
            return detail or max(runs, key=lambda r: r['id'])
        return require_tested_commit(get, self.sha, self.repo, timeout=timeout)

    def test_exact_commit_and_workflow_are_required(self):
        self.assertEqual(self.gate([self.run]), 8)
        for field, value in [('head_sha','b'*40), ('workflow_id',5), ('path','other.yml'),
                             ('head_branch','review-state'), ('event','pull_request'),
                             ('head_repository', {'full_name':'someone/fork'})]:
            with self.subTest(field=field), self.assertRaises(GateError):
                self.gate([dict(self.run, **{field:value})])

    def test_failed_cancelled_or_rerunning_result_cannot_use_old_success(self):
        for conclusion in ('failure','cancelled','skipped','timed_out',None):
            with self.subTest(conclusion=conclusion), self.assertRaises(GateError):
                self.gate([self.run, dict(self.run, id=9, conclusion=conclusion)])
        with self.assertRaises(GateError):
            self.gate([self.run], dict(self.run, run_attempt=2, status='in_progress', conclusion=None))

    def test_waits_for_missing_or_pending_run_then_accepts_success(self):
        get = Mock(side_effect=[
            dict(id=4,path=WORKFLOW,state='active'), {'workflow_runs':[]},
            {'workflow_runs':[self.run]}, self.run])
        sleep = Mock()
        result = require_tested_commit(get,self.sha,self.repo,clock=lambda:0,sleep=sleep)
        self.assertEqual(result,8)
        sleep.assert_called_once_with(15)

    def test_missing_tests_fail_without_a_result(self):
        with self.assertRaisesRegex(GateError, 'missing or still running'):
            self.gate([])

    def test_api_error_does_not_leak_token(self):
        from urllib.error import HTTPError
        with patch('test_gate.urlopen', side_effect=HTTPError('SECRET_URL',403,'SECRET_TOKEN',{},None)):
            with self.assertRaises(GateError) as caught:
                get_json('/actions/workflows/phase2-tests.yml',self.repo,'SECRET_TOKEN')
        self.assertIn('403',str(caught.exception))
        self.assertNotIn('SECRET',str(caught.exception))

    def test_production_checkout_and_branch_must_match(self):
        from test_gate import main
        env = {'GITHUB_SHA': self.sha, 'GITHUB_REPOSITORY':self.repo,
               'GITHUB_REF':'refs/heads/main', 'GH_TOKEN':'SECRET_TOKEN'}
        with patch.dict('os.environ', env, clear=True), patch('test_gate.subprocess.check_output',
                return_value='b'*40), patch('test_gate.require_tested_commit') as gate:
            with self.assertRaisesRegex(GateError, 'checked-out code'):
                main()
            gate.assert_not_called()
        env['GITHUB_REF'] = 'refs/heads/review-state'
        with patch.dict('os.environ', env, clear=True), patch('test_gate.require_tested_commit') as gate:
            with self.assertRaisesRegex(GateError, 'production from main'):
                main()
            gate.assert_not_called()

    def test_workflow_gates_production_before_state_access_and_sending(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        production = (root / '.github/workflows/surf-review.yml').read_text()
        self.assertNotIn('unittest discover', production)
        self.assertLess(production.index('python test_gate.py'), production.index('ref: review-state'))
        self.assertLess(production.index('python test_gate.py'), production.index('python review_bot.py --run'))
        self.assertIn('ref: ${{ github.sha }}', production)
        ci = (root / '.github/workflows/phase2-tests.yml').read_text()
        self.assertIn('python -m unittest discover -s tests -v', ci)
        self.assertIn('node --test cloudflare/worker.test.mjs', ci)
