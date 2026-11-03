"""UI for private, local user workspaces; no shared passwords or public user list."""
import datetime
import sqlite3
import streamlit as st
from input_validation import restored_time, whole_credit
from database import get_user, load_data, save_data, delete_user, student_login, register_student_id, load_credit_summary, save_credit_summary


def reset_workspace(token=None):
    st.session_state.clear()
    if token:
        st.session_state['profile_token'] = token
        st.session_state['pending_profile_load'] = True


def workspace_sidebar():
    with st.sidebar.expander('학번 로그인', expanded=not bool(st.session_state.get('profile_token'))):
        token = st.session_state.get('profile_token')
        try:
            if token:
                user = get_user(token)
                st.caption(f"로그인 학번: {user['student_id']}" if user['student_id'] else '기존 사용자 정보에 학번을 등록해주세요.')
                if not user['student_id']:
                    with st.form('register_student_id'):
                        student_id = st.text_input('학번', key='legacy_student_id')
                        submitted = st.form_submit_button('기존 정보에 학번 등록')
                    if submitted:
                        register_student_id(token, student_id)
                        st.rerun()
                if st.button('DB의 내 정보 다시 불러오기', key='reload_profile'):
                    reset_workspace(token)
                    st.rerun()
                if st.button('로그아웃', key='disconnect_profile'):
                    reset_workspace()
                    st.rerun()
                confirm = st.checkbox('내 저장 공간과 데이터를 삭제합니다', key='confirm_delete_profile')
                if st.button('내 정보 삭제', key='delete_profile', disabled=not confirm):
                    delete_user(token)
                    reset_workspace()
                    st.rerun()
            else:
                st.caption('처음 입력한 학번은 자동 등록됩니다. 학번만으로 불러오는 간편 로그인으로, 본인 인증 기능은 아닙니다.')
                with st.form('student_login'):
                    student_id = st.text_input('학번 (ID)', key='student_id', placeholder='예: 20240001')
                    submitted = st.form_submit_button('로그인', key='student_login')
                if submitted:
                    token = student_login(student_id)
                    if load_data(token, 'schedule') or load_data(token, 'diagnosis') or load_credit_summary(token):
                        reset_workspace(token)
                    else:
                        st.session_state['profile_token'] = token
                        st.session_state['pending_profile_load'] = True
                    st.rerun()
        except ValueError as exc:
            st.error(str(exc))
        except sqlite3.Error:
            st.error('사용자 DB에 접근하지 못했습니다. 관리자에게 저장 경로를 확인해주세요.')
    if st.session_state.pop('pending_profile_load', False):
        token = st.session_state.get('profile_token')
        try:
            schedule = load_data(token, 'schedule')
            diagnosis = load_data(token, 'diagnosis')
            if schedule:
                st.session_state['saved_schedule_data'] = schedule
                st.session_state['schedule_source'] = '저장한 강좌'
                for key, value in schedule.get('widgets', {}).items():
                    if key in ('department_name', 'schedule_term') or key.startswith('candidates_'):
                        continue
                    if key in ('earliest', 'latest'):
                        value = restored_time(value, datetime.time(9 if key == 'earliest' else 18))
                    if key.startswith(('minimum_', 'target_')):
                        value = whole_credit(value)
                    st.session_state[key] = value
            if diagnosis:
                st.session_state['saved_diagnosis_data'] = diagnosis
        except (ValueError, sqlite3.Error):
            st.error('저장 정보를 불러오지 못했습니다.')


def save_panel(kind, payload):
    token = st.session_state.get('profile_token')
    if token and st.button('내 시간표 입력 정보 저장' if kind == 'schedule' else '내 수강 내역 저장', key=f'save_{kind}'):
        try:
            save_data(token, kind, payload)
            if kind == 'diagnosis' and st.session_state.get('graduation_summary'):
                save_credit_summary(token, st.session_state['graduation_summary'])
            st.success('DB에 저장했습니다. 다음에 같은 학번으로 로그인하면 불러올 수 있습니다.')
        except ValueError as exc:
            st.error(str(exc))
        except sqlite3.Error:
            st.error('DB 저장에 실패했습니다. 잠시 후 다시 시도하세요.')
    elif not token:
        st.caption('입력 정보를 저장하려면 사이드바에서 학번으로 로그인해주세요.')
