# Release 5 — separate generation and review, ten retries, exact pasted edits

Based on GitHub main `180d1c5f316f9257e3f8eac520ef20d853ee3748`, downloaded and checked
on 7 December 2026. This update preserves the existing tide/energy rules, checker context,
checkpoint diagnostics, request protection, stored reasoning, memory, group authorization,
manual resend/move options, Release 4 exact-commit test gate and fast Cloudflare receipt.
It does not implement the later Open-Meteo release or change surf recommendations.

## 1. Separate processing paths

The existing workflow and shared `surf-review-state` concurrency lock remain. There are
separate review and generation steps in that workflow; no competing state writers.

- **review:** handles replies, saved-data previews, edits and approved publication.
  Installs only the existing pinned `requests` dependency. Does not fetch Surfline data.
- **generation:** creates/finishes next-day drafts. Installs the full forecast dependencies
  only when generation work is needed. Does not consume Telegram replies or publish.
- **auto:** reviews queued work first, then checks whether daily generation is needed.
  This remains the default for manual runs, the daily schedule and recovery cron.

Cloudflare dispatches incoming replies with `mode: review`; daily/recovery checks use
`mode: auto`. The morning opening remains **03:07 Bali/Singapore time**. Missing next-day
data is fetched through the existing protected fresh-generation path; an existing draft
resumes its saved forecast rather than refetching it. A draft still awaiting memory
processing or delivery is not treated as completed generation.

Completion is confirmed to the Worker only after all applicable steps succeed. A review-only
run leaves recovery pending when daily generation still needs work. Failed/uncertain sends
still require the existing reconciliation process. The morning auto workflow can process
a valid queued approval in its review step; the generation step itself cannot publish.

## 2. Initial edit attempt plus ten retries

- At most **11 edit attempts** and **22 AI calls** per feedback request; an edit and its
  checker each count as one call. Counters are saved before calls and survive restarts.
- Invalid proposals and checker rejections retry automatically from the original draft,
  with the specific failure reason. No repeated partial changes accumulate.
- API/network/quota failures stop the current run rather than rapidly hammering the API.
  The existing `retry` command resumes within the remaining budget.
- A persisted older four-call budget is carried forward conservatively as two attempts;
  upgrading does not reset already-consumed attempts. A pending recovery hold still needs
  the normal `retry` command.
- If attempts are exhausted, feedback remains pending and the report is unchanged.
  `cancel change` and a new request continue to work as before.
- More attempts can take longer and use more Gemini quota. The workflow timeout is now
  60 minutes to accommodate the larger bounded budget. No extra provider is enabled.

## 3. Exact pasted edits

Natural-language requests still use the existing line-targeted editor and checker.
You may instead paste an edited whole report or excerpt, with `change` as the final word.

**Whole report:** if it includes the forecast header and the existing report sections,
the code uses the supplied report verbatim after validation. It does not ask the AI to
rewrite it. A copied `DRAFT ... v... (1/1)` delivery label is removed because it is not
part of the report. A pasted header/first chunk alone is not mistaken for a whole report.

**Excerpt:** the AI selects the original line range. The code inserts the user's exact
text, preserving its words, punctuation, internal spaces and line breaks; the checker
checks the selected range against the request. The AI cannot polish the pasted replacement.
Unselected lines remain unchanged. Unheaded edited sentences also have an exact-copy
recognition path; an invented/paraphrased replacement is rejected.

Example reply:

```text
1️⃣ BEGINNER
All day is surfable - Inside break, coach recommended

change
```

If the location of an excerpt is ambiguous, the bot asks you to name the section. For
example, an edited outside-break line alone may match both intermediate and advanced.
Cancel the pending ambiguous change, then give a new request identifying the section.
It will not guess. The AI's range-selection judgment is still subject to the checker;
exact insertion is deterministic, but semantic interpretation is not infallible.

All edits retain date/size/source-validation checks and **require fresh approval**.
The old approval prompt cannot approve the revised draft. Whole-report replacement does
not count as approval and cannot post directly to the channel.

## Installation

See the ZIP's `START_HERE.md`. Required workflow files are deliberately in a visible
`UPLOAD_TO_GITHUB_WORKFLOWS` folder; do not upload that folder name into the repo.
Upload its contents into the existing `.github/workflows` directory.

No new secrets, D1 schema migrations, webhook registration, state resets or schedules
are needed. Keep the fast-receipt `TELEGRAM_BOT_TOKEN` Worker secret already configured.
Deploy only `cloudflare/worker.mjs` in Cloudflare. `worker.test.mjs` is GitHub test code.

## Verification

- All **287 Python tests** passed locally on Python 3.10.
- All **35 Worker tests** passed locally on Node 24.
- Both packaged YAML files passed actionlint 1.7.12 (shellcheck/pyflakes disabled).
- GitHub uses Python 3.12; its final upload commit must pass both CI jobs before enabling
  production. Dependencies and live services have not been tested by making live calls.
- No Telegram messages, Surfline/LLM calls, remote pushes or deployments were performed.

Tests cover retry budgets across restarts, success at attempt 11, exact full/partial
replacements, ambiguous snippets, fresh approval, saved-forecast recovery, generation
boundaries and the no-publication generation path. Existing regression tests remain.

## How to verify after installation

1. Confirm both CI jobs pass on the latest main commit.
2. Send an intended small correction to a current draft. The early Worker receipt should
   remain fast. The workflow's review step should run; forecast dependencies/generation
   should be skipped for the reply-triggered run.
3. Paste an edited section ending in `change`. Compare the revised section and every other
   section with the prior report. Do not send `correct` unless you want publication.
4. The next morning's auto run should generate the next-day draft after 03:07, with the
   normal fresh forecast request. Later replies use the saved data.
5. Failure history and pending feedback retain `edit_attempts` and `ai_calls`. Normal
   successful edits need not use the full budget. Automated tests exercise exhaustion
   without spending real Gemini quota.
