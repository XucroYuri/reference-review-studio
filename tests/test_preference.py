import unittest

from tools.preference import fit


class PreferenceTests(unittest.TestCase):
    def test_role_direction_ranking_and_holdout(self):
        data = {'yes1': (1, .1), 'yes2': (1,.2), 'no1': (.1,1), 'no2': (.2,1),
                'yes_test': (1,.05), 'no_test': (.05,1), 'candidate_a': (.9,.3), 'candidate_b': (.3,.9),
                'other': (.9,.3)}
        export = {'items': [], 'likeness': {}, 'automatic': {'candidate_a': {'face': {'score': 2}}}}
        for key in data:
            item = dict(id=key, role='second' if key == 'other' else 'first', batch='holdout' if key.endswith('test') else 'train')
            export['items'].append(item)
            if key.startswith(('yes','no')):
                export['likeness'][key] = {'decision':'yes' if key.startswith('yes') else 'no'}
        result = fit(export, dict(vectors=data, model='simulated', feature='synthetic'), 2, 'holdout')
        first, second = result['groups']
        self.assertEqual(first['training'], {'yes': 2,'no': 2})
        self.assertEqual(first['holdout']['balanced_accuracy'], 1.0)
        self.assertEqual([i['item'] for i in first['candidates']], ['candidate_a','candidate_b'])
        self.assertEqual(first['candidates'][0]['face_evidence'], {'score': 2})
        self.assertEqual(second['status'], 'insufficient_feedback')