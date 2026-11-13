import io
import unittest
from unittest.mock import patch

from openpyxl import Workbook

from excel_import import import_table, merge_imports, parse_meetings, read_tables
from scheduler import solve

HEADERS = ['', '개설학년(반)', '교과구분', '영어강의', '교과목명', '수강번호', '시간', '학점', '교수명', '시간 및 요일', '강의실']


def row(name, number, time, credits=3, category='전공'):
    return ['', '2학년', category, 'N', name, number, '3', str(credits), '교수', time, '101']


class ExcelTests(unittest.TestCase):
    def test_school_header_and_grouping(self):
        r = import_table([HEADERS, row('자료구조', '10001', '월1,2'), row('자료구조', '10002', '화1,2')])
        self.assertEqual(len(r['offerings']), 2)
        self.assertEqual(len(r['rules']['catalog']), 1)
        self.assertFalse(r['has_department'])
        self.assertFalse(r['has_course_ids'])
        self.assertEqual(r['rules']['catalog'][0]['category'], '전공선택')
        self.assertEqual(r['rules']['required_courses'], [])

    def test_periods_and_half_periods(self):
        self.assertEqual(parse_meetings('수2,3'), [dict(day='수', start='10:00', end='12:00')])
        self.assertEqual(parse_meetings('월1A-2A/수5B-6B'), [dict(day='월', start='09:00', end='10:30'), dict(day='수', start='13:30', end='15:00')])
        self.assertEqual(parse_meetings('화1,2', first_start='08:00', period_minutes=50)[0]['end'], '09:40')

    def test_clock_times(self):
        self.assertEqual(parse_meetings('월요일 09:00~10:30 / 수요일 14:00~15:30'),
                         [dict(day='월', start='09:00', end='10:30'), dict(day='수', start='14:00', end='15:30')])

    def test_skipped_rows_are_visible(self):
        r = import_table([HEADERS, row('정상', '1', '월1,2'), row('온라인', '2', ''), row('주말', '3', '토2,3'), row('시간오류', '4', '15'), row('학점오류', '5', '월1', 'nan')])
        self.assertEqual(r['source_rows'], 5)
        self.assertEqual(len(r['offerings']), 1)
        self.assertEqual(len(r['skipped']), 4)

    def test_invalid_file_and_missing_header(self):
        with self.assertRaises(ValueError):
            read_tables(b'not excel')
        with self.assertRaises(ValueError):
            import_table([['이름', '숫자']])

    def test_encrypted_password_required(self):
        with patch('msoffcrypto.OfficeFile') as office:
            office.return_value.is_encrypted.return_value = True
            with self.assertRaisesRegex(ValueError, '암호'):
                read_tables(b'\xd0\xcf\x11\xe0' + b'\0' * 20)

    def test_header_after_title(self):
        r = import_table([['학교 시간표'], [], HEADERS, row('필수', '1', '월1', category='전공필수')])
        self.assertEqual(len(r['rules']['required_courses']), 1)

    def test_minimum_maximum_and_top_three(self):
        r = import_table([HEADERS, row('A', '1', '월1'), row('A', '2', '화1'),
                          row('B', '3', '월2'), row('B', '4', '화2'), row('C', '5', '수1')])
        result = solve(r['rules'], r['offerings'], [], [], 9, 0, target=9, minimum_credits=6, min_free_days=0)
        self.assertEqual(len(result['plans']), 3)
        self.assertTrue(all(6 <= p['credits'] <= 9 for p in result['plans']))
        signatures = [tuple(sorted(s['section_id'] for s in p['sections'])) for p in result['plans']]
        self.assertEqual(len(set(signatures)), 3)
        self.assertEqual([p['score'] for p in result['plans']], sorted([p['score'] for p in result['plans']], reverse=True))
        impossible = solve(r['rules'], r['offerings'], [], [], 9, 0, target=9, minimum_credits=9, min_free_days=5)
        self.assertEqual(impossible['plans'], [])
        with self.assertRaises(ValueError):
            solve(r['rules'], r['offerings'], [], [], 9, 0, target=6, minimum_credits=9)

    def test_candidate_filter(self):
        r = import_table([HEADERS, row('A', '1', '월1'), row('B', '2', '월2')])
        cid = r['rules']['catalog'][0]['id']
        result = solve(r['rules'], r['offerings'], [], [], 9, 0, target=9, minimum_credits=3, candidate_ids=[cid])
        self.assertTrue(all(s['course_id'] == cid for p in result['plans'] for s in p['sections']))

    def test_mixed_schedule_requires_both_categories_and_respects_conflicts(self):
        major = import_table([HEADERS, row('전공 A', '1', '월1'), row('전공 B', '2', '화1')])
        liberal = import_table([HEADERS, row('교양 A', '3', '월1', category='')], default_category='교양')
        rules, offerings = merge_imports(major, liberal)
        result = solve(rules, offerings, [], [], 6, 0, target=6, minimum_credits=6, mixed_schedule=True)
        self.assertEqual([{s['section_id'] for s in p['sections']} for p in result['plans']], [{'2', '3'}])
        result = solve(rules, offerings, [], [], 6, 0, target=6, minimum_credits=6,
                       mixed_schedule=True, off_days=['화'])
        self.assertEqual(result['plans'], [])

    def test_timed_virtual_still_conflicts_and_unmarked_blank_time_is_excluded(self):
        r = import_table([HEADERS, row('전공', '1', '월1'),
                          row('학내가상 강좌', '2', '학내가상 / 월1', category='교양'),
                          row('시간 미기재', '3', '')])
        self.assertEqual(len(r['skipped']), 1)
        self.assertTrue(r['offerings'][1]['virtual'])
        self.assertEqual(r['offerings'][1]['meetings'], r['offerings'][0]['meetings'])
        result = solve(r['rules'], r['offerings'], [], [], 6, 0, target=6, minimum_credits=6, liberal_count=1)
        self.assertEqual(result['plans'], [])


