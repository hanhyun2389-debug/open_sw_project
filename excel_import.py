"""Read school course exports, including password-protected Office workbooks."""
import hashlib
import io
import re
import zipfile

from scheduler import DAYS, minutes, validate_offerings

ALIASES = {
    'name': ['교과목명', '과목명', '강좌명', 'name'],
    'section': ['수강번호', '분반번호', '분반', 'section_id'],
    'credits': ['학점', '이수학점', 'credits'],
    'time': ['시간및요일', '요일및시간', '강의시간', '수업시간', 'time'],
    'category': ['교과구분', '이수구분', '구분', 'category'],
    'year': ['개설학년(반)', '개설학년', '학년'],
    'department': ['개설학과', '학과', '학과명', 'department'],
    'instructor': ['교수명', '담당교수', '교수', 'instructor'],
    'room': ['강의실', 'room'],
    'course': ['학수번호', '교과목코드', '과목코드', 'course_id'],
}


def clean(value):
    if value is None:
        return ''
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def read_tables(raw, password=''):
    if not isinstance(raw, bytes):
        raw = bytes(raw)
    if len(raw) > 20 * 1024 * 1024:
        raise ValueError('엑셀은 20MB 이하로 업로드해주세요.')
    data = io.BytesIO(raw)
    if raw.startswith(b'\xd0\xcf\x11\xe0'):
        import msoffcrypto
        try:
            office = msoffcrypto.OfficeFile(data)
            if office.is_encrypted():
                if not password:
                    raise ValueError('암호화된 엑셀입니다. 파일 열기 암호를 입력하세요.')
                output = io.BytesIO()
                office.load_key(password=password)
                office.decrypt(output)
                raw = output.getvalue()
        except ValueError:
            raise
        except Exception:
            raise ValueError('엑셀을 열 수 없습니다. 파일 열기 암호와 파일 형식을 확인하세요.') from None
    if raw.startswith(b'PK'):
        import openpyxl
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                if sum(i.file_size for i in archive.infolist()) > 100 * 1024 * 1024:
                    raise ValueError('압축 해제 크기가 너무 큰 엑셀입니다.')
            book = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
            tables = {}
            for sheet in book:
                if sheet.max_row and sheet.max_row > 30000:
                    raise ValueError('시트당 30,000행 이하의 파일을 사용하세요.')
                tables[sheet.title] = [[clean(c) for c in r] for r in sheet.iter_rows(values_only=True)]
            book.close()
            return tables
        except ValueError:
            raise
        except Exception:
            raise ValueError('XLSX 데이터를 읽지 못했습니다. 정상 엑셀 파일인지 확인하세요.') from None
    if raw.startswith(b'\xd0\xcf\x11\xe0'):
        import xlrd
        try:
            book = xlrd.open_workbook(file_contents=raw)
            tables = {sheet.name: [[clean(c) for c in sheet.row_values(i)] for i in range(sheet.nrows)] for sheet in book.sheets()}
            book.release_resources()
            return tables
        except Exception:
            raise ValueError('XLS 데이터를 읽지 못했습니다. 암호를 해제한 XLSX로 저장해 다시 업로드하세요.') from None
    raise ValueError('지원하는 엑셀 형식이 아닙니다. XLS 또는 XLSX로 저장해주세요.')


