import streamlit as st
from user_workspace import workspace_sidebar

st.set_page_config(page_title='졸업 나침반 | 시간표 설계', page_icon=':material/calendar_month:', layout='wide')
# Streamlit has no configuration option for hiding just the recording action.
st.html('<style>[data-testid="stMainMenuItem-recordScreencast"] { display: none; }</style>')
workspace_sidebar()
st.navigation([
    st.Page('schedule_page.py', title='맞춤 시간표 만들기', icon=':material/calendar_month:', default=True),
    st.Page('manual_graduation.py', title='졸업 학점 직접 입력', icon=':material/edit_note:'),
    st.Page('diagnosis.py', title='수강 내역으로 졸업 진단', icon=':material/school:'),
]).run()
