# Install Release 5

This ZIP contains all changed code and tests, the Release 4 test gate for completeness,
and BOTH required workflow files in a visible folder. Keep your other repository files.

## Upload order

1. In GitHub repository Settings → Secrets and variables → Actions → Variables,
   temporarily set SURF_REVIEW_ENABLED to false while uploading. Leave the Cloudflare
   webhook enabled so replies stay queued. Let an already-running production run finish.
2. Extract this ZIP. Upload the CONTENTS of UPLOAD_TO_REPO_ROOT to the root of main,
   preserving its tests, cloudflare and Archive subfolders. Do not upload the container
   folder named UPLOAD_TO_REPO_ROOT itself. Replace matching files.
3. Open GitHub's existing .github/workflows directory on main. Upload BOTH YAML files
   from UPLOAD_TO_GITHUB_WORKFLOWS into that directory, replacing matching files.
   Do not upload the container folder name. These are real executable workflow files.
4. Wait for Phase 2 rules tests on the final main commit: both tests and webhook-tests
   must be green. Intermediate upload commits can be red until all files are present.
5. In the existing Cloudflare Worker editor, replace the code with the complete
   UPLOAD_TO_REPO_ROOT/cloudflare/worker.mjs and deploy. Do this AFTER the workflow
   accepts the new mode input. Do not paste worker.test.mjs into Cloudflare.
6. Restore SURF_REVIEW_ENABLED=true. The existing recovery cron can resume queued work.

No secret changes are needed if the fast receipt is already installed. Keep its existing
Cloudflare TELEGRAM_BOT_TOKEN secret. Do not reset state.json or any D1 tables.

## Manual workflow choices

Leave mode=auto for normal manual runs. Existing resend_published/move_review_chat flags
are preserved; use the appropriate one only when needed. mode=review processes saved
reports without a forecast fetch. mode=generation only creates/finishes a next-day draft
when generation is open; it cannot publish. Do not combine generation with resend/move.

Read UPLOAD_TO_REPO_ROOT/Archive/docs/RELEASE5.md for behavior, tests and limits.
