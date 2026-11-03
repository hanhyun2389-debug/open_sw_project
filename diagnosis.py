import hashlib
import json

import pandas as pd
import streamlit as st

from advisor import ask_llm
from demo import demo_rules, demo_transcript
from engine import GRADES, audit, local_answer, parse_csv, validate_rules
from server_settings import openai_settings, key_format_error
from user_workspace import save_panel
from graduation_state import get_summary, get_transcript
from credit_summary import calculate_summary
from credit_entry_ui import render_credit_entry
from required_course_ui import required_course_input
from required_courses import apply_required_courses

st.session_state.setdefault('messages', [])
saved_diagnosis = get_transcript() or st.session_state.get('saved_diagnosis_data')
shared_summary = get_summary()
if shared_summary and 'source' not in st.session_state and not saved_diagnosis:
    st.session_state['source'] = '직접 입력'
if saved_diagnosis and (not st.session_state.get('diagnosis_restored') or 'source' not in st.session_state):
    st.session_state['source'] = '저장한 수강 내역'
    st.session_state['term'] = saved_diagnosis['term']
    st.session_state['limit'] = saved_diagnosis['limit']
    st.session_state['diagnosis_restored'] = True
api_key, model = openai_settings()
api_problem = key_format_error(api_key)
if api_problem:
    api_key = ''

st.title('졸업 나침반', anchor=False)
st.caption('수강 내역에서 다음 학기 계획까지 · 규칙 기반 학점 진단 + AI 질의응답')
with st.expander('졸업 학점 직접 입력 / 수정', expanded=True):
    if st.checkbox('이 화면에서 졸업 학점 입력', value=bool(get_summary()), key='diagnosis_manual_entry'):
        render_credit_entry(embedded=True)
    else:
        st.caption('위 항목을 선택하면 요구 학점·이수 완료·수강신청 포함 학점을 직접 입력할 수 있습니다.')
shared_summary = get_summary()
if shared_summary and not saved_diagnosis and st.session_state.get('source') is None:
    st.session_state['source'] = '직접 입력'
with st.expander('필수 교과 직접 입력 / 수정', expanded=True):
    required_rows = required_course_input(st.session_state.get('profile_token'))

with st.sidebar:
    st.header('진단 설정')
    rules_file = st.file_uploader('실제 졸업 요건 JSON', type=['json'], key='rules_file')
    term = st.selectbox('다음 학기', [1, 2], format_func=lambda x: f'{x}학기', key='term')
    st.session_state.setdefault('limit', 18)
    limit = st.slider('추천 수강 학점 상한', 0, 24, key='limit')
    st.divider()
    st.subheader('AI 상담 연결')
    use_llm = st.toggle('AI 상담 사용', value=bool(api_key), disabled=not bool(api_key), key='use_llm')
    st.caption(api_problem or ('서버 AI 설정 완료' if api_key else '관리자의 서버 API 키 설정이 필요합니다. 기본 규칙 안내는 사용할 수 있습니다.'))
    consent = st.checkbox('질문과 진단 결과를 OpenAI로 전송하는 데 동의합니다.', key='consent')
    st.caption('API 키는 서버에서 관리합니다. 이름·학번은 질문에 입력하지 마세요.')

try:
    rules = (validate_rules(json.loads(rules_file.getvalue().decode('utf-8-sig'))) if rules_file
             else validate_rules(saved_diagnosis['rules']) if saved_diagnosis and st.session_state.get('source') == '저장한 수강 내역'
             else demo_rules())
    if required_rows:
        if not rules_file and not saved_diagnosis:
            rules = dict(department='등록한 필수 교과',cohort='사용자 확인 요건', total_credits=shared_summary['required'] if shared_summary else 130,
                         category_minimums={},area_minimums={},required_courses=[],catalog=[])
        rules = apply_required_courses(rules,required_rows)
except (ValueError, UnicodeDecodeError) as exc:
    st.error(f'졸업 요건 파일 오류: {exc}')
    st.stop()

st.info(f"{rules['department']} · {rules['cohort']}")
if required_rows:
    st.caption('등록한 필수 교과와 수강 내역을 비교합니다. 새로 등록한 과목의 실제 개설 학기와 선수요건은 확인되지 않았으므로 수강 계획은 학교 안내와 대조해주세요.')
    if not shared_summary and not rules_file and not saved_diagnosis:
        st.warning('총 졸업 요구 학점은 아직 등록하지 않아 기본 130학점을 표시합니다. 졸업 학점 직접 입력에서 실제 요건을 입력해주세요.')
if not rules_file and not required_rows and st.session_state.get('source') != '저장한 수강 내역':
    st.warning('현재는 가상 예시 데이터입니다. 실제 학과·입학 연도의 요건과 전체 과목 목록을 등록해야 실제 진단에 사용할 수 있습니다.')
if rules.get('notes'):
    st.caption(str(rules['notes']))

