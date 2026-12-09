"""Durable request budgets and exact-request response cache. No credentials stored."""
from contextlib import contextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
from urllib.parse import urlparse, parse_qsl

from run_log import log_event

WINDOW = 30 * 60
MAX_ENDPOINT_ATTEMPTS = 5
RETRY_DELAY = 5 * 60
ENDPOINTS = {'conditions', 'rating', 'surf', 'swells', 'wind', 'tides', 'energy', 'weather'}
PARAMS = {'spotId', 'days', 'intervalHours', 'cacheEnabled', 'units', 'units[waveHeight]', 'units[swellHeight]', 'units[windSpeed]', 'units[tideHeight]', 'units[temperature]'}


class FetchDeferred(RuntimeError):
    """A bounded retry is pending; the worker will wake another run."""


class CheckpointFailed(RuntimeError):
    """Stop all requests when durable persistence is unavailable."""



def checkpoint_error(error):
    """Classify stderr using fixed phrases; never return commands, URLs or raw stderr."""
    if isinstance(error, subprocess.CalledProcessError):
        raw = error.stderr or b''
        text = raw.decode('utf-8', errors='replace') if isinstance(raw, bytes) else str(raw)
        text = text.lower()
        categories = (
            (('non-fast-forward', 'fetch first'), 'remote branch changed; push rejected'),
            (('authentication failed', 'could not read username', 'invalid username or token'), 'Git authentication failed'),
            (('permission denied', 'write access to repository not granted', 'http 403', 'error: 403'), 'Git access denied'),
            (('could not resolve host', 'temporary failure in name resolution'), 'Git host could not be resolved'),
            (('timed out', 'connection reset', 'failed to connect'), 'Git network connection failed'),
            (('remote: internal server error', 'error: 500', 'error: 502', 'error: 503'), 'Git remote service failed'),
            (('index.lock', 'another git process'), 'Git index is locked'),
            (('unable to auto-detect email address', 'author identity unknown'), 'Git commit author is missing'),
        )
        for patterns, description in categories:
            if any(pattern in text for pattern in patterns):
                return description + f' (exit {error.returncode})'
        return f'Git command failed (exit {error.returncode}); raw output omitted'
    if isinstance(error, OSError):
        return {
            errno.ENOSPC: 'disk space exhausted',
            errno.EACCES: 'filesystem permission denied',
            errno.EPERM: 'filesystem operation denied',
            errno.ENOENT: 'required file, directory or executable missing',
            errno.EROFS: 'filesystem is read-only',
        }.get(error.errno, 'filesystem operation failed')
    return 'unexpected checkpoint error; raw output omitted'


def request_spec(url, params=None):
    parsed = urlparse(url)
    endpoint = parsed.path.rsplit('/', 1)[-1]
    query = dict(parse_qsl(parsed.query))
    if params:
        query.update({k: str(v) for k, v in params.items()})
    if endpoint not in ENDPOINTS or set(query) - PARAMS:
        raise ValueError('Unrecognised forecast request shape')
    return {'endpoint': endpoint, 'params': dict(sorted(query.items()))}


def request_key(spec):
    return hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()


def retry_after(value, now):
    try:
        return max(0, float(value))
    except (ValueError, TypeError):
        try:
            return max(0, parsedate_to_datetime(value).timestamp() - now)
        except (ValueError, TypeError, OverflowError):
            return 0


