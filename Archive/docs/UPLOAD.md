# Approval buttons: how to upload

Built against `main` at commit 9a91464 ("Delete tests/test_surfline.py").
Tests: 327 Python (23 new), 40 Worker (4 new), all passing.

## 1. Upload to GitHub (`main`), same paths

| File | What changed |
|---|---|
| `review_bot.py` | Buttons on approval and failure messages; tap handling; next chat message taken as the change |
| `webhook_setup.py` | Telegram now also sends button taps (`callback_query`) |
| `cloudflare/worker.mjs` | Accepts taps from the 2 reviewers, answers them instantly, marks the choice, wakes GitHub |
| `cloudflare/worker.test.mjs` | Worker tests for taps |
| `tests/test_approval_buttons.py` | New tests for the button flow |
| `tests/test_review_bot.py`, `tests/test_webhook.py` | One line each: expected update types |

`changes.diff` is the same change as one diff, for reading only.

Wait for **Phase 2 rules tests** to go green before the next report run.

## 2. Redeploy the Cloudflare Worker

Paste the new `cloudflare/worker.mjs` into the Worker and deploy it, the same way you did before.
Do not deploy from `cloudflare/wrangler.jsonc` until its old repo name is fixed.

## 3. Re-register the webhook (once)

Run the **configure-webhook** workflow with action `enable`. Until you do, Telegram does not send
button taps; typed replies keep working, and the run log says
"Approval buttons are not reaching the bot yet".

## What Leo sees

- Approval message: ⚪ Change the report / ⚪ Remember the change for future reports / ⚪ Send report to HSC channel.
  The tapped one turns 🔘.
- Change or Remember: the bot asks for the change. The next ordinary chat message from Leo or the
  owner is used. No reply or "change" word is needed. Commands such as `/status` are not taken as the change.
- Send: the bot asks "Publish the … report to the HSC channel?" with Yes / No. Only Yes publishes.
- Failure message: Try again / Cancel my change (no Try again once tries run out).
- Typed replies (`correct`, `… change`, `retry`, `cancel change`) still work.
- Buttons on an older message do nothing; the bot says so in the chat.
