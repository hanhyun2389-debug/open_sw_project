import datetime
import hashlib
import json

import altair as alt
import pandas as pd
import streamlit as st

from engine import validate_rules
from excel_import import read_tables, import_table
from scheduler import DAYS, minutes, parse_preferences, solve, validate_offerings
from user_workspace import save_panel
from input_validation import restored_time, whole_credit

st.title('나에게 맞는 다음 학기 시간표', anchor=False)
st.caption('학교 엑셀을 올리고 이번 학기 필요한 학점과 최대 수강 학점을 입력해 추천 시간표를 비교하세요.')
saved_schedule = st.session_state.get('saved_schedule_data')
if saved_schedule:
    st.session_state.setdefault('schedule_source', '저장한 강좌')
    for key, value in saved_schedule.get('widgets', {}).items():
        if key in ('department_name', 'schedule_term') or key.startswith('candidates_'):
            continue
        if key in ('earliest', 'latest'):
            value = restored_time(value, datetime.time(9 if key == 'earliest' else 18))
        if key.startswith(('minimum_', 'target_')):
            value = whole_credit(value)
        st.session_state.setdefault(key, value)
with st.sidebar:
    sources = ['엑셀 업로드', '저장한 강좌']
    if st.session_state.get('schedule_source') not in sources:
        st.session_state['schedule_source'] = '저장한 강좌' if saved_schedule else '엑셀 업로드'
    source = st.radio('강좌 데이터', sources, index=0, key='schedule_source')
    if source == '엑셀 업로드':
        excel_file = st.file_uploader('학교 시간표 엑셀', type=['xlsx', 'xls'], key='schedule_excel')
        password = st.text_input('엑셀 열기 암호 (있을 때만)', type='password', key='excel_password')
        st.caption('교시 표기는 1교시 09:00, 교시 간격 60분 기준으로 읽습니다.')
imported = None
try:
    if source == '엑셀 업로드':
        if not excel_file:
            st.info('왼쪽에서 학교 시간표 XLSX 또는 XLS를 업로드하세요. 암호가 걸려 있으면 열기 암호도 입력해주세요.')
            st.stop()
        raw = excel_file.getvalue()
        cache_key = hashlib.sha256(raw + password.encode()).hexdigest()
        if st.session_state.get('excel_table_key') != cache_key:
            st.session_state['excel_tables'] = read_tables(raw, password)
            st.session_state['excel_table_key'] = cache_key
        tables = st.session_state['excel_tables']
        sheet = st.selectbox('엑셀 시트', list(tables), key='excel_sheet')
        imported = import_table(tables[sheet])
        rules, offerings = imported['rules'], imported['offerings']
    elif source == '저장한 강좌':
        if not saved_schedule:
            st.info('저장한 강좌가 없습니다. 학번으로 로그인해 저장 정보를 불러오거나 엑셀을 먼저 업로드해주세요.')
            st.stop()
        saved = st.session_state['saved_schedule_data']
        rules = validate_rules(saved['rules'])
        offerings = saved['offerings']
    catalog = {c['id']: c for c in rules['catalog']}
    validate_offerings(offerings, catalog)
except (ValueError, TypeError, UnicodeDecodeError) as exc:
    st.error(f'데이터 파일 확인: {exc}')
    st.stop()
