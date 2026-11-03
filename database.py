"""SQLite user workspaces authenticated by a random, private recovery capability."""
from contextlib import contextmanager
import hashlib
import json
import os
import re
from pathlib import Path
import secrets
import sqlite3
import uuid

DEFAULT_DB = Path(__file__).resolve().parent / 'data' / 'graduation.db'


def initialize():
    with connection():
        pass


@contextmanager
def connection():
    path = Path(os.environ.get('GRADUATION_DB_PATH', str(DEFAULT_DB)))
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    try:
        db.executescript('''
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY, display_name TEXT NOT NULL,
                recovery_hash TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS user_data (
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                kind TEXT NOT NULL CHECK(kind IN ('schedule', 'diagnosis')),
                payload TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (user_id, kind)
            );
            CREATE TABLE IF NOT EXISTS credit_summaries (
                user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                payload TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS user_sessions (
                token_hash TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS screenshot_drafts (
                user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                payload TEXT NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS required_course_lists (
                user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                payload TEXT NOT NULL
            );
        ''')
        if 'student_id' not in {r['name'] for r in db.execute('PRAGMA table_info(users)')}:
            db.execute('ALTER TABLE users ADD COLUMN student_id TEXT')
        db.execute('CREATE UNIQUE INDEX IF NOT EXISTS users_student_id ON users(student_id)')
        yield db
        db.commit()
    finally:
        db.close()


def digest(token):
    if not isinstance(token, str) or not token.startswith('gn_') or len(token) != 46:
        raise ValueError('유효한 사용자 저장 코드를 입력하세요.')
    return hashlib.sha256(token.encode()).hexdigest()


def owner(db, token):
    row = db.execute('''SELECT id, display_name, student_id FROM users WHERE recovery_hash = ?
                        OR id IN (SELECT user_id FROM user_sessions WHERE token_hash = ?)''',
                     (digest(token), digest(token))).fetchone()
    if row is None:
        raise ValueError('사용자 저장 코드를 확인하세요.')
    return dict(row)


def create_user(display_name):
    if not isinstance(display_name, str) or not 1 <= len(display_name.strip()) <= 40:
        raise ValueError('사용자 별명을 1~40자로 입력하세요.')
    token = 'gn_' + secrets.token_urlsafe(32)
    with connection() as db:
        db.execute('INSERT INTO users(id, display_name, recovery_hash) VALUES (?, ?, ?)',
                   (uuid.uuid4().hex, display_name.strip(), digest(token)))
    return token


def get_user(token):
    with connection() as db:
        return owner(db, token)


def validate_student_id(student_id):
    if not isinstance(student_id, str) or not re.fullmatch(r'[0-9]{6,15}', student_id.strip()):
        raise ValueError('학번은 숫자 6~15자리로 입력하세요.')
    return student_id.strip()


def student_login(student_id):
    """Convenience lookup only: student number is not proof of identity."""
    student_id = validate_student_id(student_id)
    token = 'gn_' + secrets.token_urlsafe(32)
    with connection() as db:
        db.execute('INSERT OR IGNORE INTO users(id, display_name, recovery_hash, student_id) VALUES(?,?,?,?)',
                   (uuid.uuid4().hex, student_id, digest('gn_' + secrets.token_urlsafe(32)), student_id))
        row = db.execute('SELECT id FROM users WHERE student_id=?', (student_id,)).fetchone()
        db.execute('INSERT INTO user_sessions(token_hash,user_id) VALUES(?,?)', (digest(token), row['id']))
    return token


def register_student_id(token, student_id):
    student_id = validate_student_id(student_id)
    with connection() as db:
        user = owner(db, token)
        taken = db.execute('SELECT id FROM users WHERE student_id=?', (student_id,)).fetchone()
        if taken and taken['id'] != user['id']:
            raise ValueError('이미 사용 중인 학번입니다. 기존 정보와 자동으로 합치지 않습니다.')
        db.execute('UPDATE users SET student_id=?, display_name=? WHERE id=?', (student_id, student_id, user['id']))


