"""The product-demonstration gate: a claim, the job shown, the result, the price.

A kitchen, baby or garden roundup fails differently from a game listicle. The
common failure is a product held up to the camera while the narrator reads the
box: the claim is spoken, the product is shown, and nothing in the frame proves
it works. The second failure is a price the footage never shows. These tests pin
both.
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))
import product

CONTRACT = json.loads((ROOT / 'formats' / 'kitchen-finds.json')
                      .read_text(encoding='utf-8-sig'))
CONTRACT = json.loads(json.dumps(CONTRACT))
CONTRACT['selection'] = CONTRACT.get('selection') or {}
CONTRACT['selection']['product'] = CONTRACT['selection'].get('product') or {
    'required': True,
    'opens_by_seconds': 0.8,
    'min_context_seconds': 1.5,
    'min_tail_seconds': 1.0,
}


def item(rank=1, **over):
    value = {
        'rank': rank,
        'name': f'product {rank}',
        'cuts': [[100.0, 105.0]],
        'narration': ('Number one: this veggie chopper cuts a whole onion into even dice '
                      'in one press; press the lid down and the onion falls through as '
                      'even cubes.'),
        'product': {
            'name': 'veggie chopper',
            'claim': 'cuts a whole onion into even dice in one press',
            'demo': 'press the lid down on the onion',
            'result': 'the onion falls through as even cubes',
            'price_seen': '$24.99',
            'verdict': 'worth it if you dice onions daily',
        },
        'context': {
            'starts_at': 0.0,
            'problem': 'a whole onion sits uncut on the cutting board',
            'onset': 2.0,
            'consequence': 3.5,
            'ends_at': 5.0,
            'observation': 'frame zero shows the chopper and the whole onion beside it',
        },
        'happening': {
            'before': 'the whole onion sits on the cutting board',
            'onset': 2.0,
            'consequence': 3.5,
        },
    }
    value.update(over)
    return value


class ProductText(unittest.TestCase):
    def test_a_product_shown_doing_the_job_passes(self):
        row = product.item(item(), CONTRACT)
        self.assertTrue(row['passed'], row['issues'])
        self.assertEqual(row['score'], 100)

    def test_a_product_that_is_never_used_is_refused(self):
        bad = item(product={**item()['product'], 'demo': 'the box looks nice on the shelf'})
        row = product.item(bad, CONTRACT)
        self.assertFalse(row['passed'])
        self.assertTrue(any('job being done' in issue for issue in row['issues']))

    def test_a_claim_with_no_promised_job_is_refused(self):
        bad = item(product={**item()['product'], 'claim': 'a very nice kitchen tool'})
        row = product.item(bad, CONTRACT)
        self.assertFalse(row['passed'])
        self.assertTrue(any('promises to do' in issue for issue in row['issues']))

    def test_a_result_that_repeats_the_claim_is_refused(self):
        bad = item(product={**item()['product'],
                            'result': 'cuts a whole onion into even dice in one press'})
        row = product.item(bad, CONTRACT)
        self.assertFalse(row['passed'])
        self.assertTrue(any('repeats the claim' in issue for issue in row['issues']))

    def test_price_must_be_shown_or_explicitly_absent(self):
        bad = item(product={**item()['product'], 'price_seen': 'cheap'})
        row = product.item(bad, CONTRACT)
        self.assertFalse(row['passed'])
        self.assertTrue(any('price' in issue for issue in row['issues']))

    def test_no_price_shown_is_allowed_when_stated(self):
        good = item(product={**item()['product'], 'price_seen': 'not shown'})
        row = product.item(good, CONTRACT)
        self.assertTrue(row['passed'], row['issues'])

    def test_the_narration_must_name_the_product_and_the_result(self):
        bad = item(narration='Number one: this thing cuts a whole onion into even dice '
                             'in one press; press the lid down.')
        row = product.item(bad, CONTRACT)
        self.assertFalse(row['passed'])
        self.assertTrue(any('names the product' in issue or 'result' in issue
                            for issue in row['issues']))


class ProductContext(unittest.TestCase):
    def test_a_clip_that_opens_after_the_job_started_is_refused(self):
        bad = item(context={**item()['context'], 'starts_at': 2.0})
        row = product.item(bad, CONTRACT)
        self.assertFalse(row['passed'])
        self.assertTrue(any('opens' in issue for issue in row['issues']))

    def test_less_than_the_setup_before_the_demo_is_refused(self):
        bad = item(context={**item()['context'], 'onset': 0.8})
        row = product.item(bad, CONTRACT)
        self.assertFalse(row['passed'])
        self.assertTrue(any('before the demonstration' in issue for issue in row['issues']))

    def test_the_result_must_be_held_after_it_lands(self):
        bad = item(context={**item()['context'], 'ends_at': 4.0})
        row = product.item(bad, CONTRACT)
        self.assertFalse(row['passed'])
        self.assertTrue(any('after the result' in issue for issue in row['issues']))

    def test_missing_context_is_refused(self):
        bad = item()
        del bad['context']
        row = product.item(bad, CONTRACT)
        self.assertFalse(row['passed'])
        self.assertTrue(any('context block' in issue for issue in row['issues']))


class ProductDistinctness(unittest.TestCase):
    def test_five_products_are_allowed(self):
        rows = []
        for rank in range(1, 6):
            row = item(rank, name=f'product {rank}')
            row['product'] = {**row['product'],
                              'name': f'product {rank}',
                              'claim': f'cuts a whole onion into even dice in one press number {rank}',
                              'result': f'product {rank} leaves the onion in even cubes'}
            row['narration'] = (
                f'Number one: product {rank} cuts a whole onion into even dice in one '
                f'press; press the lid down and product {rank} leaves the onion in even cubes.')
            rows.append(row)
        report = product.audit(rows, CONTRACT)
        self.assertTrue(report['passed'], report['issues'])

    def test_the_same_product_twice_is_refused(self):
        report = product.audit([item(1), item(2)], CONTRACT)
        self.assertFalse(report['passed'])
        self.assertTrue(any('same product' in issue for issue in report['issues']))


if __name__ == '__main__':
    unittest.main()
