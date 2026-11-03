import hashlib
import json
import sqlite3
import pandas as pd
import streamlit as st
from database import load_required_courses, save_required_courses
from required_courses import validate_rows


def required_course_input(token):
    if token and 'required_loaded' not in st.session_state:
        stored = load_required_courses(token)
        if stored:
            st.session_state['required_base'] = stored
        st.session_state['required_loaded'] = True
    st.caption('과목명·학수번호·학점·구분을 직접 입력하세요. 표 아래에서 행을 추가할 수 있습니다. 학수번호는 모르면 비워두세요.')
    baseline = st.session_state.get('required_base', [])
    table = st.data_editor(pd.DataFrame(baseline, columns=['과목','학수번호','학점','구분']),num_rows='dynamic',hide_index=True,key='required_editor',
        alt='필수 교과 직접 입력 표', column_config={'구분':st.column_config.SelectboxColumn('구분',options=['전공필수','전공선택','교양','일반선택'])})
    rows = table.astype(object).where(pd.notna(table),None).to_dict('records')
    rows = [r for r in rows if any(v not in (None,'') for v in r.values())]
    try:
        if not rows:
            if token and baseline:
                save_required_courses(token, [])
            st.session_state.pop('required_course_rows', None)
            return None
        validate_rows(rows,allow_missing=True)
        fingerprint = hashlib.sha256(json.dumps(rows,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
        if token and st.session_state.get('required_saved')!=fingerprint:
            save_required_courses(token,rows)
            st.session_state['required_saved']=fingerprint
        validate_rows(rows)
        st.session_state['required_course_rows'] = rows
        st.caption('필수 교과 목록에 반영되었습니다.' + (' 수정 내용은 자동 저장됩니다.' if token else ' 로그인하면 저장할 수 있습니다.'))
        return rows
    except ValueError as exc:
        st.warning(f'확인 필요: {exc} 미확인 학점·구분을 채우면 필수 교과에 반영됩니다.')
    except sqlite3.Error:
        st.error('수정 내용을 DB에 저장하지 못했습니다.')
    return None
