import copy
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from required_courses import apply_required_courses, validate_rows
from database import student_login, load_required_courses
from demo import demo_rules

ROWS = [{'과목':'자료구조','학수번호':'CS201','학점':3,'구분':'전공필수'}]


class RequiredCourseTests(unittest.TestCase):
    def test_apply_existing_and_unknown(self):
        rules = apply_required_courses(demo_rules(),ROWS,replace=True)
        self.assertEqual(rules['required_courses'],['CS201'])
        self.assertEqual(len(rules['catalog']),len(demo_rules()['catalog']))
        new = apply_required_courses(rules,[{'과목':'신규 필수','학수번호':None,'학점':2,'구분':'교양'}])
        self.assertEqual(len(new['required_courses']),2)
        bad = copy.deepcopy(ROWS)
        bad[0]['학점'] = None
        validate_rows(bad,allow_missing=True)
        with self.assertRaises(ValueError):
            apply_required_courses(rules,bad)
        bad[0]['학점'] = 4
        with self.assertRaises(ValueError):
            apply_required_courses(rules,bad)

    def test_manual_entry_save_and_diagnosis(self):
        from streamlit.testing.v1 import AppTest
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{'GRADUATION_DB_PATH':str(Path(tmp)/'test.db')}):
            token = student_login('20240020')
            at = AppTest.from_file('app.py',default_timeout=30)
            at.session_state['profile_token']=token
            at.session_state['required_base']=copy.deepcopy(ROWS)
            at.run().switch_page('diagnosis.py').run()
            self.assertFalse(at.exception)
            self.assertFalse(any(w.key in ('graduation_screenshot','required_screenshot') for w in at.get('file_uploader')))
            self.assertEqual(load_required_courses(token),ROWS)
            self.assertTrue(any(m.label=='미이수 지정 필수' and m.value=='1과목' for m in at.metric))
            self.assertEqual(at.radio(key='source').value,'직접 입력')


if __name__=='__main__':
    unittest.main(verbosity=2)
