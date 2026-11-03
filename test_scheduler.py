from test_fixtures import use_saved_schedule
import copy
import unittest
from scheduler import solve, validate_offerings, parse_preferences


def section(cid, sid, day, start, end, extra=None):
    return dict(course_id=cid, section_id=sid, term=1,
                meetings=[dict(day=day, start=start, end=end)] + (extra or []))


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.rules = dict(required_courses=['A'], catalog=[
            dict(id='A', name='필수', credits=3, category='전공필수', terms=[1], prerequisites=[]),
            dict(id='B', name='선택', credits=3, category='전공선택', terms=[1], prerequisites=[]),
            dict(id='C', name='교양', credits=3, category='교양', terms=[1], prerequisites=[]),
        ])
        self.offerings = [section('A', 'A1', '월', '09:00', '10:00'),
                          section('A', 'A2', '화', '09:00', '10:00'),
                          section('B', 'B1', '월', '09:30', '10:30'),
                          section('C', 'C1', '월', '10:00', '11:00')]

    def run_solver(self, **kwargs):
        params = dict(remaining_required=['A'], completed=[], total_remaining=9, major_remaining=3,
                      target=9, min_free_days=0)
        params.update(kwargs)
        return solve(self.rules, self.offerings, **params)

    def test_conflicts_and_alternative_section(self):
        r = self.run_solver()
        self.assertTrue(r['optimal'])
        self.assertEqual(r['plans'][0]['credits'], 6)  # B and C overlap; max 2 courses
        self.assertTrue(all(len({s['course_id'] for s in p['sections']}) == len(p['sections']) for p in r['plans']))

    def test_required_priority_and_adjacent_classes(self):
        r = self.run_solver(target=6, prefer_free=True)
        self.assertEqual({s['section_id'] for s in r['plans'][0]['sections']}, {'A1', 'C1'})
        self.assertEqual(r['plans'][0]['gaps'], 0)

    def test_off_day(self):
        r = self.run_solver(off_days=['월'])
        self.assertEqual(r['plans'][0]['credits'], 3)
        self.assertEqual(r['plans'][0]['sections'][0]['section_id'], 'A2')

    def test_daily_max_and_free_days(self):
        r = self.run_solver(max_daily=1, min_free_days=4)
        self.assertEqual(r['plans'][0]['credits'], 3)
        self.assertGreaterEqual(len(r['plans'][0]['free_days']), 4)

    def test_multiple_meetings_and_course_count(self):
        self.offerings = [section('A', 'A1', '월', '09:00', '10:00', [dict(day='월', start='13:00', end='14:00')])]
        r = self.run_solver(max_daily=1)
        self.assertEqual(r['plans'][0]['credits'], 3)
        self.assertEqual(r['plans'][0]['gaps'], 180)

    def test_impossible_must_include(self):
        self.assertEqual(self.run_solver(must_include=['B'], off_days=['월'])['plans'], [])

    def test_time_window_and_term(self):
        self.assertEqual(self.run_solver(earliest='12:00')['plans'][0]['credits'], 0)
        self.assertEqual(self.run_solver(term=2)['plans'][0]['credits'], 0)

    def test_prerequisite_excludes_course(self):
        self.rules['catalog'][0]['prerequisites'] = ['B']
        r = self.run_solver()
        self.assertTrue(all(s['course_id'] != 'A' for p in r['plans'] for s in p['sections']))
        self.assertIn('선수', r['excluded'][0]['reason'])

    def test_completed_course_not_recommended(self):
        r = self.run_solver(completed=['B'])
        self.assertTrue(all(s['course_id'] != 'B' for p in r['plans'] for s in p['sections']))

    def test_credit_cap(self):
        self.assertEqual(self.run_solver(total_remaining=4)['plans'][0]['credits'], 3)
        self.assertEqual(self.run_solver(target=0)['plans'][0]['credits'], 0)

    def test_inconsistent_inputs(self):
        for kw in [dict(major_remaining=0), dict(total_remaining=2), dict(completed=['A']), dict(earliest='19:00')]:
            with self.assertRaises(ValueError):
                self.run_solver(**kw)

    def test_search_limit_disclosed(self):
        self.assertFalse(self.run_solver(node_limit=1)['optimal'])

    def test_invalid_meetings(self):
        for time in ['25:00', '09:99', '9:00']:
            rows = copy.deepcopy(self.offerings)
            rows[0]['meetings'][0]['start'] = time
            with self.assertRaises(ValueError):
                validate_offerings(rows, {c['id']: c for c in self.rules['catalog']})

    def test_natural_language(self):
        parsed = parse_preferences('금요일 공강, 하루에 최대 3과목, 주 2일 공강')
        self.assertEqual(parsed['off_days'], ['금'])
        self.assertEqual(parsed['max_daily'], 3)
        self.assertEqual(parsed['min_free_days'], 2)
        self.assertEqual(parse_preferences('공강을 만들고 싶다')['min_free_days'], 1)

    def test_exactly_one_course_constraint(self):
        r = self.run_solver(exactly_one_groups=[['A', 'C']])
        self.assertTrue(r['plans'])
        self.assertTrue(all(len({'A', 'C'} & {s['course_id'] for s in p['sections']}) == 1 for p in r['plans']))
        self.assertEqual(self.run_solver(exactly_one_groups=[['A', 'C']], off_days=['월', '화'])['plans'], [])
        with self.assertRaises(ValueError):
            self.run_solver(exactly_one_groups=[['A', 'C']], must_include=['A', 'C'])

    def test_capstone_phrase(self):
        catalog = {'one': {'name': '캡스톤디자인1'}, 'two': {'name': '캡스톤디자인2'}}
        offerings = [{'section_id': '12938', 'course_id': 'one'}, {'section_id': '10251', 'course_id': 'two'}]
        phrase = '캡스톤디자인1 (12938) / 캡스톤디자인2 (10251) 2개중 1개만'
        self.assertEqual(parse_preferences(phrase, catalog, offerings)['exactly_one_groups'], [['one', 'two']])
        self.assertEqual(parse_preferences('캡스톤디자인1 / 캡스톤디자인2 중 하나', catalog)['exactly_one_groups'], [['one', 'two']])
        with self.assertRaises(ValueError):
            parse_preferences('없는과목1 / 없는과목2 중 하나', catalog)

    def test_large_file_without_manual_candidates_or_recursion(self):
        rules = dict(required_courses=[], catalog=[dict(id=f'C{i:04}', name=f'과목{i}', credits=3, category='교양', terms=[1], prerequisites=[]) for i in range(1200)])
        offerings = [section(c['id'], c['id']+'-1', '월', '09:00', '10:00') for c in rules['catalog']]
        result = solve(rules, offerings, [], [], 3, 0, target=3, minimum_credits=3, node_limit=10000)
        self.assertEqual(len(result['plans']), 3)
        self.assertTrue(all(p['credits'] == 3 for p in result['plans']))


