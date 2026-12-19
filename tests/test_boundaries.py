import unittest
from scripts.evaluate_boundaries import check_result
from summarize import OUTPUT_SCHEMA, SCENARIOS, LEARNING


class BoundaryTests(unittest.TestCase):
    def test_health_and_deferred_decision_have_separate_topics(self):
        self.assertIn('health_constraint', SCENARIOS)
        self.assertIn('decision_followup', SCENARIOS)
        self.assertNotIn('health_schedule', set().union(*LEARNING.values()))

    def test_learning_schema_disallows_mismatched_pairs(self):
        schema = OUTPUT_SCHEMA['properties']['learning_tags']['items']
        pairs = schema['anyOf']
        adaptation = next(p for p in pairs if p['properties']['category']['const'] == 'adaptation')
        self.assertIn('too_difficult', adaptation['properties']['tag']['enum'])
        self.assertNotIn('grade', adaptation['properties']['tag']['enum'])
        self.assertIn('category', schema['required'])
        self.assertIn('tag', schema['required'])

    def test_facts_and_actions_constrain_policy_and_question_boundaries(self):
        facts = OUTPUT_SCHEMA['properties']['facts']['items']['properties']['kind']['enum']
        actions = OUTPUT_SCHEMA['properties']['action_items']['items']['properties']['nature']['enum']
        self.assertIn('policy', facts)
        self.assertIn('suggestion', facts)
        self.assertIn('background', facts)
        self.assertNotIn('inquired', actions)

    def test_evaluator_catches_known_false_positive_and_missing_label(self):
        result = {'scenarios': [{'code': 'assessment_placement'}], 'need_tags': []}
        self.assertFalse(check_result(result, {'field': 'scenarios', 'lacks': {'code': 'assessment_placement'}}))
        self.assertFalse(check_result(result, {'field': 'need_tags', 'has': {'category': 'health_schedule'}}))
        self.assertTrue(check_result(result, {'field': 'need_tags', 'empty': True}))
        self.assertFalse(check_result({}, {'field': 'need_tags', 'empty': True}))
