import hashlib
import sqlite3
import os
import streamlit as st
from database import load_screenshot_draft, save_screenshot_draft
from server_settings import openai_settings, key_format_error
from screenshot_import import extract_screenshot
from local_ocr import extract_local


def screenshot_input(token):
    st.subheader('스크린샷으로 자동 입력')
    st.caption('이수조건·이수학점·수강신청 포함 행이 모두 보이게 올려주세요. 이름과 학번은 가려도 됩니다. 원본 이미지는 DB에 저장하지 않습니다.')
    if token and 'screenshot_draft_loaded' not in st.session_state:
        draft = load_screenshot_draft(token)
        if draft:
            st.session_state['screenshot_draft'] = draft
        st.session_state['screenshot_draft_loaded'] = True
    upload = st.file_uploader('졸업 이수 현황 스크린샷', type=['png', 'jpg', 'jpeg', 'webp'], key='graduation_screenshot')
    api_key, model = openai_settings()
    methods = ['OpenAI 인식'] + (['Windows 로컬 인식'] if os.name == 'nt' else [])
    default = 1 if os.name == 'nt' and (not api_key or key_format_error(api_key)) else 0
    method = st.selectbox('사진 인식 방식', methods, index=default, key='screenshot_engine')
    local = method == 'Windows 로컬 인식'
    consent = False
    if local:
        st.caption('외부 전송·API 키 없이 이 PC에서 인식합니다. 교양 4열·전공 4열·졸업학점 1열 형태의 표를 지원합니다.')
    else:
        consent = st.checkbox('스크린샷을 OpenAI로 전송하여 학점을 인식하는 데 동의합니다.', key='screenshot_consent')
        if key_format_error(api_key):
            st.error(key_format_error(api_key))
            api_key = ''
        if not api_key:
            st.caption('OpenAI 인식에는 올바른 서버 키가 필요합니다. Windows 로컬 인식이나 직접 입력도 사용할 수 있습니다.')
    if not token:
        st.caption('학번으로 로그인하면 인식 결과와 수정 사항을 자동 저장할 수 있습니다.')
    if upload:
        raw = upload.getvalue()
        image_id = hashlib.sha256(method.encode() + raw).hexdigest()
        if st.button('같은 이미지 다시 인식', key='retry_screenshot'):
            st.session_state.pop('screenshot_processed', None)
        if (local or (consent and api_key)) and st.session_state.get('screenshot_processed') != image_id:
            try:
                with st.spinner('졸업 이수 현황을 인식하고 있습니다…'):
                    draft = extract_local(raw) if local else extract_screenshot(raw, api_key, model)
                if token:
                    save_screenshot_draft(token, draft)
                st.session_state['screenshot_draft'] = draft
                st.session_state['screenshot_processed'] = image_id
                for key in list(st.session_state):
                    if key.startswith('manual_'):
                        del st.session_state[key]
                st.session_state['screenshot_apply'] = True
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
            except sqlite3.Error:
                st.error('인식 결과의 DB 저장에 실패했습니다. 다시 시도해주세요.')
    draft = st.session_state.get('screenshot_draft')
    if draft:
        st.warning('자동 인식은 틀릴 수 있습니다. 아래 숫자를 원본과 비교해 수정해주세요. 읽지 못한 값은 빈칸으로 표시합니다.')
        for warning in draft.get('warnings', []):
            st.caption('확인 필요: ' + warning)
    return draft
