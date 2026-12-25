import json
import unittest
from datetime import date, timedelta

from app.services.letters import terms
from app.utils.exceptions import CodedError

EASTERS = {2024: (3, 31), 2025: (4, 20), 2026: (4, 5), 2027: (3, 28), 2028: (4, 16), 2029: (4, 1), 2030: (4, 21), 2038: (4, 25), 2049: (4, 18), 2076: (4, 19)}


class LetterTermsTest(unittest.TestCase):
    def last(self, start, amount, unit, moves=True):
        return terms.count(date.fromisoformat(start), amount, unit, moves).last.isoformat()

    def test_easter_and_polish_free_days(self):
        self.assertEqual({year: terms.easter(year) for year in EASTERS}, {year: date(year, *day) for year, day in EASTERS.items()})
        self.assertEqual(sorted(day.isoformat()[5:] for day in terms.holidays(2026)), [
            '01-01', '01-06', '04-05', '04-06', '05-01', '05-03', '05-24', '06-04', '08-15', '11-01', '11-11', '12-24', '12-25', '12-26'])

    def test_christmas_eve_is_free_since_2025(self):
        self.assertNotIn(date(2024, 12, 24), terms.holidays(2024))
        self.assertIn(date(2025, 12, 24), terms.holidays(2025))
        self.assertEqual((self.last('2024-12-10', 14, 'days'), self.last('2025-12-10', 14, 'days')), ('2024-12-24', '2025-12-29'))

    def test_the_day_of_the_event_is_not_counted(self):
        self.assertEqual((self.last('2026-12-01', 14, 'days'), self.last('2026-12-01', 2, 'weeks'), self.last('2026-12-01', 1, 'days')), ('2026-12-15', '2026-12-15', '2026-12-02'))

    def test_months_and_years_end_on_the_same_date_or_the_last_day(self):
        cases = (('2027-01-31', 1, 'months', '2027-02-28'), ('2028-01-31', 1, 'months', '2028-02-29'), ('2026-12-15', 1, 'months', '2027-01-15'), ('2026-11-30', 3, 'months', '2027-02-28'),
                 ('2028-02-29', 1, 'years', '2029-02-28'), ('2026-03-31', 1, 'months', '2026-04-30'))
        for start, amount, unit, last in cases:
            self.assertEqual(self.last(start, amount, unit, False), last, start)

    def test_a_term_ending_on_a_free_day_moves_only_when_the_law_says_so(self):
        cases = (('2026-12-10', 14, 'days', '2026-12-28'), ('2027-03-14', 14, 'days', '2027-03-30'), ('2026-12-05', 14, 'days', '2026-12-21'), ('2026-12-18', 14, 'days', '2027-01-04'), ('2026-12-23', 14, 'days', '2027-01-07'),
                 ('2026-05-21', 14, 'days', '2026-06-05'), ('2026-04-17', 14, 'days', '2026-05-04'))
        for start, amount, unit, last in cases:
            self.assertEqual(self.last(start, amount, unit), last, start)
        stays = terms.count(date(2026, 12, 10), 14, 'days')
        self.assertEqual((stays.last, stays.free, stays.moved), (date(2026, 12, 24), True, False))

    def test_working_days_skip_weekends_and_holidays(self):
        self.assertEqual((self.last('2026-12-23', 1, 'working_days'), self.last('2026-12-23', 5, 'working_days'), self.last('2026-06-03', 2, 'working_days')), ('2026-12-28', '2027-01-04', '2026-06-08'))

    def test_a_letter_that_waited_counts_as_delivered(self):
        day = date(2026, 12, 1)
        for family in ('office', 'zus', 'tax', 'court'):
            self.assertEqual(terms.delivered('notice', day, family)[0], date(2026, 12, 15), family)
            self.assertEqual(terms.delivered('electronic_waiting', day, family)[0], date(2026, 12, 16), family)
        self.assertEqual(terms.delivered('notice', day, 'court')[1]['note'], 'court_notice')
        self.assertEqual((terms.delivered('notice', day, 'company'), terms.delivered('electronic_waiting', day, 'police')), ((None, None), (None, None)))
        self.assertEqual([terms.delivered(way, day, 'company')[0] for way in terms.DIRECT], [day] * 3)

    def test_impossible_terms_are_refused(self):
        for amount, unit in ((0, 'days'), (-1, 'weeks'), (99999, 'days'), (True, 'days'), (1, 'hours'), ('7', 'days')):
            with self.assertRaises(CodedError):
                terms.count(date(2026, 12, 1), amount, unit)
        with self.assertRaises(CodedError):
            terms.count(date(9999, 12, 1), 3, 'years')

    def test_every_rule_has_a_legal_basis_with_a_source(self):
        rules, acts = terms.RULES, terms.RULES['acts']
        self.assertLessEqual(terms.CHECKED_ON, date.today() + timedelta(1))
        for act in acts.values():
            self.assertRegex(act['journal'], r'^Dz\.U\. \d{4} poz\. \d+')
            year, number = act['journal'].split(',')[0].split()[1::2]
            self.assertEqual(act['url'], f'https://api.sejm.gov.pl/eli/acts/DU/{year}/{number}')
        based = [*rules['terms'].values(), *rules['counting'].values(), *rules['restore'].values(), rules['holidays'], *(rule for way in rules['delivery'].values() for rule in way.values())]
        for rule in based:
            self.assertIn(rule['act'], acts)
            self.assertIn('art. ', rule['base'])
        for name, rule in rules['terms'].items():
            terms.count(date(2026, 12, 1), rule['amount'], rule['unit'])
            self.assertTrue({rule.get('counting')} <= {None, *rules['counting']} and {rule.get('restore')} <= {None, *rules['restore']}, name)
        json.dumps(rules)


if __name__ == '__main__':
    unittest.main()
