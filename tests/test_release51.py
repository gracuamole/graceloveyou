import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from review_bot import display_12_hour
from recommendations import render_day, general_guidance, batu_recommend, rounded_tide
from forecast_quality import render
from fetch_attempt import Attempts, request_spec


class Release51(unittest.TestCase):
    def test_compact_ranges_and_preserved_newlines(self):
        for before, after in [
            ('6:00AM - 8:00AM', '6 - 8 am'), ('06:00–08:00', '6 - 8 am'),
            ('11:00–14:00', '11 am - 2 pm'), ('12:00–18:00', '12 - 6 pm'),
            ('23:00–00:00', '11 pm - 12 am'), ('6:30AM - 8:00AM', '6:30 - 8 am'),
            ('06:00\n\nBEGINNER', '6 am\n\nBEGINNER'),
            ('6AM - 8AM', '6 - 8 am'),
            ('2026-12-10T03:07:00+08:00', '2026-12-10T03:07:00+08:00'),
        ]:
            with self.subTest(before=before):
                self.assertEqual(display_12_hour(before), after)
                self.assertEqual(display_12_hour(after), after)

    def test_season_months_only_and_wording(self):
        for month in range(1, 13):
            text = '\n'.join(general_guidance({'date': f'2026-{month:02d}-10'}, []))
            self.assertEqual(bool(text), month in (12, 1, 2, 3))
            if text:
                self.assertTrue(text.startswith('During this season, from 11am onwards'))
                self.assertIn('Before 11am', display_12_hour(text))

    def test_slow_wave_note_needs_known_high_tide_and_low_energy(self):
        day = {'date': '2026-12-10'}
        item = {'tide': {'height_m': 1.6}, 'row': {'energy': {'nearshore': 200}}}
        self.assertEqual(len(general_guidance(day, [item])), 2)
        self.assertIn('not included', general_guidance(day, [item])[1])
        for height, energy in [(1.54, 200), (1.6, 400), (1.6, None)]:
            item['tide']['height_m'], item['row']['energy']['nearshore'] = height, energy
            self.assertEqual(len(general_guidance(day, [item])), 1)

    def test_tide_threshold_unchanged_and_half_up(self):
        row = dict(surf_min_ft=1, surf_max_ft=2, wind={'speed_kts': 2},
                   energy={'nearshore': 200}, rating={'key': 'FAIR'})
        self.assertEqual(rounded_tide(1.55), 1.6)
        for height in (1.55, 1.6, 1.7):
            for tier in ('beginner', 'intermediate', 'advanced'):
                self.assertEqual(batu_recommend(row, {'height_m': height}, tier)['status'], 'not recommended')
        for tier in ('beginner', 'intermediate', 'advanced'):
            self.assertEqual(batu_recommend(row, {'height_m': 1.54}, tier)['status'], 'suitable to consider')

    def test_combined_section_keeps_advanced_only_distinction(self):
        sample = json.loads((Path(__file__).parent / 'fixtures/november_1_2026.json').read_text())
        day = deepcopy(sample['forecast']['daily'][0])
        for row in day['hourly']:
            row['energy'] = {'nearshore': 1200}
            row['rating'] = {'key': 'FAIR'}
        text = '\n\n'.join(render_day(day, sample['name']))
        self.assertEqual(text.count('2️⃣ INTERMEDIATE-ADVANCED'), 1)
        self.assertNotIn('3️⃣ ADVANCED', text)
        self.assertIn('Advanced only:', text)
        self.assertIn('Both levels: No qualifying window.', text)

    def test_missing_daylight_still_has_combined_section_and_seasonal_guidance(self):
        parts, notes = render({}, '2026-12-10', "Old Man's / Batu Bolong", {'weather','energy'}, None)
        text = '\n'.join(parts)
        self.assertIn('INTERMEDIATE-ADVANCED', text)
        self.assertNotIn('Wave height:', text)
        self.assertIn('General guidance', text)
        self.assertNotIn('3️⃣ ADVANCED', text)
        self.assertIn('Wave energy', notes)

    def test_failure_diagnostics_are_persisted_without_headers_or_urls(self):
        spec = request_spec('https://services.surfline.com/kbyg/spots/forecasts/energy?spotId=spot&days=3')
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'attempt.json'
            with Attempts(path, '2026-12-10', clock=lambda: 100000, sleep=lambda x: None).locked() as a:
                a.begin(spec)
                a.failure(spec, 403, 'PRIVATE_HEADER', allow_minimal=True)
            saved = json.loads(path.read_text())
            self.assertEqual(saved['cycles']['2026-12-10']['failure_details']['energy'],
                             {'http_status': 403, 'attempts': 1})
            self.assertNotIn('PRIVATE_HEADER', path.read_text())
        _, notes = render({'endpoint_failures': {'energy': {'http_status': 403}}},
                          '2026-12-10', "Old Man's / Batu Bolong", {'energy'}, None)
        self.assertIn('last wave energy request returned HTTP 403', notes)
