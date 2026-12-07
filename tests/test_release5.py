import json
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

import review_bot as rb
from generation_route import needed
from inline_edits import complete_report


ORIGINAL = ('Forecast date: 8 December 2026\n\n🟢 BATU BOLONG\n'
            '🌊 Wave height: chest height all day\n\n'
            '1️⃣ BEGINNER\nAll day is surfable - Inside break\n\n'
            '2️⃣ INTERMEDIATE\nAll day is surfable - Outside break\n\n'
            '3️⃣ ADVANCED\nAll day is surfable - Outside break\n\n'
            '⚠️ CAUTIONS\n- Conditions may become windy later in the day.')


class ReleaseFive(unittest.TestCase):
    def setUp(self):
        self.report = dict(date='2026-12-08', name='BATU BOLONG', revision=1, forecast={},
                           parts=[ORIGINAL], status='review', draft_ids=[10], prompt_ids=[11])

    def test_complete_paste_is_exact_and_does_not_call_ai(self):
        pasted = ORIGINAL.replace('chest height', 'shoulder height').replace('Inside break', 'Inside break  — coach recommended')
        for prefix in ('', 'DRAFT 2026-12-08 v1 (1/1)\n\n'):
            with patch('review_bot.gemini_request') as model:
                result = rb.scoped_revision(self.report, prefix + pasted + '\n\nchange')
            self.assertEqual(result, [pasted])
            model.assert_not_called()
        self.assertEqual(self.report['parts'], [ORIGINAL])

    def test_header_alone_is_not_a_whole_report(self):
        self.assertFalse(complete_report('Forecast date: 8 December 2026', ORIGINAL))

    def test_partial_paste_locates_only_and_preserves_exact_spacing(self):
        pasted = '1️⃣ BEGINNER\nAll day is surfable - Inside break  (coach recommended)'
        with patch('review_bot.gemini_request', side_effect=[
                json.dumps(dict(start='P0L5', end='P0L6')), 'OK']) as model:
            result = rb.scoped_revision(self.report, pasted + '\nchange')
        self.assertEqual(result, [ORIGINAL.replace('1️⃣ BEGINNER\nAll day is surfable - Inside break', pasted)])
        self.assertIn('Do not return or rewrite', model.call_args_list[0].args[0])
        self.assertIn('character for character', model.call_args_list[1].args[0])

    def test_paste_cannot_replace_neighbors_without_checker_approval(self):
        pasted = '1️⃣ BEGINNER\nCoach recommended.'
        wrong = json.dumps(dict(start='P0L5', end='P0L9'))
        correct = json.dumps(dict(start='P0L5', end='P0L6'))
        with patch('review_bot.gemini_request', side_effect=[wrong,
                'REJECT: P0L8 and P0L9 remove the intermediate section.', correct, 'OK']) as model:
            result = rb.scoped_revision(self.report, pasted + '\nchange')
        self.assertIn('2️⃣ INTERMEDIATE\nAll day is surfable - Outside break', result[0])
        self.assertIn('P0L9', json.loads(model.call_args_list[2].args[1])['validation_feedback'])

    def test_ambiguous_unheaded_paste_does_not_guess(self):
        with patch('review_bot.gemini_request') as model:
            with self.assertRaisesRegex(rb.SafeError, 'Please name the section'):
                rb.scoped_revision(self.report, 'All day is surfable - Outside break, coach recommended\nchange')
        model.assert_not_called()

    def test_model_can_recognize_an_unheaded_pasted_sentence(self):
        text = 'Waves will be choppy all morning.'
        response = json.dumps(dict(start='P0L15', end='P0L15', excerpt=text))
        with patch('review_bot.gemini_request', side_effect=[response, 'OK']):
            result = rb.scoped_revision(self.report, text + '\nchange')
        self.assertEqual(result, [ORIGINAL.replace('- Conditions may become windy later in the day.', text)])

    def test_ai_cannot_polish_unheaded_paste(self):
        raw = json.dumps(dict(start='P0L15', end='P0L15', excerpt='A polished sentence.'))
        with patch('review_bot.gemini_request', return_value=raw) as model:
            with self.assertRaisesRegex(rb.SafeError, 'exactly'):
                rb.scoped_revision(self.report, 'Waves will be choppy all morning.\nchange')
        self.assertEqual(model.call_count, 11)

    def test_success_on_tenth_retry_and_every_retry_uses_original(self):
        edit = json.dumps([dict(id='P0L2', new=['🟢 Batu Bolong'])])
        answers = [edit, 'REJECT: P0L2 needs another attempt.'] * 10 + [edit, 'OK']
        self.report['pending_feedback'] = [dict(text='rename location change')]
        with patch('review_bot.gemini_request', side_effect=answers) as model:
            result = rb.scoped_revision(self.report, 'rename location change', checkpoint=Mock())
        self.assertEqual(model.call_count, 22)
        self.assertEqual(self.report['pending_feedback'][0]['edit_attempts'], 11)
        self.assertEqual(self.report['pending_feedback'][0]['ai_calls'], 22)
        for index in range(0, 22, 2):
            self.assertEqual(json.loads(model.call_args_list[index].args[1])['draft']['P0L2']['text'], '🟢 BATU BOLONG')
        self.assertEqual(result, [ORIGINAL.replace('🟢 BATU BOLONG', '🟢 Batu Bolong')])

    def test_invalid_edits_stop_at_eleven_attempts_even_without_checker(self):
        self.report['pending_feedback'] = [{}]
        with patch('review_bot.gemini_request', return_value='broken JSON') as model:
            with self.assertRaises(rb.SafeError):
                rb.scoped_revision(self.report, 'rename location change', checkpoint=Mock())
        self.assertEqual(model.call_count, 11)
        restarted = json.loads(json.dumps(self.report))
        with patch('review_bot.gemini_request') as model:
            with self.assertRaisesRegex(rb.SafeError, 'attempt limit'):
                rb.scoped_revision(restarted, 'rename location change', checkpoint=Mock())
            model.assert_not_called()

    def test_old_call_budget_is_carried_forward_without_reset(self):
        self.report['pending_feedback'] = [dict(ai_calls=4)]
        with patch('review_bot.gemini_request', return_value='bad') as model:
            with self.assertRaises(rb.SafeError):
                rb.scoped_revision(self.report, 'rename location change', checkpoint=Mock())
        self.assertEqual(model.call_count, 9)
        self.assertEqual(self.report['pending_feedback'][0]['edit_attempts'], 11)

    def test_generation_route_boundaries_and_saved_draft_recovery(self):
        state = dict(started=True, reports={})
        before = datetime(2026, 12, 7, 3, 6, tzinfo=rb.BALI)
        after = before.replace(minute=7)
        self.assertFalse(needed(state, before))
        self.assertTrue(needed(state, after))
        self.assertFalse(needed(state, after, mode='review'))
        self.assertFalse(needed(state, after, manual=True))
        state['reports']['2026-12-08'] = dict(status='draft')
        self.assertTrue(needed(state, after))
        for status in ('review', 'revision_pending', 'approved', 'published', 'expired'):
            state['reports']['2026-12-08']['status'] = status
            self.assertFalse(needed(state, after))

    def test_generation_cannot_publish_saved_approval_or_process_feedback(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'state.json'
            approved = deepcopy(self.report)
            approved.update(status='approved', approval=dict(user_id=11, chat_id=-200,
                revision=1, sha256=rb.digest(approved['parts'])))
            path.write_text(json.dumps(dict(version=1, offset=0, started=True,
                reports={'2026-12-08': approved})))
            tg = Mock()
            store = rb.Store(path)
            bot = rb.Review(store, tg, 11, -200, -300, bot_username='ReviewBot')
            before = deepcopy(store.data)
            bot.advance('2026-12-07', draft_only=True)
            tg.call.assert_not_called()
            self.assertEqual(store.data, before)

    def test_generation_resumes_saved_forecast_without_fetching(self):
        store = Mock(data=dict(started=True, reports={'2026-12-08': self.report}, version=1, offset=0))
        bot = rb.Review(store, Mock(), 11, -200, -300, bot_username='ReviewBot')
        bot.forecast = Mock(side_effect=AssertionError('must not fetch'))
        bot.generate_next_day('2026-12-08')
        bot.forecast.assert_not_called()

    def test_exact_paste_delivers_new_draft_and_requires_new_approval(self):
        with tempfile.TemporaryDirectory() as temp, patch('review_bot.time.sleep'):
            path = Path(temp) / 'state.json'
            path.write_text(json.dumps(dict(version=1, offset=0, started=True,
                reports={'2026-12-08': self.report})))
            store = rb.Store(path)
            tg = Mock()
            tg.call.side_effect = lambda *a, **kw: {'message_id': 100 + tg.call.call_count}
            bot = rb.Review(store, tg, 11, -200, -300, bot_username='ReviewBot')
            paste = ORIGINAL.replace('chest height', 'shoulder height')
            message = dict(update_id=20, message={'from': {'id': 11},
                'chat': {'id': -200, 'type': 'supergroup'}, 'text': paste + '\nchange',
                'reply_to_message': {'message_id': 10}})
            self.assertEqual(bot.process(message, '2026-12-07'), 'revision_pending')
            bot.advance('2026-12-07')
            report = bot.s['reports']['2026-12-08']
            self.assertEqual(report['parts'], [paste])
            self.assertEqual(report['revision'], 2)
            self.assertEqual(report['status'], 'review')
            self.assertNotIn('approval', report)
            self.assertTrue(all(call.kwargs['chat_id'] == -200 for call in tg.call.call_args_list))
            message['message'].update(text='correct', reply_to_message={'message_id': 11})
            self.assertEqual(bot.process(message, '2026-12-07'), 'ignored_stale_prompt')

    def test_ai_recognized_paste_retry_still_inserts_user_text_exactly(self):
        text = 'Waves will be choppy all morning.'
        response = json.dumps(dict(start='P0L15', end='P0L15', excerpt=text))
        with patch('review_bot.gemini_request', side_effect=[response,
                'REJECT: reconsider the selected line.', response, 'OK']):
            result = rb.scoped_revision(self.report, text + '\nchange')
        self.assertEqual(result, [ORIGINAL.replace('- Conditions may become windy later in the day.', text)])

    def test_explicit_review_mode_never_generates_and_generation_never_polls(self):
        for mode in ('review', 'generation'):
            store = Mock(data={'started': True, 'reports': {}})
            bot = Mock()
            bot.poll.return_value = set()
            bot.tg.call.return_value = {'url': ''}
            settings = {'TELEGRAM_BOT_TOKEN': 'fake', 'LEO_TELEGRAM_USER_ID': 1,
                        'LEO_TELEGRAM_CHAT_ID': 1, 'TELEGRAM_CHANNEL_ID': -2}
            with patch('sys.argv', ['review_bot.py', '--run', '--persist-git', '--mode', mode]), \
                 patch.dict('os.environ', {'SURF_REVIEW_TRANSPORT': 'poll', 'OWNER_TELEGRAM_USER_ID': ''}), \
                 patch.object(rb, 'Store', return_value=store), patch.object(rb, 'Telegram'), \
                 patch.object(rb, 'Review', return_value=bot), \
                 patch.object(rb, 'setting', side_effect=lambda name, **kw: settings[name]), \
                 patch.object(rb, 'show_status'), patch.object(rb, 'datetime', wraps=datetime) as clock:
                clock.now.return_value = datetime(2026, 12, 7, 3, 7, tzinfo=rb.BALI)
                rb.main()
            if mode == 'review':
                bot.generate_next_day.assert_not_called()
                bot.poll.assert_called_once()
            else:
                bot.generate_next_day.assert_called_once_with('2026-12-08')
                bot.poll.assert_not_called()
                bot.advance.assert_called_once_with('2026-12-07', draft_only=True)

    def test_workflow_preserves_lock_gate_and_defers_completion(self):
        root = Path(__file__).resolve().parents[1]
        workflow = (root / '.github/workflows/surf-review.yml').read_text()
        self.assertIn('group: surf-review-state', workflow)
        self.assertIn('--mode review --defer-complete', workflow)
        self.assertIn('--mode generation', workflow)
        self.assertIn("if: steps.generation.outputs.needed == 'true'", workflow)
        self.assertLess(workflow.index('python test_gate.py'), workflow.index('ref: review-state'))
        self.assertLess(workflow.index('--mode generation'), workflow.index('Confirm durable workflow completion'))
        self.assertNotIn('surf-mcp', (root / 'requirements-review.txt').read_text())
