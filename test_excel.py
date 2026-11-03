import unittest
from unittest.mock import patch

from excel_import import import_table, parse_meetings, read_tables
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


class ExcelUITests(unittest.TestCase):
    def test_excel_upload_to_ranked_results(self):
        from streamlit.testing.v1 import AppTest
        class Upload:
            def getvalue(self):
                return b'fixture'
        rows = [HEADERS] + [row(chr(65+i), str(i), f'{day}{1+i//5}') for i, day in enumerate(['월', '화', '수', '목', '금', '월', '화', '수'])]
        # Headless AppTest does not simulate the upload browser control.
        # Replace only file transport and workbook decode; exercise actual import, widgets and solver.
        with patch('streamlit.file_uploader', return_value=Upload()), patch('excel_import.read_tables', return_value={'강좌': rows}):
            at = AppTest.from_file('app.py', default_timeout=30).run()
            self.assertFalse(at.exception)
            self.assertFalse(any(x.key.startswith('candidates_') for x in at.multiselect))
            at.button(key='build_schedule').click().run()
            self.assertFalse(at.exception)
            self.assertFalse(at.error)
            plans = at.session_state['schedule_result'][1]['plans']
            self.assertEqual(len(plans), 3)
            self.assertTrue(all(15 <= p['credits'] <= 18 for p in plans))
            summary = next(df.value for df in at.dataframe if '순위' in df.value.columns)
            self.assertEqual(list(summary['순위']), [1, 2, 3])


if __name__ == '__main__':
    unittest.main(verbosity=2)
