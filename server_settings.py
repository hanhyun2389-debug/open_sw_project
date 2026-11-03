"""Server-only API credentials. Never pass them into widgets, exports or the user DB."""
import os
import re


def key_format_error(key):
    if key and not re.fullmatch(r'[A-Za-z0-9_-]+', key):
        return '서버 API 키 형식이 올바르지 않습니다. 키에 한글·공백·따옴표 등이 섞여 있습니다. configure_api.py를 실행해 API 키 문자열만 다시 입력해주세요.'
    return ''


def openai_settings():
    import streamlit as st
    from streamlit.errors import StreamlitSecretNotFoundError
    def value(name, fallback=''):
        env = os.environ.get(name, '').strip()
        if env:
            return env
        try:
            return str(st.secrets.get(name, fallback)).strip()
        except (StreamlitSecretNotFoundError, FileNotFoundError):
            return fallback
    return value('OPENAI_API_KEY'), value('OPENAI_MODEL', 'gpt-4.1-mini')
