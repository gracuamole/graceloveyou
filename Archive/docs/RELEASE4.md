# Release 4

Release 4 builds on deployed main commit cb31b8b9d2a5d1ca850a0744d03005a12778bc09. That version includes the 1.5 m tide rule, checker context, checkpoint diagnostics and the earlier feedback recovery fixes.

## What changes

Full Python and Worker tests run on code pushes, pull requests and manual test runs. Python CI installs the same pinned requirements as production and caches the downloads.

Report generation and Telegram reply workflows verify that the exact checked-out commit on main has a successful Phase 2 rules tests run. The gate identifies the workflow by its file and numeric workflow ID and checks the complete run, including its latest attempt. It does not match display names or accept pull-request, fork or review-state results. A newer failed run supersedes an older success.

The gate waits up to five minutes for missing or running tests. It then stops with instructions if verification is still unavailable. A failed test run stops immediately. The pending Telegram inbox remains available for a later run. Production still performs reviewer, state, approval and duplicate-delivery checks.

The gate uses the workflow's built-in GitHub token with Actions read permission. The Cloudflare token requires no change.

## Install

1. Extract all five files in this ZIP and upload them to main in a single commit, preserving the .github/workflows and tests folders.
2. On macOS, press Command–Shift–period to show the hidden .github folder.
3. Wait for Phase 2 rules tests on that upload commit to finish successfully. Both jobs must pass.
4. Open the next report/reply run and check Verify this commit passed full tests. It should identify the exact commit and test run. The production workflow no longer has a full unittest step.
5. If tests failed or are missing, run Phase 2 rules tests on main and resolve failures before retrying production. Use a new production run after changing code.

No secret, Worker deployment or state reset is part of this installation. Uploading all five files together avoids a production workflow referring to a missing gate script.

## Optional daily environment test

Set the GitHub repository variable SURF_DAILY_TESTS to true to enable a separate daily test at 5:43 AM Bali/Singapore time. It is off by default. These tests run independently of delivery and use no Telegram or Surfline calls. A failure is visible in Actions and your configured GitHub notifications. The daily run does not qualify a commit for production; push/manual test runs supply that evidence.

This checks the test environment at execution time. Third-party service availability and dependency installation can still fail during production.

## Verification

Local Python tests passed using Python 3.10. GitHub workflows use Python 3.12 and Node 24. GitHub execution and dependency installation must be verified after upload. Tests cover exact commit/workflow/repository/branch matching, reruns, failed results, waiting, missing results, token-safe errors and workflow ordering.

This release is the workflow-speed/test-gate stage. Releases 5 and 6 remain pending.

GitHub API references:
- https://docs.github.com/en/rest/actions/workflows#get-a-workflow
- https://docs.github.com/en/rest/actions/workflow-runs#list-workflow-runs-for-a-workflow
