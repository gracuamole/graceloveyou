# Release 4 follow-up: fast feedback receipt

## Why it was slow

The existing acknowledgement is produced by Python only after GitHub runner startup,
the release test gate, dependency installation, state checkout and reply validation.
The Worker already receives the Telegram reply immediately, but previously only saved
it and dispatched GitHub.

## What changes

After authenticating the reviewer and saving a new update durably, the Worker attempts
one Telegram receipt independently of GitHub dispatch:

> I received your feedback. It’s queued for checking before I ask the AI to update the report.

The existing Python message still confirms acceptance and the start of processing:

> I received your feedback. I’m asking the AI to update the report.

These are at most two progress notices per update, excluding the revised draft or
existing failure/recovery messages. The first notice does not mean the AI has received
the request, that the target is current, or that a change was accepted. GitHub still
checks the saved report/version and applies all existing approval and editing rules.
An old-target reply can receive the queue receipt and then be ignored under those rules.

Receipts apply to authorized replies to this bot ending in lowercase `change` (with
feedback before it), and whole-message case-insensitive `retry`. No new receipt is sent
for approval, cancel, status, a bare `change`, unthreaded feedback, or `note:` commands.
No new acceptance, publishing, memory or surf rules are introduced.

The durable inbox insert prevents duplicate receipt attempts for Telegram redeliveries.
Sending has a five-second timeout and is not retried after an uncertain result. Failure
to send the receipt does not lose the saved reply or prevent GitHub dispatch. The old
Python acknowledgement remains available when processing starts. A Worker crash between
saving and sending can likewise omit this best-effort notice; the saved work is preserved.
Receipts should normally arrive within seconds, but Telegram/network delays cannot be
guaranteed. This change does not speed up Gemini itself or GitHub startup.

## Files and installation

The ZIP has these exact paths:

- `cloudflare/worker.mjs`: updated Worker code.
- `cloudflare/worker.test.mjs`: existing tests plus nine receipt tests.
- `FAST_FEEDBACK_RECEIPT.md`: these instructions.

1. Upload both Worker files to the repository's existing `cloudflare` folder on `main`,
   replacing the files with those names. The documentation can go in `Archive/docs`.
2. Wait for the new commit's **Phase 2 rules tests** to pass both jobs.
3. In Cloudflare, open the existing `graceloveyou-surf-review` Worker. Add the existing
   bot's token as a **secret** named `TELEGRAM_BOT_TOKEN` in the Worker settings. Use the
   same value already used by GitHub; do not put it in source code or the ZIP. A GitHub
   secret is not automatically available to Cloudflare.
4. Replace the Worker editor's code with the complete `cloudflare/worker.mjs` from this
   ZIP, and deploy. Keep all current bindings and settings.
5. Reply to the current report or approval prompt with an intended small correction,
   ending in `change`. You should get the queue receipt before the GitHub run reaches
   its bot-processing step, followed by the existing acceptance notice and revised draft.
   Fresh approval is still required to publish.

This is a Worker-only follow-up to installed Release 4. **No GitHub workflow file changes
are needed**, and none are omitted from this patch. Keep both installed Release 4 YAML
files. There is no D1 schema migration, webhook re-registration, state reset, new service,
or change to the daily schedule. Without the Worker bot-token secret, behavior falls back
to the original delayed acknowledgement.

## Verification

- Node 24: all 35 Worker tests passed locally.
- Python 3.10: all 270 Python tests passed locally; GitHub uses Python 3.12.
- Tests mock all outbound calls. No live Telegram messages, deployment or remote push
  were performed during development.
- Tests cover persistence before sending, dispatch not blocking receipts, deduplication,
  both reviewers, authentication, reply routing, failed sends, sanitized logging and
  missing-secret compatibility.

Telegram receipt API: https://core.telegram.org/bots/api#sendmessage
