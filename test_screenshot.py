import copy
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from screenshot_import import extract_screenshot, validate_extraction
from database import student_login, save_screenshot_draft, load_screenshot_draft, load_credit_summary

EXTRACTED = dict(required=130, completed=118, including=130, warnings=[], rows=[
    {'구분': '전공 기초', '요구 학점':28, '이수 완료':22, '수강신청 포함':28},
    {'구분': '전공 필수', '요구 학점':0, '이수 완료':0, '수강신청 포함':0}])


class ScreenshotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {'GRADUATION_DB_PATH': str(Path(self.tmp.name)/'test.db')})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_api_schema_and_image_payload(self):
        from PIL import Image
        raw = io.BytesIO()
        Image.new('RGB', (10,10)).save(raw, format='PNG')
        response = {'status':'completed','output':[{'type':'message','content':[{'type':'output_text','text':json.dumps(EXTRACTED)}]}]}
        with patch('urllib.request.urlopen') as mock:
            mock.return_value.__enter__.return_value = io.StringIO(json.dumps(response))
            self.assertEqual(extract_screenshot(raw.getvalue(), 'test-key', 'test-model'), EXTRACTED)
            payload = json.loads(mock.call_args.args[0].data)
            self.assertFalse(payload['store'])
            self.assertTrue(payload['text']['format']['strict'])
            self.assertTrue(payload['input'][0]['content'][1]['image_url'].startswith('data:image/png;base64,'))
        with self.assertRaises(ValueError):
            extract_screenshot(b'not image', 'test-key', 'test-model')

    def test_nullable_draft_and_user_isolation(self):
        draft = copy.deepcopy(EXTRACTED)
        draft['completed'] = None
        a, b = student_login('20240011'), student_login('20240012')
        save_screenshot_draft(a, draft)
        self.assertIsNone(load_screenshot_draft(b))
        self.assertIsNone(load_screenshot_draft(a)['completed'])
        self.assertIsNone(load_credit_summary(a))
        draft['completed'] = -5
        with self.assertRaises(ValueError):
            validate_extraction(draft)

if __name__ == '__main__':
    unittest.main(verbosity=2)
