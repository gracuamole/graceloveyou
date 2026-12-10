"""Daily memory uses targeted edits; all external services are stubbed."""
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, patch

from review_bot import Review, Store, retain_revision_labels, revision_input


class MemoryFormatTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'state.json'
        self.path.write_text(json.dumps(dict(version=1, started=True, offset=0, reports={})))
        self.store = Store(self.path)
        self.tg = Mock()
        self.tg.call.side_effect = lambda *a, **kw: {'message_id': self.tg.call.call_count}
        self.bot = Review(self.store, self.tg, 11, -200, -300, owner=12)
        self.sample = json.loads((Path(__file__).parent / 'fixtures/november_1_2026.json').read_text())
        self.entries = [self.memory(1, 'remove OLD MAN\'S from the location remember change'),
                        self.memory(6, 'delete the "Wave height" section remember change')]
        self.store.data['memory'] = dict(version=1, next_id=7, entries=deepcopy(self.entries))
        for mocked in (patch.dict('os.environ', {'LLM_PROVIDER': 'gemini'}, clear=True),
                       patch('review_bot.time.sleep'),
                       patch('review_bot.revise', side_effect=AssertionError('Whole-report rewrite used'))):
            mocked.start()
            self.addCleanup(mocked.stop)

    @staticmethod
    def memory(number, text, active=True):
        return dict(id=number, text=text, active=active, user_id=12, chat_id=-200,
                    update_id=number, source_revision=1, source_date='2026-10-30')

    def generate(self):
        self.bot.generate(self.sample['date'], self.sample['forecast'], self.sample['name'])
        return self.bot.s['reports'][self.sample['date']]

    def assert_format(self, parts):
        text = '\n\n'.join(parts)
        self.assertEqual(text.count('INTERMEDIATE-ADVANCED'), 1)
        self.assertNotIn('\nINTERMEDIATE\n', text)
        self.assertNotIn('\nADVANCED\n', text)
        self.assertNotIn('Wave height:', text)

    def test_daily_memory_reaches_scoped_editor_and_checker_when_already_met(self):
        report = self.generate()
        before = deepcopy(report['parts'])
        expected = 'remove OLD MAN\'S from the location\n\ndelete the "Wave height" section'
        self.assertTrue(report['memory_pending'])

        def ai(instructions, payload):
            context = json.loads(payload)
            if 'draft' in context:
                self.assertIn('Change only what is requested', instructions)
                self.assertEqual(context['feedback'], expected)
                self.assertNotIn('remembered_feedback', context)
                self.assertNotIn('wave_height', context['report_format'])
                self.assertTrue(all(key.startswith('P') for key in context['draft']))
                return '[]'  # Both standing instructions are already satisfied.
            self.assertEqual(context['request'], expected)
            self.assertEqual(context['changes'], [])
            self.assertEqual(context['full_result'], before)
            self.assertIn('already satisfied', instructions)
            self.assert_format(context['full_result'])
            return 'OK'

        with patch('review_bot.gemini_request', side_effect=ai) as model:
            self.bot.advance('2026-10-31', draft_only=True)
        self.assertEqual(model.call_count, 2)
        self.assertEqual(report['parts'], before)
        self.assertFalse(report['memory_pending'])
        self.assertEqual(report['status'], 'review')
        self.assertNotIn('approval', report)
        self.assertTrue(report['prompt_ids'])
        delivered = '\n'.join(c.kwargs['text'] for c in self.tg.call.call_args_list)
        self.assert_format([delivered])
        self.assertTrue(all(c.kwargs['chat_id'] == -200 for c in self.tg.call.call_args_list))
        saved = Store(self.path).data
        self.assertEqual(saved['memory']['entries'], self.entries)
        self.assertEqual(saved['reports'][self.sample['date']]['remembered_feedback'], self.entries)

    def test_memory_request_contains_only_active_saved_and_rebuild_feedback_in_order(self):
        report = self.generate()
        report['remembered_feedback'].append(self.memory(7, 'Split the levels remember change', active=False))
        report['rebuild_feedback'] = ['Keep the location title case change', 'Keep cautions short remember  change\n']
        original = deepcopy(report)
        self.bot.revision = Mock(return_value=report['parts'][:])
        self.bot.apply_memory(report)
        self.bot.revision.assert_called_once_with(report,
            'remove OLD MAN\'S from the location\n\ndelete the "Wave height" section\n\n'
            'Keep the location title case\n\nKeep cautions short')
        self.assertEqual(report, original)

    def test_scoped_memory_deletes_legacy_wave_line_without_rewriting_other_lines(self):
        report = self.generate()
        report['parts'][0] = report['parts'][0].replace('📍Batubolong, Canggu',
            '📍Batubolong, Canggu\n🌊 Wave height: chest height all day')
        old = deepcopy(report['parts'])
        expected = [p.replace('\n🌊 Wave height: chest height all day', '') for p in old]

        def ai(instructions, payload):
            context = json.loads(payload)
            if 'draft' in context:
                key = next(key for key, value in context['draft'].items()
                           if value['text'].startswith('🌊 Wave height:'))
                return json.dumps([dict(id=key, new=[])])
            self.assertEqual(context['full_result'], expected)
            self.assertEqual(len(context['changes']), 1)
            return 'OK'

        with patch('review_bot.gemini_request', side_effect=ai) as model:
            result = self.bot.apply_memory(report)
        self.assertEqual(model.call_count, 2)
        self.assertEqual(result, expected)
        self.assertEqual(report['parts'], old)
        self.assert_format(result)
        self.assertNotIn('Wave height:', retain_revision_labels(report, '\n\n'.join(result)))

    def test_advanced_only_hours_and_surf_height_inputs_survive_daily_memory(self):
        for day in self.sample['forecast']['daily']:
            for row in day['hourly']:
                row['energy'] = {'nearshore': 1200}
                row['rating'] = {'key': 'FAIR'}
        report = self.generate()
        before = deepcopy(report['parts'])
        with patch('review_bot.gemini_request', side_effect=['[]', 'OK']):
            self.bot.advance('2026-10-31', draft_only=True)
        self.assertEqual(report['parts'], before)
        self.assert_format(before)
        self.assertIn('Advanced only:', '\n'.join(before))
        self.assertIn('Both levels: No qualifying window.', '\n'.join(before))
        context = json.loads(revision_input(report, 'Keep it short'))
        self.assertTrue(all('surf_max_ft' in hour['conditions'] for hour in context['forecast']['intervals']))
        self.assertIn('breaking surf below 2.5 m', report['generation_reasoning'])
        self.assertNotIn('Wave height:', report['generation_reasoning'])

    def test_inactive_memory_needs_no_edit(self):
        report = self.generate()
        for entry in report['remembered_feedback']:
            entry['active'] = False
        self.bot.revision = Mock(side_effect=AssertionError('No active instruction'))
        self.assertEqual(self.bot.apply_memory(report), report['parts'])
        self.bot.revision.assert_not_called()