data_id = hashlib.sha256(json.dumps([rules, offerings], sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]
if imported:
    st.success(f"엑셀 {imported['source_rows']:,}행 중 {len(offerings):,}개 분반을 읽었습니다. 제외 {len(imported['skipped']):,}행.")
    if not imported['has_department']:
        st.caption('파일에 포함된 전체 강좌에서 자동 추천합니다. 실제 수강 자격은 학교 수강 안내를 확인해주세요.')
    if not imported['has_course_ids']:
        st.caption('학수번호가 없어 같은 과목명·학점·교과구분을 같은 과목의 분반으로 묶습니다. 동명이과목은 원본에 학수번호를 추가해주세요.')
    st.caption('엑셀에는 선수과목 정보가 없으므로 확인하지 못합니다. 교시 환산은 원본 표와 대조해주세요. 암호는 파일에 저장하지 않습니다.')
    with st.expander('읽은 강좌와 제외된 행 확인'):
        st.dataframe(pd.DataFrame(imported['preview']), hide_index=True, alt='엑셀 강좌와 환산 시간')
        st.dataframe(pd.DataFrame(imported['skipped']), hide_index=True, alt='읽지 못한 행과 사유')
st.info('불러온 강좌 목록을 기준으로 시간표를 만듭니다.')

st.subheader('1. 이번 학기 학점')
defaults = []
left, right = st.columns(2)
for credit_key in (f'minimum_{data_id}', f'target_{data_id}'):
    if credit_key in st.session_state:
        st.session_state[credit_key] = whole_credit(st.session_state[credit_key])
with left:
    minimum_credits = st.number_input('이번 학기에 필요한 학점 (최소)', 0, 30, 15, 1, format='%d', key=f'minimum_{data_id}')
with right:
    target = st.number_input('최대로 들을 학점 (상한)', 0, 30, 18, 1, format='%d', key=f'target_{data_id}')
if minimum_credits is None or target is None:
    st.warning('이번 학기에 필요한 학점과 최대로 들을 학점을 모두 입력해주세요.')
    st.stop()
st.caption('예: 필요 15 · 최대 18이면 15~18학점 시간표만 추천합니다. 이 범위를 충족하지 못하면 부족한 시간표를 정상 추천으로 표시하지 않습니다.')
if imported and imported['has_department']:
    with st.expander('학과별 과목 찾기'):
        st.dataframe(pd.DataFrame([{'과목': c['name'], '학과': c.get('department', ''), '코드': c['id']} for c in catalog.values()]), hide_index=True, alt='학과별 과목 목록')
st.caption('전체 강좌를 자동으로 비교합니다. 이미 들은 과목은 아래 이수 완료 목록에 지정하면 제외됩니다.')
st.subheader('이수 정보 (선택)')
required = st.multiselect('아직 듣지 않은 필수 과목', rules['required_courses'],
    default=None if f'required_{data_id}' in st.session_state else [],
    format_func=lambda cid: f"{catalog[cid]['name']} ({cid}, {catalog[cid]['credits']}학점)", key=f'required_{data_id}')
completed = st.multiselect('이수 완료 과목 (재추천 방지·선수과목 확인)', list(catalog), default=None if f'completed_{data_id}' in st.session_state else defaults,
    format_func=lambda cid: f"{catalog[cid]['name']} ({cid})", key=f'completed_{data_id}')
st.caption('필수 과목 우선순위를 반영하려면 위 목록을 선택하세요. 엑셀의 “전공”을 임의로 “전공필수”로 간주하지 않습니다.')
required_major = sum(float(catalog[c]['credits']) for c in required if catalog[c]['category'] == '전공필수')
# This mode plans a single semester; unselected required courses can remain for later semesters.
total_remaining = max(target, sum(float(catalog[c]['credits']) for c in required))
major_remaining = required_major

st.subheader('2. 원하는 시간표 조건')
text = st.text_input('원하는 조건을 문장으로 입력', placeholder='금요일 공강, 하루 최대 3과목, 주 2일 공강', key='preference_text')
if st.button('문장 조건 반영', key='apply_preferences'):
    try:
        parsed = parse_preferences(text, catalog, offerings)
    except ValueError as exc:
        st.error(str(exc))
        parsed = {}
    if not (1 <= parsed.get('max_daily', 3) <= 10 and 0 <= parsed.get('min_free_days', 1) <= 5):
        st.error('하루 과목은 1~10, 공강 일수는 0~5로 입력해주세요.')
    elif not parsed:
        st.warning('인식한 조건이 없습니다. 아래 설정에서 직접 선택해주세요.')
    else:
        for key, value in parsed.items():
            st.session_state[f'pref_{key}'] = value
        st.success('인식한 조건을 아래 설정에 반영했습니다. 적용된 값을 확인해주세요.')
st.caption('문장 예: “금요일 공강”, “하루 최대 3과목”, “캡스톤디자인1 (12938) / 캡스톤디자인2 (10251) 2개중 1개만”. 문장 조건 반영 후 시간표를 다시 만드세요.')
choice_key = f'choice_groups_{data_id}'
if 'pref_exactly_one_groups' in st.session_state:
    st.session_state[choice_key] = st.session_state.pop('pref_exactly_one_groups')
choice_groups = st.session_state.get(choice_key, [])
if choice_groups:
    for group in choice_groups:
        st.info('적용된 필수 조건: ' + ' / '.join(catalog[c]['name'] for c in group) + ' 중 정확히 1과목')
    if st.button('과목 선택 조건 해제', key='clear_choice'):
        st.session_state[choice_key] = []
        st.rerun()
for key, default in dict(max_daily=3, min_free_days=1, off_days=[], prefer_free=True).items():
    st.session_state.setdefault(f'pref_{key}', default)
left, right = st.columns(2)
with left:
    max_daily = st.number_input('하루 최대 과목 수', 1, 10, key='pref_max_daily')
    min_free_days = st.slider('최소 공강 일수 (주중)', 0, 5, key='pref_min_free_days')
    off_days = st.multiselect('꼭 공강으로 둘 요일', DAYS, key='pref_off_days')
with right:
    prefer_free = st.checkbox('필요 학점 충족 후 공강이 많은 시간표 선호', key='pref_prefer_free')
    earliest = st.time_input('수업 시작 가능 시간', value=datetime.time(9), key='earliest')
    latest = st.time_input('수업 종료 한계 시간', value=datetime.time(18), key='latest')
must = st.multiselect('이번 학기에 반드시 포함할 과목', [cid for cid in catalog if cid not in completed],
    format_func=lambda cid: catalog[cid]['name'], key=f'must_{data_id}')
st.caption('미이수 필수는 우선 추천합니다. 이번 학기에 꼭 들어야 하는 과목은 “반드시 포함”에도 지정하세요. 이 조건을 만족하지 못하면 시간표를 만들지 않습니다.')
if not isinstance(earliest, datetime.time) or not isinstance(latest, datetime.time):
    st.warning('수업 시작 가능 시간과 종료 한계 시간을 모두 입력해주세요.')
    st.stop()
if max_daily is None:
    st.warning('하루 최대 과목 수를 입력해주세요.')
    st.stop()
request = dict(rules=rules, offerings=offerings, remaining_required=required, completed=completed,
    total_remaining=total_remaining, major_remaining=major_remaining, target=target, term=None,
    max_daily=int(max_daily), min_free_days=min_free_days, off_days=off_days, prefer_free=prefer_free,
    earliest=earliest.strftime('%H:%M'), latest=latest.strftime('%H:%M'), must_include=must,
    minimum_credits=minimum_credits, exactly_one_groups=choice_groups)
fingerprint = hashlib.sha256(json.dumps(request, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
persist_keys = ['preference_text', 'pref_max_daily',
                'pref_min_free_days', 'pref_off_days', 'pref_prefer_free', 'earliest', 'latest',
                f'minimum_{data_id}', f'target_{data_id}',
                f'required_{data_id}', f'completed_{data_id}', f'must_{data_id}', choice_key]
widgets = {k: (st.session_state[k].isoformat() if isinstance(st.session_state[k], datetime.time) else st.session_state[k])
           for k in persist_keys if k in st.session_state}
save_panel('schedule', dict(rules=rules, offerings=offerings, widgets=widgets))
if st.button('맞춤 시간표 만들기', type='primary', key='build_schedule', width='stretch'):
    try:
        with st.spinner('수업 충돌과 선호 조건을 확인하며 조합을 비교하고 있습니다…'):
            result = solve(**request)
        st.session_state['schedule_result'] = (fingerprint, result)
    except ValueError as exc:
        st.error(str(exc))
        st.session_state.pop('schedule_result', None)
stored = st.session_state.get('schedule_result')
if stored and stored[0] != fingerprint:
    st.info('조건이 바뀌었습니다. 시간표 만들기를 눌러 다시 계산하세요.')
elif stored:
    result = stored[1]
    st.subheader('3. 추천 시간표')
    st.caption('모든 추천은 최소~최대 학점과 필수 조건을 충족합니다. 순위는 미이수 필수 → 전공필수 학점 → 공강 선호 → 빈 시간 최소 → 학점 순입니다. 동점이면 탐색 순서로 표시합니다.')
    if not result['optimal']:
        st.warning('탐색 한도에 도달해 현재까지 찾은 좋은 조합을 표시합니다. 전체 최적해는 보장하지 않습니다.')
    elif result['plans']:
        st.caption(f"등록된 후보 조합을 모두 비교했습니다. 탐색 {result['nodes']:,}회.")
    if not result['plans']:
        if result['optimal']:
            st.error('필요~최대 학점과 필수 조건을 만족하는 시간표가 없습니다. 필요한 학점·공강·가능 시간을 조정하세요.')
        else:
            st.warning('탐색 한도 내에서 조건을 만족하는 시간표를 찾지 못했습니다. 공강·수강 가능 시간·학점 조건을 조정해 다시 시도하세요.')
    else:
        if len(result['plans']) < 3:
            st.info(f"조건에 맞는 서로 다른 시간표를 {len(result['plans'])}개 찾았습니다. 같은 시간표를 중복해 채우지 않습니다.")
        st.dataframe(pd.DataFrame([{'순위': i+1, '학점': p['credits'], '필수 과목 수': p['required_count'], '공강 일수': len(p['free_days']), '공강 요일': ' · '.join(p['free_days']), '빈 시간(분)': p['gaps']} for i, p in enumerate(result['plans'])]), hide_index=True, alt='추천 시간표 1위부터 3위 비교')
        for i, p in enumerate(result['plans']):
            with st.expander(f"{i+1}위 · {p['credits']:g}학점 · 공강 {len(p['free_days'])}일 · 빈 시간 {p['gaps']}분"):
                st.write(' / '.join(catalog[s['course_id']]['name'] + ' (' + s['section_id'] + ')' for s in p['sections']))
        index = st.selectbox('자세히 볼 순위', range(len(result['plans'])), format_func=lambda i: f'{i+1}위 시간표', key=f'plan_{fingerprint}')
        plan = result['plans'][index]
        columns = st.columns(4)
        columns[0].metric('수강 학점', f"{plan['credits']:g}", help=f"최소 {minimum_credits:g} ~ 최대 {result['target']:g}학점")
        columns[1].metric('미이수 필수 배정', f"{plan['required_count']} / {len(required)}과목")
        columns[2].metric('주중 공강', f"{len(plan['free_days'])}일")
        columns[3].metric('수업 사이 빈 시간', f"{plan['gaps']}분 / 주")
        st.write('공강 요일: ' + (' · '.join(plan['free_days']) or '없음'))
        selected_ids = {s['course_id'] for s in plan['sections']}
        missing = [catalog[c]['name'] for c in required if c not in selected_ids]
        if missing:
            st.warning('이번 시간표에 포함하지 못한 필수: ' + ', '.join(missing))
        records, meetings = [], []
        for s in plan['sections']:
            c = catalog[s['course_id']]
            times = ', '.join(f"{m['day']} {m['start']}~{m['end']}" for m in s['meetings'])
            records.append({'과목': c['name'], '구분': c['category'], '학점': c['credits'], '시간': times})
            for m in s['meetings']:
                meetings.append(dict(day=m['day'], start=minutes(m['start'])/60, end=minutes(m['end'])/60, name=c['name'], section=s['section_id']))
        if meetings:
            low = max(0, int(min(m['start'] for m in meetings)) - 1)
            high = min(24, int(max(m['end'] for m in meetings)) + 1)
            chart = alt.Chart(pd.DataFrame(meetings)).mark_bar(cornerRadius=4).encode(
                x=alt.X('day:N', sort=DAYS, scale=alt.Scale(domain=DAYS), title='요일'),
                y=alt.Y('start:Q', scale=alt.Scale(domain=[high, low]), axis=alt.Axis(title='시각', values=list(range(low, high+1)))),
                y2='end:Q', color=alt.Color('name:N', title='과목'), tooltip=['name:N', 'section:N', 'day:N', 'start:Q', 'end:Q']).properties(height=500)
            st.altair_chart(chart, width='stretch', alt='요일과 수업 시간별 추천 시간표')
            st.dataframe(pd.DataFrame(records), hide_index=True, alt='추천 강좌 목록')
            st.download_button('선택 시간표 CSV', pd.DataFrame(records).to_csv(index=False).encode('utf-8-sig'), 'timetable.csv', mime='text/csv')
        else:
            st.info('현재 조건에서 배정한 과목이 없습니다.')
        st.download_button('선택 시간표 JSON', json.dumps(plan, ensure_ascii=False, indent=2), 'timetable.json', mime='application/json')
    with st.expander('추천에서 제외된 과목과 이유'):
        st.dataframe(pd.DataFrame(result['excluded']), hide_index=True, alt='조건으로 제외된 과목')