def excel_upload(rows):
    book = Workbook()
    for values in rows:
        book.active.append(values)
    workbook = io.BytesIO()
    book.save(workbook)
    book.close()
    return workbook


class ExcelUITests(unittest.TestCase):
    def test_excel_upload_to_ranked_results(self):
        from streamlit.testing.v1 import AppTest

        rows = [HEADERS] + [row(chr(65+i), str(i), f'{day}{1+i//5}') for i, day in enumerate(['월', '화', '수', '목', '금', '월', '화', '수'])]
        other_year_section = row('A', '99', '목1')
        other_year_section[1] = '3학년(1반)'
        unknown_year_section = row('B', '100', '금1')
        unknown_year_section[1] = ''
        workbook = excel_upload([*rows, other_year_section, unknown_year_section])

        # AppTest supplies the upload bytes without using the browser control.
        with patch('streamlit.file_uploader', side_effect=lambda *args, key, **kwargs: {
            'schedule_excel_major': workbook,
        }.get(key)):
            at = AppTest.from_file('app.py', default_timeout=30).run()
            self.assertFalse(at.exception)
            self.assertFalse(any(x.key.startswith('candidates_') for x in at.multiselect))
            self.assertTrue(any('학부 학사 행정 → 수업 → 수업 시간표 조회' in x.value for x in at.markdown))
            years = next(widget for widget in at.multiselect if widget.label == '추천에 포함할 학년')
            self.assertEqual(years.options, ['전체 학년', '2학년', '3학년'])
            years.select(2).run()
            at.button(key='build_schedule').click().run()
            self.assertFalse(at.exception)
            self.assertFalse(at.error)
            plans = at.session_state['schedule_result'][1]['plans']
            self.assertEqual(len(plans), 3)
            self.assertTrue(all(15 <= p['credits'] <= 18 for p in plans))
            self.assertTrue(all(section['year'] == '2학년' for plan in plans for section in plan['sections']))
            summary = next(df.value for df in at.dataframe if '순위' in df.value.columns)
            self.assertEqual(list(summary['순위']), [1, 2, 3])
            next(w for w in at.multiselect if w.label == '추천에 포함할 학년').select(0).run()
            with patch('scheduler.solve', wraps=solve) as solve_call:
                at.button(key='build_schedule').click().run()
            self.assertFalse(at.exception)
            self.assertIsNone(solve_call.call_args.kwargs['candidate_ids'])
            self.assertTrue({'99', '100'} <= {
                section['section_id'] for section in solve_call.call_args.kwargs['offerings']
            })

    def test_dual_upload_with_year_filter(self):
        from streamlit.testing.v1 import AppTest

        major = excel_upload([HEADERS, row('전공 A', '1', '월1'), row('전공 B', '2', '화1')])
        liberal_row = row('교양 A', '3', '월1', category='')
        liberal_row[1] = ''
        liberal = excel_upload([HEADERS, liberal_row])
        uploads = {'schedule_excel_major': major, 'schedule_excel_liberal': liberal}
        with patch('streamlit.file_uploader', side_effect=lambda *args, key, **kwargs: uploads.get(key)):
            at = AppTest.from_file('app.py', default_timeout=30).run()
            self.assertFalse(at.exception)
            next(w for w in at.multiselect if w.label == '추천에 포함할 학년').select(2).run()
            next(w for w in at.number_input if w.key.startswith('minimum_')).set_value(6).run()
            at.button(key='build_schedule').click().run()
            self.assertFalse(at.exception)
            self.assertFalse(at.error)
            plans = at.session_state['schedule_result'][1]['plans']
            self.assertEqual([{s['section_id'] for s in p['sections']} for p in plans], [{'2', '3'}])

    def test_named_course_virtual_credits_and_liberal_quota(self):
        from streamlit.testing.v1 import AppTest

        headers = [*HEADERS, '학수번호']
        name = '컴퓨팅 사고와 AI with 파이썬'
        virtual = row(name, '3', '학내가상', category='교양')
        virtual[1] = ''
        major = excel_upload([headers, [*row('전공 A', '1', '월1'), 'A'],
                              [*row('전공 B', '2', '화1'), 'B']])
        liberal = excel_upload([headers, [*virtual, 'C'], [*virtual[:5], '4', *virtual[6:], 'D'],
                                [*row('교양 B', '5', '월2', category='교양'), 'E']])
        uploads = {'schedule_excel_major': major, 'schedule_excel_liberal': liberal}
        with patch('streamlit.file_uploader', side_effect=lambda *args, key, **kwargs: uploads.get(key)):
            at = AppTest.from_file('app.py', default_timeout=30).run()
            at.text_input(key='preference_text').set_value('컴퓨팅 사고와 ai with 파이썬수업은 한개만 포함')
            at.button(key='apply_preferences').click().run()
            self.assertFalse(at.exception)
            self.assertTrue(any('정확히 한 분반' in notice.value for notice in at.info))
            next(w for w in at.multiselect if w.label == '추천에 포함할 학년').select(2)
            next(w for w in at.number_input if w.key.startswith('minimum_')).set_value(9)
            next(w for w in at.number_input if w.label == '포함할 교양 과목 수').set_value(2)
            at.button(key='build_schedule').click().run()
            self.assertFalse(at.exception)
            self.assertFalse(at.error)
            plans = at.session_state['schedule_result'][1]['plans']
            self.assertTrue(plans)
            for plan in plans:
                self.assertEqual(plan['liberal_count'], 2)
                self.assertEqual(sum(s.get('virtual', False) for s in plan['sections']), 1)
                self.assertGreaterEqual(plan['credits'], 9)
            self.assertTrue(any('학내가상' in table.value.get('시간', []).to_string()
                                for table in at.dataframe if '시간' in table.value))
            at.button(key='clear_choice').click().run()
            next(w for w in at.checkbox if w.label == '교양 포함').uncheck()
            next(w for w in at.number_input if w.key.startswith('minimum_')).set_value(6)
            at.button(key='build_schedule').click().run()
            self.assertFalse(at.error)
            plans = at.session_state['schedule_result'][1]['plans']
            self.assertEqual([{s['section_id'] for s in p['sections']} for p in plans], [{'1', '2'}])


if __name__ == '__main__':
    unittest.main(verbosity=2)
