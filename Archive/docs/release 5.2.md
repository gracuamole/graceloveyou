# Release 5.2 — install on top of Release 5.1

## Install
1. Extract the ZIP. Upload the CONTENTS of UPLOAD_TO_REPO_ROOT to main, preserving
   the tests and cloudflare subfolders and replacing matching files. Keep all other files.
2. Wait for both Phase 2 rules tests jobs to pass on the final main commit.
3. Replace the existing Cloudflare Worker editor code with the included cloudflare/worker.mjs
   and deploy. worker.test.mjs belongs in GitHub only, not the Cloudflare editor.
4. Keep current secrets, bindings, schedules and state. No GitHub workflow YAML changes
   are needed or omitted from this release. Do not reset fetch-attempt.json/state.json.

## Request protection
Each endpoint/spot may make at most FIVE HTTP attempts per forecast-date cycle within
30 minutes of the cycle start. Successful feeds use cache rather than spending all five
attempts. Eight endpoints means a maximum of 40 attempts, normally eight when all succeed.
These are bot limits, not a guaranteed Surfline quota or a promise that Surfline will respond.

The original immediate primary-403/minimal fallback remains; both consume attempts.
Subsequent 403 failures now wait at least five minutes rather than exhausting the entire
30-minute window through a 30-minute cooldown. Transient failures also wait at least five
minutes. HTTP 429 respects Retry-After and pauses requests globally; HTTP 401 retains its
30-minute cooldown. Counts survive restarts and workflows. HTTP starts remain at least
three seconds apart. Server waits, GitHub delays or the deadline may permit fewer than five
attempts. There is no automatic reset of closed or expired cycles.

Cloudflare recovery wakeup backoff now caps at five minutes (previously fifteen), following
its existing initial one-, two- and four-minute backoff. This gives remaining forecast
attempts a chance to run within the window. Recovery uses the existing serialized workflow;
it does not permit parallel writers or bypass the tested-commit gate. Persistent failures
can therefore trigger recovery workflows more often than previously.

## Tide logic
The rounded high-tide boundary is now 1.6 m:
- Above 0.2 m and below 1.6 m: 60–400 kJ inclusive qualifies under the existing exception,
  subject to the other surf rules.
- At 1.6 m or above: at least 400 kJ is required.
- Tide still rounds half up to one decimal: 1.54 → 1.5; 1.55 → 1.6.
- Other rules, including advanced-only at 1000 kJ, remain unchanged.

The rule code, AI guidance, new /why snapshots and high-tide General guidance note all use
1.6 m. Historical saved /why reasoning remains historical and is not rewritten.

## Metre requests
The primary tide API request already asks for units[tideHeight]=M in Release 5.1; that code
is included unchanged. The adapter validates returned units and supplies feet to the pinned
surf-mcp parser, whose schema is height_ft. Recommendation logic converts to metres before
rounding. Seeing height_ft in state.json does NOT mean the primary request used feet.
Check forecast.endpoint_captures.tides.request.params['units[tideHeight]'] on a NEW fetch:
it should be M. The existing minimal fallback uses its minimal parameters and validates
whatever units the server returns. Unit conversion tests pass; no live Surfline test was run.

## Existing reports
This update does not reopen an already closed fetch cycle or recover missing historical
energy. New daily fetches use the larger budget. Manual resend rebuilds the saved forecast
with the new threshold and reapplies saved feedback; it does not fetch energy again.
Every revised draft still requires fresh approval. No production state was changed here.
All earlier Release 5/5.1 formatting, seasonal notes, exact pasted edits, AI budgets and
fast receipt behavior are retained. Cancellation behavior is unchanged in this release.

## Verification
298 Python tests passed locally on Python 3.10, and 36 Worker tests on Node 24.
GitHub uses Python 3.12; require both CI jobs to pass after upload.
Tests cover five-attempt exhaustion across restarts, fifth-attempt success, the hard
30-minute deadline, closed-cycle protection, continued rate-limit handling, metre
requests/conversion, rounded 1.6 m boundaries, changed fixture windows and recovery backoff.
No live Telegram, Surfline or LLM calls, remote pushes or deployments were made.
