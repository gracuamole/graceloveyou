"""Single-choice (radio-style) buttons on the approval and failure messages."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from review_bot import Review, SafeError, Store, approval_markup, marked_markup, RADIO_ON, RADIO_OFF

TODAY, TARGET = '2026-10-29', '2026-10-30'


class ButtonTests(unittest.TestCase):
    def setUp(self, chat=42, owner=None):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        path = Path(self.tmp.name) / 'state.json'
        path.write_text(json.dumps(dict(version=1, reports={}, offset=0, started=True)))
        self.store = Store(path)
        self.tg = Mock()
        self.counter = 100

        def call(method, **kwargs):
            if method == 'sendMessage':
                self.counter += 1
                return {'message_id': self.counter}
            return True
        self.tg.call.side_effect = call
        self.llm = Mock(return_value=[TARGET + ' revised report'])
        self.chat = chat
        self.bot = Review(self.store, self.tg, 42, chat, -100, self.llm, owner=owner)
        self.report = dict(date=TARGET, forecast={}, parts=[TARGET + ' surf report', 'part two'],
                           revision=1, status='draft', draft_ids=[], prompt_ids=[])
        self.bot.s['reports'][TARGET] = self.report
        patch('review_bot.time.sleep').start()
        self.addCleanup(patch.stopall)
        self.update_id = 10

    def chat_info(self):
        return {'id': self.chat, 'type': 'private' if self.chat > 0 else 'group'}

    def next_id(self):
        self.update_id += 1
        return self.update_id

    def tap(self, data, message_id=None, user=42, markup=None):
        message_id = self.report['prompt_ids'][-1] if message_id is None else message_id
        return {'update_id': self.next_id(), 'callback_query': {
            'id': 'q' + str(self.update_id), 'from': {'id': user}, 'data': data,
            'message': {'message_id': message_id, 'chat': self.chat_info(),
                        'reply_markup': markup or approval_markup(self.report)}}}

    def say(self, text, user=42, reply_to=None):
        message = {'message_id': 900 + self.update_id, 'text': text, 'chat': self.chat_info(),
                   'from': {'id': user}}
        if reply_to is not None:
            message['reply_to_message'] = {'message_id': reply_to}
        return {'update_id': self.next_id(), 'message': message}

    def sends(self):
        return [c.kwargs for c in self.tg.call.call_args_list if c.args[0] == 'sendMessage']

    def published(self):
        return [s for s in self.sends() if s['chat_id'] == -100]

    def tag(self):
        return f"{TARGET}:{self.report['revision']}"

    def draft(self):
        self.bot.advance(TODAY)
        self.assertEqual(self.report['status'], 'review')


class ApprovalButtonTests(ButtonTests):
    def test_prompt_shows_three_single_choice_buttons_and_typed_instructions(self):
        self.draft()
        prompt = self.sends()[-1]
        labels = [row[0]['text'] for row in prompt['reply_markup']['inline_keyboard']]
        self.assertEqual(labels, [RADIO_OFF + 'Change the report',
                                  RADIO_OFF + 'Remember the change for future reports',
                                  RADIO_OFF + 'Send report to HSC channel'])
        self.assertEqual([row[0]['callback_data'] for row in prompt['reply_markup']['inline_keyboard']],
                         ['chg:' + self.tag(), 'rem:' + self.tag(), 'pub:' + self.tag()])
        self.assertIn('Tap one option below', prompt['text'])
        self.assertIn('3. Send report to HSC channel: write "correct"', prompt['text'])
        self.assertTrue(all(len(b['callback_data'].encode()) <= 64
                            for row in prompt['reply_markup']['inline_keyboard'] for b in row))

    def test_send_button_asks_for_confirmation_then_yes_publishes(self):
        self.draft()
        prompt_id = self.report['prompt_ids'][-1]
        self.assertEqual(self.bot.process(self.tap('pub:' + self.tag()), TODAY), 'publish_confirm_requested')
        self.assertEqual(self.report['status'], 'review')
        self.bot.advance(TODAY)
        confirm = self.sends()[-1]
        self.assertIn('Publish the 30 October 2026 report to the HSC channel?', confirm['text'])
        buttons = [row[0]['callback_data'] for row in confirm['reply_markup']['inline_keyboard']]
        self.assertEqual(buttons, [f'pubyes:{self.tag()}:{prompt_id}', f'pubno:{self.tag()}:{prompt_id}'])
        self.assertFalse(self.published())
        outcome = self.bot.process(self.tap(buttons[0], message_id=self.counter,
                                            markup=confirm['reply_markup']), TODAY)
        self.assertEqual(outcome, 'approved')
        self.assertEqual(self.report['approval']['user_id'], 42)
        self.bot.advance(TODAY)
        self.assertEqual(len(self.published()), 2)
        self.assertEqual(self.report['status'], 'published')

    def test_no_keeps_the_report_waiting(self):
        self.draft()
        prompt_id = self.report['prompt_ids'][-1]
        self.bot.process(self.tap('pub:' + self.tag()), TODAY)
        self.assertEqual(self.bot.process(self.tap(f'pubno:{self.tag()}:{prompt_id}', message_id=555), TODAY),
                         'publish_cancelled')
        self.bot.advance(TODAY)
        self.assertEqual(self.report['status'], 'review')
        self.assertFalse(self.published())
        self.assertIn('Not published', self.sends()[-1]['text'])

    def test_change_button_takes_the_next_plain_chat_message(self):
        self.draft()
        self.assertEqual(self.bot.process(self.tap('chg:' + self.tag()), TODAY), 'change_requested')
        self.bot.drain_outbox()
        self.assertIn('Send your change as a message in this chat', self.sends()[-1]['text'])
        self.assertNotIn('remembered', self.sends()[-1]['text'])
        self.assertEqual(self.bot.process(self.say('make the wind line shorter'), TODAY), 'revision_pending')
        self.assertNotIn('awaiting_change', self.report)
        self.assertEqual(self.report['feedback'], 'make the wind line shorter')
        self.assertIsNone(self.report['feedback_log'][-1]['reply_to_message_id'])
        self.bot.advance(TODAY)
        self.assertEqual(self.llm.call_args.args[1], 'make the wind line shorter')
        self.assertEqual(self.report['revision'], 2)
        self.assertEqual(self.report['status'], 'review')
        # Only one message is taken as the change.
        self.assertEqual(self.bot.process(self.say('thanks'), TODAY), 'ignored_unthreaded')

    def test_remember_button_saves_the_next_message_for_future_reports(self):
        self.draft()
        self.assertEqual(self.bot.process(self.tap('rem:' + self.tag()), TODAY), 'change_requested')
        self.bot.drain_outbox()
        self.assertIn('remembered for future reports', self.sends()[-1]['text'])
        self.assertEqual(self.bot.process(self.say('always list beginner times first'), TODAY),
                         'memory_revision_pending')
        entries = self.bot.s['memory']['entries']
        self.assertEqual([e['text'] for e in entries], ['always list beginner times first'])
        self.assertTrue(entries[0]['active'])

    def test_commands_typed_replies_and_rule_answers_are_not_taken_as_the_change(self):
        self.draft()
        self.bot.process(self.tap('chg:' + self.tag()), TODAY)
        self.assertEqual(self.bot.process(self.say('/status'), TODAY), 'status_requested')
        self.assertEqual(self.bot.process(self.say('change'), TODAY), 'ignored_unthreaded')
        self.assertIn('awaiting_change', self.report)
        # Typing correct on the approval prompt still approves and ends the wait.
        self.assertEqual(self.bot.process(self.say('correct', reply_to=self.report['prompt_ids'][-1]), TODAY),
                         'approved')
        self.assertNotIn('awaiting_change', self.report)

    def test_typed_feedback_still_works_and_ends_the_wait(self):
        self.draft()
        self.bot.process(self.tap('chg:' + self.tag()), TODAY)
        self.assertEqual(self.bot.process(self.say('fix wind change', reply_to=self.report['prompt_ids'][-1]),
                                          TODAY), 'revision_pending')
        self.assertEqual(self.report['feedback'], 'fix wind change')
        self.assertNotIn('awaiting_change', self.report)

    def test_note_through_the_change_button_needs_no_change_word(self):
        self.draft()
        self.bot.process(self.tap('chg:' + self.tag()), TODAY)
        self.assertEqual(self.bot.process(self.say('note: reef is shallow at the left'), TODAY), 'note_pending')
        self.bot.advance(TODAY)
        self.llm.assert_not_called()
        self.assertIn('Reviewer note (not Surfline data): reef is shallow at the left', self.report['parts'][-1])

    def test_publish_tap_is_refused_while_a_change_is_pending(self):
        self.draft()
        self.bot.process(self.say('fix wind change', reply_to=self.report['prompt_ids'][-1]), TODAY)
        self.assertEqual(self.bot.process(self.tap('pub:' + self.tag()), TODAY), 'ignored_not_reviewing')
        self.assertIn("can’t be sent yet", self.bot.s['outbox'][f'button:{self.update_id}']['parts'][0])
        self.assertNotIn('approval', self.report)

    def test_old_buttons_are_ignored_with_a_notice(self):
        self.draft()
        old_prompt, old_tag = self.report['prompt_ids'][-1], self.tag()
        self.bot.process(self.say('fix wind change', reply_to=old_prompt), TODAY)
        self.bot.advance(TODAY)
        self.assertEqual(self.report['revision'], 2)
        for data in ('pub:' + old_tag, 'chg:' + old_tag, f'pubyes:{old_tag}:{old_prompt}'):
            self.assertEqual(self.bot.process(self.tap(data, message_id=old_prompt), TODAY),
                             'ignored_stale_button')
        # The new revision's button on the old message is also refused.
        self.assertEqual(self.bot.process(self.tap('pub:' + self.tag(), message_id=old_prompt), TODAY),
                         'ignored_stale_button')
        self.assertEqual(self.bot.process(self.tap('nonsense'), TODAY), 'ignored_stale_button')
        self.assertNotIn('approval', self.report)
        self.assertIn('older message', self.bot.s['outbox'][f'button:{self.update_id}']['parts'][0])

    def test_expired_report_buttons_do_nothing(self):
        self.draft()
        self.assertEqual(self.bot.process(self.tap('pub:' + self.tag()), TARGET), 'ignored_expired')
        self.assertNotIn('approval', self.report)

    def test_only_reviewers_in_the_review_chat_can_tap(self):
        self.draft()
        self.assertEqual(self.bot.process(self.tap('chg:' + self.tag(), user=999), TODAY), 'ignored_unauthorized')
        update = self.tap('chg:' + self.tag())
        update['callback_query']['message']['chat'] = {'id': 77, 'type': 'private'}
        self.assertEqual(self.bot.process(update, TODAY), 'ignored_unauthorized')
        update = self.tap('chg:' + self.tag())
        update['callback_query']['from']['is_bot'] = True
        self.assertEqual(self.bot.process(update, TODAY), 'ignored_unauthorized')
        self.assertNotIn('awaiting_change', self.report)

    def test_poll_mode_answers_the_tap_and_marks_the_chosen_option(self):
        self.draft()
        self.bot.process(self.tap('rem:' + self.tag()), TODAY)
        calls = {c.args[0]: c.kwargs for c in self.tg.call.call_args_list}
        self.assertEqual(calls['answerCallbackQuery']['text'], 'Got it.')
        labels = [row[0]['text'] for row in calls['editMessageReplyMarkup']['reply_markup']['inline_keyboard']]
        self.assertEqual(labels, [RADIO_OFF + 'Change the report',
                                  RADIO_ON + 'Remember the change for future reports',
                                  RADIO_OFF + 'Send report to HSC channel'])

    def test_webhook_mode_leaves_answering_to_the_worker(self):
        self.draft()
        self.bot.button_ui = False
        self.tg.call.reset_mock()
        self.bot.process(self.tap('chg:' + self.tag()), TODAY)
        self.assertFalse([c for c in self.tg.call.call_args_list
                          if c.args[0] in ('answerCallbackQuery', 'editMessageReplyMarkup')])

    def test_display_failures_never_block_the_choice(self):
        self.draft()
        self.tg.call.side_effect = SafeError('Telegram answerCallbackQuery failed')
        self.assertEqual(self.bot.process(self.tap('chg:' + self.tag()), TODAY), 'change_requested')

    def test_marked_markup_switches_the_selection(self):
        markup = marked_markup(approval_markup(self.report), 'chg:' + self.tag())
        markup = marked_markup(markup, 'pub:' + self.tag())
        self.assertEqual([row[0]['text'][:2] for row in markup['inline_keyboard']],
                         [RADIO_OFF, RADIO_OFF, RADIO_ON])
        self.assertEqual(marked_markup(None, 'x'), {'inline_keyboard': []})


class FailureButtonTests(ButtonTests):
    def fail(self):
        self.draft()
        self.bot.process(self.say('fix location change', reply_to=self.report['prompt_ids'][-1]), TODAY)
        self.llm.side_effect = SafeError('revision failed')
        with self.assertRaises(SafeError):
            self.bot.advance(TODAY)
        self.llm.side_effect = None
        return self.sends()[-1]

    def test_failure_message_offers_try_again_and_cancel(self):
        failure = self.fail()
        self.assertEqual([row[0]['callback_data'] for row in failure['reply_markup']['inline_keyboard']],
                         ['retry:' + self.tag(), 'cancel:' + self.tag()])
        self.assertIn('Tap "Try again"', failure['text'])
        self.assertEqual(self.bot.process(self.tap('retry:' + self.tag(), message_id=self.report['failure_ids'][-1],
                                                   markup=failure['reply_markup']), TODAY), 'revision_retry')
        self.bot.advance(TODAY)
        self.assertEqual(self.report['revision'], 2)
        self.assertEqual(self.report['status'], 'review')

    def test_cancel_button_restores_the_report_and_change_button_starts_again(self):
        failure = self.fail()
        self.assertEqual(self.bot.process(self.tap('cancel:' + self.tag(), message_id=self.report['failure_ids'][-1],
                                                   markup=failure['reply_markup']), TODAY), 'revision_cancelled')
        self.bot.advance(TODAY)
        self.assertEqual(self.report['status'], 'review')
        self.assertEqual(self.bot.process(self.tap('pub:' + self.tag()), TODAY), 'ignored_not_reviewing')
        self.assertEqual(self.bot.process(self.tap('chg:' + self.tag()), TODAY), 'change_requested')
        self.assertEqual(self.bot.process(self.say('new location wording'), TODAY), 'revision_pending')
        self.bot.advance(TODAY)
        self.assertEqual(self.report['revision'], 2)

    def test_failure_buttons_from_the_prompt_are_refused(self):
        self.fail()
        self.assertEqual(self.bot.process(self.tap('retry:' + self.tag()), TODAY), 'ignored_stale_button')

    def test_no_try_again_button_when_no_tries_are_left(self):
        self.draft()
        self.report.update(status='revision_pending', feedback='x change', revision_failed=True,
                           recovery_hold=True, failure_retry=False, failure_text='No tries left.')
        self.bot.advance(TODAY)
        failure = self.sends()[-1]
        self.assertEqual([row[0]['callback_data'] for row in failure['reply_markup']['inline_keyboard']],
                         ['cancel:' + self.tag()])


class GroupButtonTests(ButtonTests):
    def setUp(self):
        super().setUp(chat=-200, owner=7)

    def test_owner_taps_change_and_either_reviewer_sends_it(self):
        self.draft()
        self.assertEqual(self.bot.process(self.tap('chg:' + self.tag(), user=7), TODAY), 'change_requested')
        self.assertEqual(self.report['awaiting_change']['user_id'], 7)
        self.assertEqual(self.bot.process(self.say('shorten the cautions', user=42), TODAY), 'revision_pending')
        self.assertEqual(self.report['pending_feedback'][-1]['user_id'], 42)

    def test_owner_can_confirm_publication(self):
        self.draft()
        prompt_id = self.report['prompt_ids'][-1]
        self.bot.process(self.tap('pub:' + self.tag(), user=7), TODAY)
        self.assertEqual(self.bot.process(self.tap(f'pubyes:{self.tag()}:{prompt_id}', user=42,
                                                   message_id=999), TODAY), 'approved')

    def test_group_members_who_are_not_reviewers_cannot_tap(self):
        self.draft()
        self.assertEqual(self.bot.process(self.tap('pub:' + self.tag(), user=555), TODAY), 'ignored_unauthorized')


if __name__ == '__main__':
    unittest.main()
