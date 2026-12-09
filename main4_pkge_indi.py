"""Surfline surf-mcp Python library + curl_cffi Telegram forecast.

Uses surf_mcp's endpoint construction, parsing, hourly merging and grouping.
Only replaces its HTTP transport with the requests/curl_cffi methods from
the original direct endpoint tests, retaining minimal parameter fallbacks.
"""
from run_log import log_event
import os
import time
from copy import deepcopy
import math
from datetime import datetime, timedelta
from urllib.parse import urlparse, parse_qsl, urlencode, urlunparse
from zoneinfo import ZoneInfo

from forecast_sources import SourceUnavailable, SurflineAccessDenied
import requests as plain_requests
from curl_cffi import requests as curl_requests
from surf_mcp import fetch_full_forecast
import surf_mcp.surfline_client as surfline_client

SPOT_ID = "605112930a374f33cf5f8f05"
SPOT_NAME = "Old Man's / Batu Bolong"
BALI = ZoneInfo("Asia/Makassar")
HOURS = (6, 10, 15)
TIMEOUT = 25

# The package handles parsing and joining. This transport adds retries and
# independently checks a failed feed using the original minimal parameters.
OPTIONAL = {"consistency", "energy", "weather", "swells", "wind", "tides", "conditions"}
cache = {}
last_status = {}
retry_headers = {}
attempt_context = None


def request_json(url, endpoint, label, attempts=3, params=None, transport='firefox'):
    """Use the exact clients from test_curl.py, without package browser headers."""
    for attempt in range(1, attempts + 1):
        started = time.monotonic()
        status = 0
        try:
            options = {'timeout': TIMEOUT}
            if params is not None:
                options['params'] = params
            if transport == 'requests':
                response = plain_requests.get(url, **options)
            else:
                response = curl_requests.get(url, impersonate='firefox', **options)
            print(f"Surfline {endpoint} [{label} {attempt}/{attempts}]: "
                  f"HTTP {response.status_code}", flush=True)
            retry_headers[endpoint] = response.headers.get("Retry-After")
            status = response.status_code
            last_status[endpoint] = response.status_code
            if response.status_code in (401, 403):
                # No identical-request retry. The caller can still try the
                # separately tested minimal request from test_curl.py.
                return None
            response.raise_for_status()
            return response.json()
        except (Exception) as exc:
            # Requests/exceptions can contain URLs and future credential values.
            print(f"Surfline {endpoint}: request failed ({type(exc).__name__})", flush=True)
        finally:
            log_event('surfline_request', endpoint=endpoint, transport=transport,
                      status=status, attempt=attempt, request_kind=label,
                      duration_ms=round((time.monotonic() - started) * 1000, 2))
        if attempt < attempts:
            time.sleep(min(2 ** (attempt - 1), 4))
    return None


def minimal_endpoint_url(original_url):
    """Independently call the failed endpoint with known-working query params."""
    parsed = urlparse(original_url)
    params = dict(parse_qsl(parsed.query))
    params = {"spotId": params.get("spotId", SPOT_ID), "days": "2"}
    return urlunparse(parsed._replace(query=urlencode(params)))


def normalized_units(payload, endpoint):
    """surf-mcp assumes FT/KTS/F; minimal API responses often default to M/KPH/C."""
    specifications = {
        'surf': ('waveHeight', 'FT'), 'swells': ('swellHeight', 'FT'),
        'tides': ('tideHeight', 'FT'), 'wind': ('windSpeed', 'KTS'),
        'weather': ('temperature', 'F'),
    }
    if endpoint not in specifications:
        return payload
    if not payload.get('data', {}).get(endpoint):
        return payload  # No measurements to label or convert (e.g. sunlight-only weather).
    key, target = specifications[endpoint]
    unit = str(payload.get('associated', {}).get('units', {}).get(key, '')).upper()
    factors = ({'FT': 1, 'M': 1 / .3048} if target == 'FT' else
               {'KTS': 1, 'KT': 1, 'KPH': 1 / 1.852, 'KMH': 1 / 1.852,
                'KM/H': 1 / 1.852, 'MPS': 3600 / 1852, 'M/S': 3600 / 1852,
                'MPH': 1609.344 / 1852} if target == 'KTS' else {'F': 1, 'C': 1.8})
    if unit not in factors:
        raise SourceUnavailable('Surfline returned missing or unsupported measurement units. '
                                'Forecast withheld rather than guessing units.')
    factor, offset = factors[unit], 32 if target == 'F' and unit == 'C' else 0
    data = deepcopy(payload)

    def convert(record, field):
        value = record.get(field)
        try:
            value = float(value) if not isinstance(value, bool) else float('nan')
        except (TypeError, ValueError):
            value = float('nan')
        record[field] = value * factor + offset if math.isfinite(value) else None

    for row in data.get('data', {}).get(endpoint, []):
        if not isinstance(row, dict):
            continue
        if endpoint == 'surf':
            surf = row.get('surf') or {}
            convert(surf, 'min')
            convert(surf, 'max')
        elif endpoint == 'swells':
            for swell in row.get('swells', []):
                convert(swell, 'height')
        else:
            fields = {'tides': ('height',), 'wind': ('speed', 'gust'), 'weather': ('temperature',)}
            for field in fields[endpoint]:
                convert(row, field)
    data['associated']['units'][key] = target
    return data


