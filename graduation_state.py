"""Shared graduation data for both views. Widget state is never the data authority."""
import streamlit as st
from database import load_credit_summary, load_data
from engine import audit


def get_summary():
    if 'graduation_summary' not in st.session_state:
        token = st.session_state.get('profile_token')
        saved = load_credit_summary(token) if token else None
        if saved:
            st.session_state['graduation_summary'] = saved
    return st.session_state.get('graduation_summary')


def get_transcript():
    if 'graduation_transcript' not in st.session_state:
        token = st.session_state.get('profile_token')
        saved = load_data(token, 'diagnosis') if token else None
        if saved:
            st.session_state['graduation_transcript'] = saved
    return st.session_state.get('graduation_transcript')


def summary_from_transcript(data):
    rules, rows = data['rules'], data['rows']
    done = audit(rules, rows, data['term'], data['limit'])
    projected_rows = [dict(row, grade='P') if row.get('grade', '').strip().upper() == 'IP' else row for row in rows]
    projected = audit(rules, projected_rows, data['term'], data['limit'])
    categories = list(dict.fromkeys(list(rules['category_minimums']) + list(done['credits']) + list(projected['credits'])))
    return dict(required=done['total_required'], completed=done['total'], including=projected['total'], rows=[
        {'구분': k, '요구 학점': rules['category_minimums'].get(k, 0), '이수 완료': done['credits'].get(k, 0), '수강신청 포함': projected['credits'].get(k, 0)}
        for k in categories])