class ScheduleUITests(unittest.TestCase):
    def test_blank_times_and_credits_do_not_crash(self):
        import datetime
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file('app.py',default_timeout=30).run()
        use_saved_schedule(at)
        at.time_input(key='earliest').set_value(None).run()
        self.assertFalse(at.exception)
        at.time_input(key='earliest').set_value(datetime.time(9)).run()
        at.time_input(key='latest').set_value(None).run()
        self.assertFalse(at.exception)
        at.time_input(key='latest').set_value(datetime.time(18)).run()
        at.button(key='build_schedule').click().run()
        self.assertFalse(at.exception)
        self.assertTrue(at.session_state['schedule_result'][1]['plans'])
        key=next(w.key for w in at.number_input if w.key.startswith('minimum_'))
        at.number_input(key=key).set_value(None).run()
        self.assertFalse(at.exception)

    def test_schedule_build_preferences_and_stale(self):
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file('app.py', default_timeout=30).run()
        self.assertFalse(at.exception)
        use_saved_schedule(at)
        at.text_input(key='preference_text').set_value('금요일 공강, 하루 최대 2과목').run()
        at.button(key='apply_preferences').click().run()
        self.assertFalse(at.exception)

        self.assertEqual(at.number_input(key='pref_max_daily').value, 2)
        self.assertEqual(at.multiselect(key='pref_off_days').value, ['금'])
        at.button(key='build_schedule').click().run()
        self.assertFalse(at.exception)
        result = at.session_state['schedule_result'][1]
        self.assertTrue(result['plans'])
        self.assertTrue(all(m['day'] != '금' for s in result['plans'][0]['sections'] for m in s['meetings']))
        at.text_input(key='preference_text').set_value('자료구조 / 운영체제 중 하나').run()
        at.button(key='apply_preferences').click().run()
        self.assertFalse(at.exception)
        self.assertTrue(any('정확히 1과목' in info.value for info in at.info))
        at.button(key='build_schedule').click().run()
        self.assertFalse(at.exception)
        self.assertTrue(at.session_state['schedule_result'][1]['plans'])
        for plan in at.session_state['schedule_result'][1]['plans']:
            self.assertEqual(len({'CS201', 'CS302'} & {s['course_id'] for s in plan['sections']}), 1)
        at.slider(key='pref_min_free_days').set_value(2).run()
        self.assertFalse(at.exception)
        self.assertTrue(any('조건이 바뀌었습니다' in info.value for info in at.info))
        self.assertFalse(any(w.key == 'department_name' for w in at.text_input))
        self.assertFalse(any(w.key == 'schedule_term' for w in at.selectbox))
        at.button(key='build_schedule').click().run()
        self.assertFalse(at.exception)

    def test_old_diagnosis_navigation(self):
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file('app.py', default_timeout=30).run()
        at.switch_page('diagnosis.py').run()
        self.assertFalse(at.exception)
        self.assertEqual(at.metric[0].value, '24 / 130')

    def test_minimum_credit_is_hard_constraint(self):
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file('app.py', default_timeout=30).run()
        use_saved_schedule(at)
        minimum_key = next(x.key for x in at.number_input if x.key.startswith('minimum_'))
        maximum_key = next(x.key for x in at.number_input if x.key.startswith('target_'))
        at.number_input(key=minimum_key).set_value(20).run()
        at.number_input(key=maximum_key).set_value(18).run()
        at.button(key='build_schedule').click().run()
        self.assertFalse(at.exception)
        self.assertTrue(at.error)


if __name__ == '__main__':
    unittest.main(verbosity=2)
