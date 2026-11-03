from test_fixtures import use_saved_schedule
import datetime
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from database import create_user, get_user, save_data, load_data, delete_user, student_login, register_student_id
from configure_api import save_key


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'test.db'
        self.env = patch.dict(os.environ, {'GRADUATION_DB_PATH': str(self.path)})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_users_are_isolated_and_survive_new_connections(self):
        a, b = create_user('같은별명'), create_user('같은별명')
        self.assertNotEqual(a, b)
        save_data(a, 'diagnosis', {'rows': [{'course_id': 'CS101', 'grade': 'P'}]})
        self.assertEqual(load_data(a, 'diagnosis')['rows'][0]['grade'], 'P')
        self.assertIsNone(load_data(b, 'diagnosis'))
        save_data(b, 'diagnosis', {'rows': []})
        self.assertTrue(load_data(a, 'diagnosis')['rows'])
        with closing(sqlite3.connect(self.path)) as db:
            self.assertNotIn(a, json.dumps(db.execute('SELECT * FROM users').fetchall()))

    def test_delete_cascades(self):
        a = create_user('학생')
        save_data(a, 'diagnosis', {'rows': []})
        delete_user(a)
        with self.assertRaises(ValueError):
            get_user(a)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM user_data').fetchone()[0], 0)

    def test_invalid_token_and_secret_fields_rejected(self):
        a = create_user('학생')
        for value in ['bad', a[:-1] + ('X' if a[-1] != 'X' else 'Y')]:
            with self.assertRaises(ValueError):
                load_data(value, 'schedule')
        with self.assertRaises(ValueError):
            save_data(a, 'schedule', {'widgets': {'excel_password': 'secret'}})
        with self.assertRaises(ValueError):
            save_data(a, 'schedule', {'api_key': 'secret'})

    def test_api_setup_preserves_other_settings(self):
        import tomllib
        path = Path(self.tmp.name) / 'secrets.toml'
        path.write_text('OPENAI_MODEL="example"\n[auth]\nclient_id="unchanged"\n', encoding='utf-8')
        save_key('test-key-one', path)
        save_key('test-key-two', path)
        data = tomllib.loads(path.read_text())
        self.assertEqual(data['OPENAI_API_KEY'], 'test-key-two')
        self.assertEqual(data['auth']['client_id'], 'unchanged')
        self.assertEqual(data['OPENAI_MODEL'], 'example')
        with self.assertRaises(ValueError):
            save_key('sk-잘못입력된키', path)
        self.assertEqual(tomllib.loads(path.read_text())['OPENAI_API_KEY'], 'test-key-two')

    def test_server_settings_environment(self):
        from server_settings import openai_settings
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'server-only-test', 'OPENAI_MODEL': 'test-model'}):
            self.assertEqual(openai_settings(), ('server-only-test', 'test-model'))

    def test_manual_summary_save_and_isolation(self):
        from database import save_credit_summary, load_credit_summary
        from credit_summary import calculate_summary
        token, other = create_user('학점입력'), create_user('다른사용자')
        payload = dict(rows=[{'구분':'전공 기초','요구 학점':28,'이수 완료':22,'수강신청 포함':28}], required=130, completed=118, including=130)
        save_credit_summary(token, payload)
        self.assertEqual(load_credit_summary(token), payload)
        self.assertIsNone(load_credit_summary(other))
        r = calculate_summary(payload['rows'], 130,118,130)
        self.assertEqual((r['remaining'],r['projected_remaining']), (12,0))
        with self.assertRaises(ValueError):
            calculate_summary([],130,118,100)

    def test_manual_summary_screen(self):
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file('app.py', default_timeout=30).run()
        at.switch_page('manual_graduation.py').run()
        self.assertFalse(at.exception)
        self.assertEqual(at.metric[0].value, '130학점')
        self.assertEqual(at.metric[1].value, '130학점')

    def test_graduation_views_share_summary_and_transcript(self):
        from streamlit.testing.v1 import AppTest
        from demo import demo_rules
        from graduation_state import summary_from_transcript
        payload = dict(rules=demo_rules(), rows=[{'course_id':'CS101','grade':'P'}, {'course_id':'CS102','grade':'IP'}], term=1, limit=18)
        projected = summary_from_transcript(payload)
        self.assertEqual((projected['completed'], projected['including']), (3,6))
        at = AppTest.from_file('app.py', default_timeout=30)
        at.session_state['graduation_transcript'] = payload
        at.session_state['graduation_summary'] = dict(rows=[], required=130, completed=118, including=130)
        at.run().switch_page('diagnosis.py').run()
        self.assertFalse(at.exception)
        self.assertEqual(at.metric[0].value, '118 / 130')
        self.assertTrue(any('115学点' in w.value or '115학점' in w.value for w in at.warning))
        at.switch_page('manual_graduation.py').run()
        self.assertFalse(at.exception)
        self.assertEqual(at.number_input(key='manual_completed').value, 118)
        at.number_input(key='manual_completed').set_value(120).run()
        at.switch_page('diagnosis.py').run()
        self.assertFalse(at.exception)
        self.assertEqual(at.metric[0].value, '120 / 130')
        at.switch_page('manual_graduation.py').run()
        at.button(key='summary_from_transcript').click().run()
        self.assertFalse(at.exception)
        self.assertEqual(at.number_input(key='manual_completed').value, 3)

    def test_schedule_save_reload_in_new_session(self):
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file('app.py', default_timeout=30).run()
        use_saved_schedule(at)
        at.text_input(key='student_id').set_value('20240001')
        at.button(key='student_login').click().run()
        self.assertFalse(at.exception)
        token = at.session_state['profile_token']
        self.assertEqual(at.radio(key='schedule_source').value, '저장한 강좌')
        at.time_input(key='earliest').set_value(datetime.time(10)).run()
        at.button(key='save_schedule').click().run()
        self.assertFalse(at.exception)
        payload = load_data(token, 'schedule')
        self.assertNotIn('department_name', payload['widgets'])
        self.assertNotIn('api_key', payload['widgets'])
        at2 = AppTest.from_file('app.py', default_timeout=30).run()
        at2.text_input(key='student_id').set_value('20240001')
        at2.button(key='student_login').click().run()
        self.assertFalse(at2.exception)
        self.assertEqual(at2.radio(key='schedule_source').value, '저장한 강좌')
        self.assertFalse(any(w.key == 'department_name' for w in at2.text_input))
        self.assertEqual(at2.time_input(key='earliest').value, datetime.time(10))
        at2.button(key='build_schedule').click().run()
        self.assertFalse(at2.exception)
        at2.button(key='disconnect_profile').click().run()
        self.assertFalse(at2.exception)
        self.assertNotIn('profile_token', at2.session_state)
        self.assertEqual(at2.radio(key='schedule_source').value, '엑셀 업로드')

    def test_saved_diagnosis_and_hidden_server_key(self):
        from streamlit.testing.v1 import AppTest
        token = student_login('20240002')
        from demo import demo_rules
        save_data(token, 'diagnosis', {'rules': demo_rules(), 'rows': [{'course_id': 'CS101', 'grade': 'P'}], 'term': 2, 'limit': 12})
        at = AppTest.from_file('app.py', default_timeout=30).run()
        at.text_input(key='student_id').set_value('20240002')
        at.button(key='student_login').click().run()
        with patch.dict(os.environ, {'OPENAI_API_KEY': 'hidden-server-test-key'}):
            at.switch_page('diagnosis.py').run()
            self.assertFalse(at.exception)
            self.assertEqual(at.metric[0].value, '3 / 130')
            self.assertEqual(at.slider(key='limit').value, 12)
            self.assertFalse(any(w.key in ('api_key', 'model') for w in at.text_input))
            self.assertFalse(any('hidden-server-test-key' in str(x.value) for x in at.caption))
            at.button(key='save_diagnosis').click().run()
            self.assertFalse(at.exception)
            self.assertNotIn('hidden-server-test-key', json.dumps(load_data(token, 'diagnosis')))

    def test_student_login_is_stable_and_legacy_data_can_be_linked(self):
        first = student_login('20240003')
        save_data(first, 'diagnosis', {'rows': []})
        second = student_login('20240003')
        self.assertEqual(get_user(first)['id'], get_user(second)['id'])
        self.assertEqual(load_data(second, 'diagnosis'), {'rows': []})
        self.assertIsNone(load_data(student_login('20240004'), 'diagnosis'))
        legacy = create_user('이전별명')
        save_data(legacy, 'diagnosis', {'rows': [{'course_id':'CS101','grade':'P'}]})
        register_student_id(legacy, '20240005')
        self.assertTrue(load_data(student_login('20240005'), 'diagnosis')['rows'])
        for invalid in ('', 'abc', '123', '2024-0001'):
            with self.assertRaises(ValueError):
                student_login(invalid)


if __name__ == '__main__':
    unittest.main(verbosity=2)
