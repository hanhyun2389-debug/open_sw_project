import sqlite3
import hashlib
import json
import pandas as pd
import streamlit as st
from credit_summary import calculate_summary
from database import save_credit_summary, save_data, clear_screenshot_draft
from graduation_state import get_summary, get_transcript, summary_from_transcript
from input_validation import whole_credit


def render_credit_entry(embedded=False):
    if not embedded:
        st.title('졸업 학점 직접 입력', anchor=False)
    st.caption('학사 시스템 화면만 있어도 입력할 수 있습니다. 다운로드 파일이나 JSON은 필요하지 않습니다.')
    token = st.session_state.get('profile_token')
    saved = get_summary() or {}
    transcript = get_transcript()
    if not saved and transcript:
        saved = summary_from_transcript(transcript)
        st.session_state['graduation_summary'] = saved
    if transcript and st.button('수강 내역 계산값으로 학점 현황 갱신', key='summary_from_transcript'):
        saved = summary_from_transcript(transcript)
        st.session_state['graduation_summary'] = saved
        for key in list(st.session_state):
            if key.startswith('manual_'):
                del st.session_state[key]
        st.session_state.pop('screenshot_draft', None)
        st.rerun()
    example = [
        {'구분': name, '요구 학점': need, '이수 완료': done, '수강신청 포함': inc}
        for name, need, done, inc in [('교양 공통',0,0,0), ('교양 영역',0,0,0), ('교양 선택',0,0,0),
                                    ('전공 기초',0,0,0), ('전공 필수',0,0,0), ('전공 선택',0,0,0)]
    ]
    st.info('이 화면에서 입력한 학점은 졸업 진단 화면에도 함께 반영됩니다. 수강 내역 계산값으로 갱신하면 기존 직접 입력값을 대체합니다.')
    columns = st.columns(3)
    values = []
    for col, key, label, default in zip(columns, ['required','completed','including'], ['졸업 요구 학점', '총 이수 완료 학점', '총 수강신청 포함 학점'], [130,0,0]):
        with col:
            initial = saved.get(key, default)
            if 'manual_'+key in st.session_state:
                st.session_state['manual_'+key] = whole_credit(st.session_state['manual_'+key])
            values.append(st.number_input(label, 0, 300, whole_credit(initial), 1, format='%d', key='manual_'+key))
    st.session_state.setdefault('manual_table_base', saved.get('rows', example))
    rows = st.data_editor(pd.DataFrame(st.session_state['manual_table_base']), num_rows='dynamic', hide_index=True,
                          alt='이수 구분별 요구 및 이수 학점 직접 입력', key='manual_credit_rows')
    st.caption('“수강신청 포함”은 완료 학점과 현재 신청한 학점을 합친 값입니다. 구분별 학점은 총학점에 포함되므로 부족 학점을 서로 더하지 마세요.')
    try:
        raw_rows = rows.fillna('').to_dict('records')
        result = calculate_summary(raw_rows, *values)
    except ValueError as exc:
        st.warning(f'수정이 필요한 값: {exc} 기존에 확정 저장한 졸업 학점은 유지됩니다.')
        st.stop()
    shared = dict(rows=raw_rows, required=values[0], completed=values[1], including=values[2])
    st.session_state['graduation_summary'] = shared
    if token:
        fingerprint = hashlib.sha256(json.dumps(shared, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        if st.session_state.get('summary_autosaved') != fingerprint:
            try:
                save_credit_summary(token, shared)
                clear_screenshot_draft(token)
                st.session_state['summary_autosaved'] = fingerprint
                st.session_state.pop('screenshot_draft', None)
            except (ValueError, sqlite3.Error):
                st.error('자동 저장에 실패했습니다. 입력값을 유지하고 있습니다. 아래 저장 버튼으로 다시 시도하세요.')
        if st.session_state.get('summary_autosaved') == fingerprint:
            st.caption('현재 입력값이 자동 저장되었습니다. 표의 셀을 수정한 뒤 Enter를 누르거나 다른 셀로 이동하면 변경 사항도 저장됩니다.')
    if embedded:
        return
    left, right = st.columns(2)
    left.metric('이수 완료 기준 남은 총학점', f"{result['remaining']:g}학점")
    right.metric('현재 수강 전부 통과 시 남은 총학점', f"{result['projected_remaining']:g}학점")
    st.write(f"현재 수강 중인 학점: {result['in_progress']:g}학점")
    st.dataframe(pd.DataFrame(result['rows']), hide_index=True, alt='이수 완료 및 현재 수강 통과 가정의 부족 학점 비교')
    st.caption('이 표만으로는 미이수 과목명, 선수과목, 졸업시험·논문 등의 충족 여부를 판단할 수 없습니다. 시간표의 최소·최대 학점은 직접 정해주세요.')
    if token:
        if st.button('내 졸업 학점 현황 저장', key='save_manual_summary'):
            try:
                save_credit_summary(token, shared)
                if get_transcript():
                    save_data(token, 'diagnosis', get_transcript())
                st.success('DB에 저장했습니다. 같은 학번으로 로그인하면 다시 불러올 수 있습니다.')
            except (ValueError, sqlite3.Error):
                st.error('학점 현황을 저장하지 못했습니다.')
    else:
        st.caption('사이드바에서 학번으로 로그인하면 입력한 학점 현황을 DB에 저장할 수 있습니다.')