def parse_meetings(text, first_start='09:00', period_minutes=60):
    """Period boundaries are configurable, never inferred from the university name."""
    text = re.sub(r'\s+', '', clean(text)).replace('요일', '').replace('교시', '')
    if not text:
        raise ValueError('시간 미기재')
    if re.search('[토일]', text):
        raise ValueError('주말 수업 (현재 월~금 시간표만 지원)')
    base = minutes(first_start)
    if period_minutes < 20 or period_minutes > 120 or period_minutes % 2:
        raise ValueError('교시 간격은 20~120 사이의 짝수여야 합니다.')
    def clock(value):
        if not 0 <= value < 1440:
            raise ValueError('교시 환산 시간이 24시 범위를 벗어남')
        return f'{value//60:02}:{value%60:02}'
    parts = re.findall(r'([월화수목금])([^월화수목금]+)', text)
    if not parts:
        raise ValueError('요일을 확인할 수 없음')
    consumed = ''.join(d + t for d, t in parts)
    if re.sub(r'[/;|]', '', consumed) != re.sub(r'[/;|]', '', text):
        raise ValueError('해석할 수 없는 시간 표기')
    meetings = []
    for day, expression in parts:
        expression = expression.strip('/;|,')
        explicit = re.fullmatch(r'(\d{1,2}:\d{2})[~\-–](\d{1,2}:\d{2})', expression)
        if explicit:
            start, end = (f'{int(t.split(":")[0]):02}:{t.split(":")[1]}' for t in explicit.groups())
            if minutes(start) >= minutes(end):
                raise ValueError('종료 시간이 시작 시간보다 빠름')
            meetings.append(dict(day=day, start=start, end=end))
            continue
        # A/B denotes the first/second half of each configured period.
        for token in expression.split(','):
            match = re.fullmatch(r'(\d+)([AB]?)(?:[~\-–](\d+)([AB]?))?', token.upper())
            if not match:
                raise ValueError('해석할 수 없는 교시 표기')
            first, half, last, last_half = match.groups()
            first, last = int(first), int(last or first)
            last_half = last_half if match.group(3) else half
            if first < 1 or last < first or (bool(half) != bool(last_half)):
                raise ValueError('교시 범위 오류')
            start = base + (first - 1) * period_minutes + (period_minutes//2 if half == 'B' else 0)
            end = base + (last - 1) * period_minutes + (period_minutes//2 if last_half == 'A' else period_minutes)
            if end <= start:
                raise ValueError('교시 범위 오류')
            meetings.append(dict(day=day, start=clock(start), end=clock(end)))
    meetings.sort(key=lambda m: (DAYS.index(m['day']), m['start']))
    merged = []
    for meeting in meetings:
        if merged and merged[-1]['day'] == meeting['day'] and minutes(meeting['start']) <= minutes(merged[-1]['end']):
            merged[-1]['end'] = max(merged[-1]['end'], meeting['end'])
        else:
            merged.append(meeting.copy())
    return merged


def import_table(rows, term=1, department='업로드 과목', first_start='09:00', period_minutes=60):
    mapping, header_index = {}, None
    for i, row in enumerate(rows[:30]):
        normalized = [re.sub(r'\s+', '', clean(c)) for c in row]
        found = {key: next((normalized.index(alias) for alias in aliases if alias in normalized), None) for key, aliases in ALIASES.items()}
        if all(found[k] is not None for k in ('name', 'section', 'credits', 'time')):
            mapping, header_index = found, i
            break
    if header_index is None:
        raise ValueError('교과목명, 수강번호, 학점, 시간 및 요일 열을 찾지 못했습니다. 표 머리글을 확인하세요.')
    catalog, sections, skipped, preview, seen = {}, [], [], [], set()
    for row_index, row in enumerate(rows[header_index + 1:], header_index + 2):
        def get(key):
            index = mapping.get(key)
            return clean(row[index]) if index is not None and index < len(row) else ''
        if not any(clean(v) for v in row):
            continue
        name, sid, raw_category = get('name'), get('section'), get('category')
        try:
            if not name or not sid:
                raise ValueError('과목명 또는 수강번호 없음')
            credits = float(get('credits'))
            if not 0 < credits <= 30:
                raise ValueError('학점은 0 초과 30 이하여야 함')
            meetings = parse_meetings(get('time'), first_start, period_minutes)
            if sid in seen:
                raise ValueError('중복 수강번호: 한 강좌의 시간은 같은 셀에 함께 표기해주세요')
        except (ValueError, TypeError) as exc:
            skipped.append({'엑셀 행': row_index, '과목명': name, '수강번호': sid, '제외 사유': str(exc)})
            continue
        category = raw_category if raw_category in ('전공필수', '전공선택', '교양', '일반선택') else ('전공선택' if '전공' in raw_category else '일반선택')
        # The provided export has section IDs but no canonical course IDs.
        cid = get('course') or 'X' + hashlib.sha256(f'{name}|{credits}|{raw_category}|{get("department")}'.encode()).hexdigest()[:12]
        if cid in catalog and (catalog[cid]['name'] != name or catalog[cid]['credits'] != credits):
            raise ValueError(f'{row_index}행: 같은 학수번호의 과목명·학점이 다릅니다.')
        catalog[cid] = dict(id=cid, name=name, credits=credits, category=category, area='업로드 교양' if category == '교양' else '',
                            terms=[term], prerequisites=[], year=get('year'), department=get('department'), source_category=raw_category)
        sections.append(dict(section_id=sid, course_id=cid, term=term, meetings=meetings,
                             instructor=get('instructor'), room=get('room'), source_time=get('time')))
        seen.add(sid)
        preview.append({'학수번호': cid, '수강번호': sid, '과목명': name, '학점': credits, '구분': raw_category, '학년': get('year'), '학과': get('department'), '원본 시간': get('time'),
                        '환산 시간': ' / '.join(f"{m['day']} {m['start']}~{m['end']}" for m in meetings)})
    if not sections:
        raise ValueError('시간을 읽을 수 있는 강좌가 없습니다. 요일·교시 표기를 확인하세요.')
    rules = dict(department=department, cohort='엑셀 개설 강좌', total_credits=130, category_minimums={},
                 area_minimums={'업로드 교양': 0}, required_courses=[cid for cid, c in catalog.items() if c['category'] == '전공필수'], catalog=list(catalog.values()))
    validate_offerings(sections, catalog)
    return dict(rules=rules, offerings=sections, skipped=skipped, preview=preview,
                has_department=mapping.get('department') is not None, has_course_ids=mapping.get('course') is not None,
                source_rows=sum(bool(any(clean(v) for v in row)) for row in rows[header_index+1:]))