with st.expander('수강 내역 입력 및 수정', expanded=True):
    sources = ['예시 수강 내역', '직접 입력', 'CSV 업로드'] + (['저장한 수강 내역'] if saved_diagnosis else [])
    if required_rows and not rules_file and not saved_diagnosis:
        sources.remove('예시 수강 내역')
        if st.session_state.get('source') not in sources:
            st.session_state['source'] = '직접 입력'
    source = st.radio('입력 방식', sources, horizontal=True, key='source')
    st.caption('학수번호와 성적을 입력하세요. P는 이수, F·NP·W·IP(수강 중)는 미이수로 처리합니다. 재수강은 통과 기록이 있으면 한 번 인정합니다.')
    raw_rows = []
    if source == '예시 수강 내역':
        raw_rows = demo_transcript() if not rules_file else []
    elif source == '저장한 수강 내역':
        raw_rows = saved_diagnosis['rows']
    elif source == 'CSV 업로드':
        transcript_file = st.file_uploader('수강 내역 CSV (UTF-8)', type=['csv'], key='transcript_file')
        if transcript_file:
            try:
                raw_rows = parse_csv(transcript_file.getvalue())
            except ValueError as exc:
                st.error(str(exc)); st.stop()
        else:
            st.info('CSV를 업로드하면 아래 표에서 수정할 수 있습니다.')
    editor_key = hashlib.sha256(json.dumps([rules, raw_rows, source], ensure_ascii=False).encode()).hexdigest()[:16]
    edited = st.data_editor(pd.DataFrame(raw_rows, columns=['course_id', 'grade']), num_rows='dynamic',
        key=f'editor_{editor_key}', hide_index=True, width='stretch', alt='수강 내역 편집 표',
        column_config={'course_id': st.column_config.SelectboxColumn('학수번호', options=[c['id'] for c in rules['catalog']], required=True),
                       'grade': st.column_config.SelectboxColumn('성적', options=list(GRADES), required=True)})
    with st.expander('학수번호 찾기'):
        st.dataframe(pd.DataFrame([{'학수번호': c['id'], '과목명': c['name'], '학점': c['credits'], '구분': c['category'], '영역': c['area']} for c in rules['catalog']]),
                     hide_index=True, alt='등록 과목 목록')

try:
    result = audit(rules, edited.fillna('').to_dict('records'), term, limit)
except ValueError as exc:
    st.error(f'입력 확인: {exc}')
    st.stop()

transcript_payload = dict(rules=rules, rows=edited.fillna('').to_dict('records'), term=term, limit=limit)
if source != '예시 수강 내역':
    st.session_state['graduation_transcript'] = transcript_payload
save_panel('diagnosis', transcript_payload)

if shared_summary:
    summary_result = calculate_summary(shared_summary['rows'], shared_summary['required'], shared_summary['completed'], shared_summary['including'])
    st.subheader('공유된 졸업 학점 현황')
    a, b, c = st.columns(3)
    a.metric('이수 완료 학점', f"{shared_summary['completed']:g} / {shared_summary['required']:g}")
    b.metric('이수 완료 기준 남은 총학점', f"{summary_result['remaining']:g}학점")
    c.metric('현재 수강 전부 통과 시 남은 총학점', f"{summary_result['projected_remaining']:g}학점")
    st.dataframe(pd.DataFrame(summary_result['rows']), hide_index=True, alt='직접 입력 화면과 공유하는 졸업 학점 현황')
    difference = shared_summary['completed'] - result['total']
    if abs(difference) > 0.0001:
        st.warning(f"직접 입력한 이수 완료 학점은 {shared_summary['completed']:g}, 과목별 내역에서 확인한 학점은 {result['total']:g}으로 {abs(difference):g}학점 차이가 있습니다. 과목 내역이 일부만 입력되었거나 학점 분류가 다를 수 있습니다. 직접 입력한 학점에 임의로 과목을 추가하지 않습니다.")
    st.caption('아래 과목별 검증은 실제로 입력한 수강 내역 범위에 한정됩니다. 학점 요약만으로 미이수 과목을 판정하지 않습니다.')
    result['shared_summary'] = dict(shared_summary, remaining=summary_result['remaining'], projected_remaining=summary_result['projected_remaining'])