class Attempts:
    def __init__(self, path, target, persist=False, clock=time.time, sleep=time.sleep):
        self.path, self.target, self.persist = Path(path), target, persist
        self.clock, self.sleep = clock, sleep
        self.data = None
        self.used = {}
        self.missing = set()

    @contextmanager
    def locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.with_suffix('.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            now = self.clock()
            if self.path.exists():
                self.data = json.loads(self.path.read_text())
                if self.data.get('version') != 1 or not isinstance(self.data.get('cycles'), dict):
                    raise CheckpointFailed('Invalid fetch state; refusing to reset request budgets')
            else:
                self.data = {'version': 1, 'cycles': {}, 'cooldowns': {}, 'last_request': 0}
            self.data['cycles'] = {k: v for k, v in self.data['cycles'].items()
                                   if v['started'] >= now - 7 * 86400 or k == self.target}
            for k, cycle in self.data['cycles'].items():
                if k != self.target:
                    cycle['responses'] = {}  # Only the active daily cycle can reuse payloads.
            self.data['cooldowns'] = {k: v for k, v in self.data['cooldowns'].items()
                                      if v['until'] > now}
            self.cycle = self.data['cycles'].setdefault(self.target, {
                'started': now, 'counts': {}, 'responses': {}, 'requests': {}, 'failed': {}, 'closed': False})
            try:
                yield self
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    def save(self):
        # Reuse the fsync/atomic-write primitive without an import cycle at module load.
        from review_bot import atomic_state_write
        step = 'file_write'
        try:
            atomic_state_write(self.path, self.data)
            if self.persist:
                root = str(self.path.parent)
                step = 'git_add'
                subprocess.run(['git', '-C', root, 'add', self.path.name], check=True, capture_output=True)
                step = 'git_diff'
                diff = subprocess.run(['git', '-C', root, 'diff', '--cached', '--quiet', '--', self.path.name],
                                      capture_output=True)
                if diff.returncode not in (0, 1):
                    raise subprocess.CalledProcessError(diff.returncode, 'git diff', stderr=diff.stderr)
                if diff.returncode:
                    step = 'git_commit'
                    subprocess.run(['git', '-C', root, 'commit', '-m', 'Checkpoint forecast requests',
                                    '--', self.path.name], check=True, capture_output=True)
                # Also confirms a previous local commit was pushed before another request.
                step = 'git_push'
                subprocess.run(['git', '-C', root, 'push', 'origin', 'HEAD:review-state'],
                               check=True, capture_output=True)
        except Exception as error:
            detail = checkpoint_error(error)
            # Actions logs survive even when the failing filesystem/Git operation prevents a state save.
            try:
                print(json.dumps({'event': 'forecast_checkpoint_failure', 'step': step,
                                  'error': detail}), flush=True)
            except OSError:
                pass  # Keep the original failure available to the caller.
            raise CheckpointFailed(f'Forecast checkpoint failed at {step}: {detail}; '
                                   'requests stopped to preserve request limits.') from None

    def family(self, spec):
        return spec['params'].get('spotId', '') + ':' + spec['endpoint']

    def cached(self, spec):
        entry = self.cycle['responses'].get(request_key(spec))
        if entry and 0 <= self.clock() - entry['captured'] <= WINDOW:
            self.used[request_key(spec)] = entry
            log_event('surfline_endpoint', endpoint=spec['endpoint'], cache='hit',
                      snapshot_age_minutes=(self.clock() - entry['captured']) / 60)
            return entry['data']
        return None

    def may_request(self, spec):
        family = self.family(spec)
        return (not self.cycle['closed'] and self.clock() - self.cycle['started'] < WINDOW
                and self.cycle['counts'].get(family, 0) < MAX_ENDPOINT_ATTEMPTS
                and self.clock() >= self.data.get('rate_limit_until', 0)
                and self.clock() >= self.data['cooldowns'].get(family, {}).get('until', 0))

    def begin(self, spec):
        if not self.may_request(spec):
            return False
        delay = 3 - (self.clock() - self.data['last_request'])
        if delay > 0:
            self.sleep(delay)
        if not self.may_request(spec):
            return False
        family = self.family(spec)
        self.cycle['counts'][family] = self.cycle['counts'].get(family, 0) + 1
        self.cycle['requests'][family] = spec
        # A cancelled/in-flight request consumes its attempt and waits before retry.
        self.data['last_request'] = self.clock()
        self.data['cooldowns'][family] = {'until': self.clock() + RETRY_DELAY}
        self.cycle['failed'][family] = spec
        self.save()  # MUST reach remote storage before HTTP.
        return True

    def success(self, spec, data):
        family = self.family(spec)
        entry = {'spec': spec, 'captured': self.clock(), 'data': data}
        self.cycle['responses'][request_key(spec)] = entry
        self.used[request_key(spec)] = entry
        self.cycle['failed'].pop(family, None)
        self.data['cooldowns'].pop(family, None)
        self.save()

    def failure(self, spec, status, header=None, allow_minimal=False):
        family = self.family(spec)
        self.cycle.setdefault('failure_details', {})[spec['endpoint']] = {
            'http_status': status if type(status) is int else 0,
            'attempts': self.cycle['counts'].get(family, 0),
        }
        delay = max(RETRY_DELAY, retry_after(header, self.clock()))
        if status == 429:
            self.data['rate_limit_until'] = self.clock() + delay
        if status == 401:
            delay = WINDOW
        if allow_minimal and status == 403 and self.cycle['counts'].get(family, 0) == 1:
            delay = 0  # The tested alternate consumes an attempt; later failures wait at least five minutes.
        self.data['cooldowns'][family] = {'until': self.clock() + delay}
        self.cycle['failed'][family] = spec
        self.save()

    def invalidate(self, endpoints):
        """HTTP 200 with absent/partial target data is not a usable success."""
        changed = False
        for key, entry in list(self.cycle['responses'].items()):
            spec = entry['spec']
            if spec['endpoint'] in endpoints:
                family = self.family(spec)
                del self.cycle['responses'][key]
                self.cycle['failed'][family] = spec
                self.data['cooldowns'].setdefault(family, {'until': self.clock() + RETRY_DELAY})
                changed = True
        if changed:
            self.save()

    def pending(self):
        deadline = self.cycle['started'] + WINDOW
        return any(self.cycle['counts'].get(family, 0) < MAX_ENDPOINT_ATTEMPTS
                   and max(self.clock(), self.data.get('rate_limit_until', 0), self.data['cooldowns'].get(family, {}).get('until', 0)) < deadline
                   for family in self.cycle['failed']) and not self.cycle['closed']

    def capture_metadata(self):
        entries = list(self.used.values())
        now = self.clock()
        if not entries or any(not 0 <= now - e['captured'] <= WINDOW for e in entries):
            raise ValueError('Forecast capture expired')
        timestamps = [e['captured'] for e in entries]
        if max(timestamps) - min(timestamps) > WINDOW:
            raise ValueError('Forecast capture spread exceeded')
        iso = lambda ts: datetime.fromtimestamp(ts, timezone.utc).isoformat()
        return {'captured_at_utc': iso(min(timestamps)),
                'endpoint_failures': {k: v for k, v in self.cycle.get('failure_details', {}).items()
                                      if k in {s['endpoint'] for s in self.cycle['failed'].values()}},
                'endpoint_captures': {e['spec']['endpoint']: {'captured_at_utc': iso(e['captured']),
                     'request': e['spec'], 'source': 'Surfline'} for e in entries}}
