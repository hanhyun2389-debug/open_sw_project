import copy
import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from advisor import ask_llm
from demo import demo_rules, demo_transcript
from engine import audit, parse_csv, validate_rules


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.rules = demo_rules()
        self.rows = demo_transcript()

    def test_demo_credit_totals(self):
        r = audit(self.rules, self.rows)
        self.assertEqual(r['total'], 24)
        self.assertEqual(r['deficits']['전공필수'], 12)
        self.assertEqual(r['area_deficits']['과학·융합'], 3)
        self.assertEqual(r['area_deficits']['사회·윤리'], 0)

    def test_duplicate_does_not_double_count(self):
        r = audit(self.rules, self.rows + [dict(course_id='CS101', grade='B+')])
        self.assertEqual(r['total'], 24)
        self.assertEqual(len(r['warnings']), 1)

    def test_failures_and_in_progress_do_not_count(self):
        for grade in ['F', 'NP', 'W', 'IP']:
            self.assertEqual(audit(self.rules, [dict(course_id='CS101', grade=grade)])['total'], 0)

    def test_pass_and_failed_retake(self):
        r = audit(self.rules, [dict(course_id='CS101', grade='P'), dict(course_id='CS101', grade='F')])
        self.assertEqual(r['total'], 3)

    def test_unknown_course_is_rejected(self):
        with self.assertRaisesRegex(ValueError, '미등록'):
            audit(self.rules, [dict(course_id='BAD', grade='A')])

    def test_unknown_grade_is_rejected(self):
        with self.assertRaisesRegex(ValueError, '성적'):
            audit(self.rules, [dict(course_id='CS101', grade='합격')])

    def test_prerequisite_cannot_be_taken_concurrently(self):
        r = audit(self.rules, [], term=1)
        self.assertNotIn('CS201', [c['id'] for c in r['plan']])
        self.assertIn('CS201', [c['id'] for c in r['blocked']])

    def test_term_and_limit(self):
        for term in (1, 2):
            r = audit(self.rules, self.rows, term, 7)
            self.assertLessEqual(r['plan_credits'], 7)
            self.assertTrue(all(term in c['terms'] for c in r['plan']))
        self.assertEqual(audit(self.rules, self.rows, 1, 0)['plan'], [])

    def test_required_priority(self):
        r = audit(self.rules, self.rows)
        self.assertEqual(r['plan'][0]['id'], 'CS201')
        self.assertIn('CS302', [c['id'] for c in r['plan']])

    def test_empty_transcript(self):
        r = audit(self.rules, [])
        self.assertEqual(r['total'], 0)
        self.assertFalse(r['eligible'])

    def test_all_requirements_met(self):
        rules = copy.deepcopy(self.rules)
        rules['total_credits'] = 3
        rules['category_minimums'] = {'전공필수': 3}
        rules['area_minimums'] = {}
        rules['catalog'] = [rules['catalog'][0]]
        rules['required_courses'] = ['CS101']
        r = audit(rules, [dict(course_id='CS101', grade='P')])
        self.assertTrue(r['eligible'])
        self.assertEqual(r['plan'], [])

    def test_csv_bom_and_missing_header(self):
        self.assertEqual(parse_csv(b'\xef\xbb\xbfcourse_id,grade\nCS101,A0')[0]['course_id'], 'CS101')
        with self.assertRaises(ValueError):
            parse_csv('name,score\ntest,3')

    def test_invalid_rules(self):
        for value in (-3, float('nan'), 'bad', True):
            rules = copy.deepcopy(self.rules)
            rules['total_credits'] = value
            with self.assertRaises(ValueError):
                validate_rules(rules)

    def test_cycle_and_unknown_prerequisite(self):
        for prerequisite in ('CS101', 'UNKNOWN'):
            rules = copy.deepcopy(self.rules)
            rules['catalog'][0]['prerequisites'] = [prerequisite]
            with self.assertRaises(ValueError):
                validate_rules(rules)

    def test_business_department(self):
        r = audit(demo_rules('경영학과'), demo_transcript('경영학과'))
        self.assertEqual(r['total'], 24)
        self.assertIn('BA301', [c['id'] for c in r['plan']])


class AdvisorTests(unittest.TestCase):
    @patch('urllib.request.urlopen')
    def test_response_and_payload(self, mock):
        mock.return_value.__enter__.return_value = io.StringIO(json.dumps({'status': 'completed', 'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': '답변'}]}]}))
        self.assertEqual(ask_llm('질문', {'total': 3}, 'test-key', 'test-model'), '답변')
        payload = json.loads(mock.call_args.args[0].data)
        self.assertFalse(payload['store'])
        self.assertEqual(payload['model'], 'test-model')

    @patch('urllib.request.urlopen')
    def test_http_error(self, mock):
        mock.side_effect = HTTPError('url', 401, 'Unauthorized', {}, None)
        with self.assertRaisesRegex(ValueError, 'API 키'):
            ask_llm('q', {}, 'test-key', 'test-model')

    @patch('urllib.request.urlopen')
    def test_network_error(self, mock):
        mock.side_effect = URLError('offline')
        with self.assertRaisesRegex(ValueError, '연결'):
            ask_llm('q', {}, 'test-key', 'test-model')


class UITests(unittest.TestCase):
    def test_demo_and_department_switch(self):
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file('diagnosis.py', default_timeout=20).run()
        self.assertFalse(at.exception)
        self.assertEqual(at.metric[0].value, '24 / 130')
        self.assertFalse(any(w.key == 'department' for w in at.selectbox))
        at.selectbox(key='term').select(2).run()
        self.assertFalse(at.exception)

    def test_empty_input_and_chat(self):
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file('diagnosis.py', default_timeout=20).run()
        at.radio(key='source').set_value('직접 입력').run()
        self.assertFalse(at.exception)
        self.assertEqual(at.metric[0].value, '0 / 130')
        at.chat_input[0].set_value('미달 교양은?').run()
        self.assertFalse(at.exception)
        self.assertIn('교양 영역 진단', at.session_state['messages'][-1]['content'])
        at.slider(key='limit').set_value(3).run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state['messages'], [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