fingerprint = hashlib.sha256(json.dumps(result, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
if st.session_state.get('diagnosis_id') != fingerprint:
    st.session_state.messages = []
    st.session_state.diagnosis_id = fingerprint
for warning in result['warnings']:
    st.warning(warning)

st.subheader('입력한 과목 내역 검증' if shared_summary else '나의 졸업 진단')
cols = st.columns(4)
cols[0].metric('총 이수 학점', f"{result['total']:g} / {result['total_required']:g}")
cols[1].metric('전공필수 부족', f"{result['deficits'].get('전공필수', 0):g}학점")
cols[2].metric('미이수 지정 필수', f"{len(result['missing_required'])}과목")
cols[3].metric('미달 교양 영역', f"{sum(v > 0 for v in result['area_deficits'].values())}개")
st.progress(min(1.0, result['total'] / result['total_required']), text=f"졸업 총학점까지 {result['total_remaining']:g}학점")
if result['eligible']:
    st.success('등록된 학점·필수 과목 요건을 충족했습니다. 졸업시험 등 비학점 요건은 학사팀에 확인하세요.')
st.caption('총학점·이수 구분·교양 영역은 중첩됩니다. 부족 학점을 서로 더하지 마세요. 진단은 등록된 학점 및 지정 과목 요건에 한정됩니다.')

overview, recommendations, chat, resources = st.tabs(['이수 현황', '다음 학기 추천', 'AI 상담', '자료 및 내보내기'])
with overview:
    left, right = st.columns(2)
    with left:
        st.subheader('이수 구분별 학점')
        st.dataframe(pd.DataFrame([{'구분': k, '이수': result['credits'].get(k, 0), '요건': v, '부족': result['deficits'][k]} for k, v in rules['category_minimums'].items()]), hide_index=True, alt='이수 구분별 학점 충족 현황')
    with right:
        st.subheader('교양 영역 진단')
        st.dataframe(pd.DataFrame([{'영역': k, '이수': result['areas'].get(k, 0), '요건': v, '부족': result['area_deficits'][k]} for k, v in rules['area_minimums'].items()]), hide_index=True, alt='교양 영역별 학점 충족 현황')
    names = {c['id']: c['name'] for c in rules['catalog']}
    st.subheader('아직 이수하지 않은 필수 과목')
    st.write(' · '.join(names[cid] for cid in result['missing_required']) or '모든 지정 필수 과목을 이수했습니다.')

def display_courses(courses, blocked=False):
    if not courses:
        st.info('해당 과목이 없습니다.')
        return
    rows = []
    for i, c in enumerate(courses, 1):
        row = {'순위': i, '학수번호': c['id'], '과목명': c['name'], '학점': c['credits'], '구분': c['category'], '영역': c['area'], '추천 근거': c['reason']}
        if blocked:
            row['제한 사유'] = c['blocked_reason']
        rows.append(row)
    st.dataframe(pd.DataFrame(rows), hide_index=True, alt='수강 추천 순위와 근거' if not blocked else '추천 제한 과목과 사유')

with recommendations:
    st.subheader(f"{term}학기 우선 수강 계획 · {result['plan_credits']:g}학점")
    st.caption('필수 미이수 → 필수의 선수과목 → 미달 교양·이수 구분 순으로 우선합니다. 학점 상한 안에서 순서대로 구성한 계획이며 시간표 충돌·정원은 반영하지 않습니다.')
    display_courses(result['plan'])
    if result['plan_credits'] < limit and result['total_remaining']:
        st.info('추천 상한까지 채우지 못할 수 있습니다. 개설 학기·선수과목·등록된 과목 목록을 확인하세요.')
    with st.expander('수강 가능한 전체 우선순위'):
        display_courses(result['candidates'])
    with st.expander('개설 학기 또는 선수과목 때문에 제외된 과목'):
        display_courses(result['blocked'], blocked=True)

with chat:
    st.subheader('진단 결과에 대해 물어보세요')
    st.caption('예: 전공 학점이 얼마나 남았어? / 미달인 교양 영역은? / 다음 학기 추천해줘')
    st.badge('OpenAI 연결 모드' if use_llm else '기본 규칙 안내 모드')
    for msg in st.session_state.messages:
        with st.chat_message(msg['role']):
            st.markdown(msg['content'])
    if question := st.chat_input('질문을 입력하세요', max_chars=2000):
        st.session_state.messages.append(dict(role='user', content=question))
        with st.chat_message('user'):
            st.markdown(question)
        with st.chat_message('assistant'):
            if use_llm and (not consent or not api_key.strip()):
                answer = 'AI 상담을 사용하려면 전송 동의가 필요합니다.\n\n' + local_answer(question, result, rules)
            elif use_llm:
                try:
                    with st.spinner('진단 결과를 바탕으로 답변 중…'):
                        answer = ask_llm(question, result, api_key, model)
                except ValueError as exc:
                    answer = f'{exc}\n\n기본 규칙 안내로 전환합니다.\n\n' + local_answer(question, result, rules)
            else:
                answer = local_answer(question, result, rules)
            st.markdown(answer)
        st.session_state.messages.append(dict(role='assistant', content=answer))

with resources:
    st.subheader('입력 양식과 진단 결과')
    st.download_button('졸업 요건 JSON 다운로드', json.dumps(rules, ensure_ascii=False, indent=2), 'graduation_rules.json', mime='application/json')
    st.download_button('수강 내역 CSV 다운로드', edited.to_csv(index=False).encode('utf-8-sig'), 'transcript.csv', mime='text/csv')
    st.download_button('진단 결과 JSON 다운로드', json.dumps(result, ensure_ascii=False, indent=2), 'diagnosis.json', mime='application/json')
    st.markdown('실제 적용 방법은 프로젝트의 README를 참고하세요. 학수번호를 기준으로 과목을 매칭하며, 다른 과목으로 인정되는 대체이수는 요건 데이터를 정비한 후 입력해야 합니다.')
