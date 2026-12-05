"""Read-only gate for the exact production commit's completed test workflow."""
import json
import os
import re
import subprocess
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

WORKFLOW = '.github/workflows/phase2-tests.yml'


class GateError(RuntimeError):
    pass


def get_json(path, repository, token):
    request = Request('https://api.github.com/repos/' + repository + path, headers={
        'Authorization': 'Bearer ' + token,
        'Accept': 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28',
    })
    try:
        with urlopen(request, timeout=20) as response:
            return json.load(response)
    except HTTPError as error:
        raise GateError(f'GitHub test verification returned HTTP {error.code}. Check Actions read permission.') from None
    except (URLError, TimeoutError, ValueError):
        raise GateError('GitHub test verification is unavailable. Retry this workflow later.') from None


def check_run(run, workflow_id, sha, repository):
    return (run.get('workflow_id') == workflow_id
            and run.get('path') == WORKFLOW
            and run.get('head_sha') == sha
            and run.get('head_branch') == 'main'
            and run.get('event') in ('push', 'workflow_dispatch')
            and (run.get('head_repository') or {}).get('full_name') == repository)


def require_tested_commit(get, sha, repository, timeout=300, clock=time.monotonic, sleep=time.sleep):
    workflow = get('/actions/workflows/phase2-tests.yml')
    if workflow.get('path') != WORKFLOW or workflow.get('state') != 'active':
        raise GateError('The required test workflow is missing or disabled.')
    workflow_id = workflow['id']
    query = urlencode({'head_sha': sha, 'branch': 'main', 'per_page': 100})
    deadline = clock() + timeout
    while True:
        runs = get(f'/actions/workflows/{workflow_id}/runs?{query}').get('workflow_runs', [])
        eligible = [r for r in runs if check_run(r, workflow_id, sha, repository)]
        if eligible:
            # An older successful run must not hide a newer failed or pending run.
            latest = max(eligible, key=lambda r: r['id'])
            run = get(f"/actions/runs/{latest['id']}")
            if not check_run(run, workflow_id, sha, repository):
                raise GateError('The test result does not match this production commit.')
            if run.get('status') == 'completed':
                if run.get('conclusion') != 'success':
                    raise GateError('Tests for this commit did not pass. Open Phase 2 rules tests, fix or rerun them, then retry.')
                print(f"Verified tests for commit {sha}; run {run['id']}, attempt {run.get('run_attempt', 1)}.")
                return run['id']
        if clock() >= deadline:
            raise GateError('Tests for this commit are missing or still running. Run Phase 2 rules tests on main, then retry.')
        print('Waiting for tests on this exact commit.', flush=True)
        sleep(min(15, max(0, deadline - clock())))


def main():
    sha = os.environ.get('GITHUB_SHA', '')
    repo = os.environ.get('GITHUB_REPOSITORY', '')
    token = os.environ.get('GH_TOKEN', '')
    if (os.environ.get('GITHUB_REF') != 'refs/heads/main'
            or not re.fullmatch(r'[a-f0-9]{40}', sha)
            or not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo)
            or not token):
        raise GateError('Run production from main with a GitHub token that can read Actions.')
    head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip()
    if head != sha:
        raise GateError('The checked-out code differs from the workflow commit.')
    require_tested_commit(lambda path: get_json(path, repo, token), sha, repo)


if __name__ == '__main__':
    try:
        main()
    except GateError as error:
        print(str(error), flush=True)
        raise SystemExit(1)