def empty_feed(endpoint):
    """Provide the feed shape expected by the package if a feed is unavailable."""
    if endpoint == "surf":
        ratings = cache.get("rating", {}).get("data", {}).get("rating", [])
        return {"data": {"surf": [
            {"timestamp": row["timestamp"],
             "utcOffset": row.get("utcOffset", 8), "surf": {}}
            for row in ratings if "timestamp" in row
        ]}}
    if endpoint == "rating":
        # A missing rating is not silently treated as FAIR/POOR.
        raise RuntimeError("Surfline rating unavailable after primary and fallback requests")
    return {"data": {endpoint: []}}


def curl_get_json(url):
    endpoint = urlparse(url).path.rsplit("/", 1)[-1]
    if endpoint == 'tides':
        parsed = urlparse(url)
        params = dict(parse_qsl(parsed.query))
        params['units[tideHeight]'] = 'M'
        url = urlunparse(parsed._replace(query=urlencode(params)))
        # Request metres; normalized_units still supplies FT to surf-mcp's
        # fixed height_ft parser. Recommendation thresholds remain in metres.
    if endpoint == 'consistency':
        return empty_feed(endpoint)  # Wave counts are unused: no HTTP request.
    if attempt_context is not None:
        from protected_fetch import fetch
        return fetch(__import__(__name__), attempt_context, url)
    log_event('surfline_endpoint', endpoint=endpoint, cache='miss')
    last_status.pop(endpoint, None)
    data = request_json(url, endpoint, "package")
    if data is None:
        parsed = urlparse(minimal_endpoint_url(url))
        params = dict(parse_qsl(parsed.query))
        params['days'] = 2
        base = urlunparse(parsed._replace(query=''))
        # Match test_curl.py: URL + params=, no supplied headers/session token.
        print(f"Surfline {endpoint}: trying the original minimal spotId/days=2 request", flush=True)
        data = request_json(base, endpoint, 'minimal requests', attempts=1,
                            params=params, transport='requests')
        if data is None:
            data = request_json(base, endpoint, 'minimal Firefox', attempts=1, params=params)

    if data is None:
        if endpoint == 'rating' and last_status.get(endpoint) in (401, 403):
            raise SurflineAccessDenied(last_status[endpoint])
        if endpoint not in OPTIONAL and endpoint != "surf":
            raise RuntimeError(f"Required Surfline feed unavailable: {endpoint}")
        print(f"Surfline {endpoint}: unavailable; using N/A where possible", flush=True)
        return empty_feed(endpoint)

    data = normalized_units(data, endpoint)
    cache[endpoint] = data
    return data


# Use the package's public forecast function and its normalizers, but provide
# the requested curl_cffi transport with simpler request fingerprint.
surfline_client._get_json = curl_get_json


def feet_m(value):
    return f"{value * 0.3048:.1f} m" if isinstance(value, (int, float)) else "N/A"


def primary_swell(swells):
    if not swells:
        return "N/A"
    # surf-mcp sorts swell partitions by height descending.
    swell = swells[0]
    period = swell.get("period_s")
    p = f"{period:g}s" if isinstance(period, (int, float)) else "?s"
    return f"{feet_m(swell.get('height_ft'))} @ {p} {swell.get('cardinal') or '?'}"


def nearest_tide(day, hour):
    target = datetime.combine(datetime.fromisoformat(day["date"]).date(),
                              datetime.min.time(), tzinfo=BALI).replace(hour=hour)
    tides = day.get("tide_hourly") or []
    valid = [t for t in tides if isinstance(t.get("timestamp"), (int, float))]
    if not valid:
        return "N/A"
    tide = min(valid, key=lambda t: abs(datetime.fromtimestamp(t["timestamp"], BALI) - target))
    if abs((datetime.fromtimestamp(tide["timestamp"], BALI) - target).total_seconds()) > 5400:
        return "N/A"
    return feet_m(tide.get("height_ft"))


def build_message():
    tomorrow = (datetime.now(BALI) + timedelta(days=1)).date()
    forecast = fetch_full_forecast(SPOT_ID, days=3)
    day = next((d for d in forecast.get("daily", []) if d.get("date") == tomorrow.isoformat()), None)
    if day is None:
        raise RuntimeError(f"Tomorrow {tomorrow} absent from Surfline response")

    lines = [f"🏄 {SPOT_NAME}", f"Tomorrow: {tomorrow:%a, %d %b %Y} (Bali)", ""]
    for hour in HOURS:
        row = next((r for r in day.get("hourly", []) if r.get("local_hour") == hour), None)
        lines.append(f"🕒 {hour:02d}:00")
        if row is None:
            lines.extend(["Forecast unavailable", ""])
            continue
        rating = (row.get("rating") or {}).get("key") or "N/A"
        wind = row.get("wind") or {}
        wind_text = (f"{wind['speed_kts']:.1f} kt {wind.get('cardinal') or '?'}"
                     if isinstance(wind.get("speed_kts"), (int, float)) else "N/A")
        lo, hi = row.get("surf_min_ft"), row.get("surf_max_ft")
        surf_text = f"{feet_m(lo)} – {feet_m(hi)}" if lo is not None and hi is not None else "N/A"
        lines.extend([
            f"Surfline rating: {rating}",
            f"Breaking surf (Surfline): {surf_text}",
            f"Primary swell (Surfline): {primary_swell(row.get('swells'))}",
            f"Wind (Surfline): {wind_text}",
            f"Tide (Surfline): {nearest_tide(day, hour)}", "",
        ])
    if day.get("headline"):
        lines.append("Surfline headline: " + str(day["headline"])[:350])
    if day.get("observation"):
        lines.append("Surfline commentary: " + str(day["observation"])[:500])
    return "\n".join(lines)


def main():
    message = build_message()
    print(message)
    print('PREVIEW ONLY: use review_bot.py for Leo approval and publication.')


if __name__ == "__main__":
    main()
