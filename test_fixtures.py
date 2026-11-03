"""Test-only data; no example curriculum is exposed in the schedule UI."""
import hashlib
import json
from demo import demo_rules, demo_transcript
from scheduler import demo_offerings


def use_saved_schedule(at):
    rules=demo_rules()
    offerings=[s for s in demo_offerings(rules) if s['term']==1]
    data_id=hashlib.sha256(json.dumps([rules,offerings],sort_keys=True,ensure_ascii=False).encode()).hexdigest()[:12]
    completed=[r['course_id'] for r in demo_transcript()]
    at.session_state['saved_schedule_data']=dict(rules=rules,offerings=offerings,widgets={
        f'completed_{data_id}':completed,
        f'required_{data_id}':[cid for cid in rules['required_courses'] if cid not in completed]})
    at.radio(key='schedule_source').set_value('저장한 강좌').run()
