# Release 5.1 — install on top of Release 5

## Installation
Upload the CONTENTS of UPLOAD_TO_REPO_ROOT to main, keeping the tests folder and replacing
matching files. Keep other files. Wait for both CI jobs to pass on the final commit.
There are NO workflow YAML changes and NO Cloudflare changes in this release.
No secret changes, state resets or live manual generation are needed.
The next newly built report uses the new formatting. Existing saved reports are not
silently rewritten. A manual resend rebuild still uses its saved data; it cannot recover
missing energy by making another live request.

## Changes
- Telegram times use `6 - 8 am`. Across noon, `11 am - 2 pm` avoids ambiguity.
  Non-zero minutes remain, e.g. `6:30 - 8 am`. Newlines are preserved.
- Batu Bolong has one INTERMEDIATE-ADVANCED section. Shared windows appear once;
  any extra advanced-only hours remain labelled Advanced only. The 1000 kJ restriction
  is preserved; intermediate and advanced are not always equivalent.
- December–March reports include General guidance:
  - During this season, from 11am onwards, wind usually makes the waves choppier and less consistent. Surfing is still possible, but catching waves and paddling out can be harder. Before 11am, waves are usually smoother.
- When saved data includes tide at least 1.5 m after rounding and energy below 400 kJ,
  guidance adds a second bullet:
  - Other high-tide times may still work, but waves can be slow or flat when energy is low. These times are not included in the recommended windows.
  This does not add those hours to qualifying windows. Seasonal guidance is local
  experience supplied by the reviewer, not a measured daily wind forecast.
- Primary tide requests now ask for M, with no added request. Measurement units are
  validated; the adapter converts into the pinned parser's height_ft representation.
  Rules convert to metres and use the UNCHANGED rounded 1.5 m boundary, not 1.6 m.
  Half-up rounding means 1.45 m rounds to 1.5 m; 1.44 m rounds to 1.4 m.
- Future endpoint failures save HTTP status and attempt count. Where available, the
  approval data notes include the failed HTTP status. No raw response or credentials
  are saved in these diagnostics.

## Why energy was unavailable for 10 December
Inspected the saved review-state state.json and fetch-attempt.json on 9 December.
All 24 target-date hourly energy fields were null. Seven other endpoint captures were
saved around 03:08 Bali time on 9 December. The energy endpoint consumed both allowed
attempts. Its saved primary-to-minimal alias proves the primary returned HTTP 403:
the code creates that alias only on a primary 403. The fallback also failed and there
is no successful cached energy payload. The older checkpoint did NOT store the exact
fallback HTTP status/body, so that detail cannot be recovered from these saved files.
This is a fetch failure, not a proven energy-parsing bug. Nine total requests were used.
Surfline's underlying reason for the refusal is unknown. The update improves diagnosis;
it cannot guarantee Surfline will supply energy or recover the missing historical data.
No energy is fabricated or substituted with the separate swell-power field.

## Request limits — unchanged
Protected production generation permits at most two HTTP attempts per endpoint/spot
per target-date cycle, within 30 minutes of cycle start. Eight used endpoints means at
most 16 attempts, normally eight when all succeed. Attempts are at least three seconds
apart. A primary 403 may use the single minimal fallback immediately; it counts as the
second attempt. Other retry waits normally start at five minutes. 429 honors Retry-After
and pauses requests globally; 401/403 impose a 30-minute cooldown (apart from the one
allowed minimal fallback). A closed/exhausted cycle cannot be reset by rerunning it.
Review/edit/resend paths reuse saved forecasts. These are application limits, NOT a
published or guaranteed Surfline quota. Separate legacy diagnostic tools may have
separate request behavior, so do not run them to bypass production limits.

## Verification and limits
295 Python tests passed locally on Python 3.10; 35 Worker tests passed on Node 24.
GitHub uses Python 3.12 and must pass after upload. Tests cover exact time ranges,
season boundaries, missing-data rendering, combined levels with advanced-only hours,
the unchanged tide threshold, metric request conversion, sanitized failure metadata,
and all prior Release 5 regressions. Surfline metre-response handling is tested with
mocked responses and the existing unit-normalization path, not a new live request.
No Telegram messages, Surfline/LLM requests, remote pushes or deployment were performed.

Parser inspected: https://github.com/j-suchon/surf-mcp/blob/c2366b306b67fda4b92835f6a5afc35e60fa95b1/surf_mcp/surfline_client.py
Saved evidence: https://github.com/gracuamole/graceloveyou/blob/review-state/fetch-attempt.json
