"""One-time administrator setup. The key is read without terminal echo."""
import getpass
import json
from pathlib import Path
import re
import tomllib


def save_key(key, path=None):
    if not isinstance(key, str) or not key.strip() or '\n' in key or '\r' in key:
        raise ValueError('올바른 API 키를 입력하세요.')
    from server_settings import key_format_error
    if key_format_error(key.strip()):
        raise ValueError('API 키에 한글·공백·따옴표가 섞여 있습니다. 키 문자열만 붙여넣어주세요.')
    path = Path(path) if path else Path(__file__).resolve().parent / '.streamlit' / 'secrets.toml'
    original = path.read_text(encoding='utf-8-sig') if path.exists() else ''
    tomllib.loads(original)  # Do not overwrite a broken configuration.
    lines = original.splitlines()
    boundary = next((i for i, line in enumerate(lines) if line.strip().startswith('[')), len(lines))
    prefix = [line for line in lines[:boundary] if not re.match(r'^\s*OPENAI_API_KEY\s*=', line)]
    updated = '\n'.join(prefix + ['OPENAI_API_KEY = ' + json.dumps(key.strip())] + lines[boundary:]) + '\n'
    tomllib.loads(updated)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(updated, encoding='utf-8')
    temp.replace(path)


if __name__ == '__main__':
    try:
        save_key(getpass.getpass('관리자 OpenAI API 키 (화면에 표시되지 않음): '))
        print('서버 설정에 저장했습니다. 앱을 재시작하세요. 사용자에게 키 입력을 요청하지 않습니다.')
    except ValueError:
        print('키 저장 실패: 영문 API 키 문자열만 입력해주세요. 명령어나 설명, 한글, 공백, 따옴표를 포함하면 안 됩니다. 기존 설정은 유지했습니다.')
        raise SystemExit(1)
    except OSError:
        print('설정 저장 실패: secrets.toml의 쓰기 권한을 확인하세요.')
        raise SystemExit(1)
