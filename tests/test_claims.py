"""Exact numeric claims must name a proof frame that carries the same number."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import claims


class TokenTest(unittest.TestCase):
    def test_currency_digits_and_suffixes(self):
        self.assertEqual(claims.tokens('the sale reads $301,200'), {'301200'})
        self.assertEqual(claims.tokens('over 100k in one bag'), {'100000'})
        self.assertEqual(claims.tokens('1.2m payout'), {'1200000'})

    def test_spoken_amounts_normalise_to_digits(self):
        self.assertEqual(claims.tokens('over a hundred and ten thousand'),
                         {'110000'})
        self.assertEqual(
            claims.tokens('three hundred and one thousand, two hundred dollars'),
            {'301200'})

    def test_fractions_read_as_storage_prompts(self):
        self.assertEqual(claims.tokens('the prompt reads ten of ten'), {'10/10'})
        self.assertEqual(claims.tokens('STORAGE (10/10)'), {'10/10'})

    def test_plain_count_is_not_a_hud_claim(self):
        self.assertEqual(claims.tokens('Number five. Test only.'), set())
        self.assertEqual(claims.tokens('four vans are parked'), set())


class RequireTest(unittest.TestCase):
    def moment(self, **extra):
        base = {'rank': 3, 'name': 'Storage', 'start': 0, 'end': 9,
                'cuts': [[0, 9]], 'narration': 'the prompt reads ten of ten',
                'payoff_observation': 'The rear doors open and ten of ten shows.'}
        base.update(extra)
        return base

    def test_number_without_proof_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'proof frame'):
            claims.require(self.moment())

    def test_mismatched_proof_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'shows'):
            claims.require(self.moment(proof={
                'time': 1.0, 'shows': 'STORAGE (0/10)',
                'text': 'The prompt still reads zero of ten.'}))

    def test_proof_outside_the_clip_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'outside'):
            claims.require(self.moment(proof={
                'time': 9.5, 'shows': '10/10',
                'text': 'The prompt reads ten of ten.'}))

    def test_matching_proof_passes(self):
        report = claims.require(self.moment(proof={
            'time': 1.0, 'shows': '10/10',
            'text': 'The van prompt reads ten of ten.'}))
        self.assertTrue(report['passed'])
        self.assertEqual(report['claims'], ['10/10'])


if __name__ == '__main__':
    unittest.main()