def save_data(token, kind, payload):
    if kind not in ('schedule', 'diagnosis') or not isinstance(payload, dict):
        raise ValueError('저장할 정보의 종류를 확인하세요.')
    # Only explicitly prepared app data is accepted; never dump session_state.
    allowed = {'schedule': {'rules', 'offerings', 'widgets'}, 'diagnosis': {'rules', 'rows', 'term', 'limit'}}
    if set(payload) - allowed[kind]:
        raise ValueError('허용되지 않은 저장 항목입니다.')
    forbidden = {'api_key', 'openai_api_key', 'password', 'excel_password', 'profile_token', 'recovery_code'}
    def check(value):
        if isinstance(value, dict):
            if any(str(k).lower() in forbidden for k in value):
                raise ValueError('비밀 정보는 사용자 DB에 저장할 수 없습니다.')
            for v in value.values():
                check(v)
        elif isinstance(value, list):
            for v in value:
                check(v)
    check(payload)
    encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False)
    if len(encoded.encode()) > 15 * 1024 * 1024:
        raise ValueError('저장 정보는 15MB 이하여야 합니다.')
    with connection() as db:
        user = owner(db, token)
        db.execute('''INSERT INTO user_data(user_id, kind, payload) VALUES (?, ?, ?)
                      ON CONFLICT(user_id, kind) DO UPDATE SET payload=excluded.payload, updated_at=CURRENT_TIMESTAMP''',
                   (user['id'], kind, encoded))


def load_data(token, kind):
    with connection() as db:
        user = owner(db, token)
        row = db.execute('SELECT payload FROM user_data WHERE user_id=? AND kind=?', (user['id'], kind)).fetchone()
        return json.loads(row['payload']) if row else None


def delete_user(token):
    with connection() as db:
        user = owner(db, token)
        db.execute('DELETE FROM users WHERE id=?', (user['id'],))


def save_credit_summary(token, payload):
    from credit_summary import calculate_summary
    calculate_summary(payload['rows'], payload['required'], payload['completed'], payload['including'])
    data = {k: payload[k] for k in ('rows', 'required', 'completed', 'including')}
    with connection() as db:
        user = owner(db, token)
        db.execute('''INSERT INTO credit_summaries(user_id,payload) VALUES(?,?)
                      ON CONFLICT(user_id) DO UPDATE SET payload=excluded.payload, updated_at=CURRENT_TIMESTAMP''',
                   (user['id'], json.dumps(data, ensure_ascii=False, allow_nan=False)))


def load_credit_summary(token):
    with connection() as db:
        user = owner(db, token)
        row = db.execute('SELECT payload FROM credit_summaries WHERE user_id=?', (user['id'],)).fetchone()
        return json.loads(row['payload']) if row else None


def save_screenshot_draft(token, payload):
    from screenshot_import import validate_extraction
    validate_extraction(payload)
    with connection() as db:
        user = owner(db, token)
        db.execute('''INSERT INTO screenshot_drafts(user_id,payload) VALUES(?,?)
                      ON CONFLICT(user_id) DO UPDATE SET payload=excluded.payload, updated_at=CURRENT_TIMESTAMP''',
                   (user['id'], json.dumps(payload, ensure_ascii=False, allow_nan=False)))


def load_screenshot_draft(token):
    with connection() as db:
        user = owner(db, token)
        row = db.execute('SELECT payload FROM screenshot_drafts WHERE user_id=?', (user['id'],)).fetchone()
        return json.loads(row['payload']) if row else None


def clear_screenshot_draft(token):
    with connection() as db:
        user = owner(db, token)
        db.execute('DELETE FROM screenshot_drafts WHERE user_id=?', (user['id'],))


def save_required_courses(token, rows):
    from required_courses import validate_rows
    if rows != []:
        validate_rows(rows, allow_missing=True)
    with connection() as db:
        user = owner(db, token)
        db.execute('''INSERT INTO required_course_lists(user_id,payload) VALUES(?,?)
                      ON CONFLICT(user_id) DO UPDATE SET payload=excluded.payload''',
                   (user['id'], json.dumps(rows, ensure_ascii=False, allow_nan=False)))


def load_required_courses(token):
    with connection() as db:
        user = owner(db, token)
        row = db.execute('SELECT payload FROM required_course_lists WHERE user_id=?', (user['id'],)).fetchone()
        return json.loads(row['payload']) if row else None
