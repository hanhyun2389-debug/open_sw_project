"""Manual entry of the school's completed and registration-inclusive credit summary."""
from engine import number


def calculate_summary(rows, required, completed, including):
    required = number(required, '졸업 요구 학점')
    completed = number(completed, '총 이수 완료 학점')
    including = number(including, '총 수강신청 포함 학점')
    if including < completed:
        raise ValueError('수강신청 포함 학점은 이수 완료 학점보다 작을 수 없습니다.')
    result = []
    for row in rows:
        label = str(row.get('구분', '')).strip()
        if not label and all(not row.get(k) for k in ('요구 학점', '이수 완료', '수강신청 포함')):
            continue
        if not label:
            raise ValueError('이수 구분 이름을 입력하세요.')
        need = number(row.get('요구 학점'), label + ' 요구 학점')
        done = number(row.get('이수 완료'), label + ' 이수 완료')
        enrolled = number(row.get('수강신청 포함'), label + ' 수강신청 포함')
        if enrolled < done:
            raise ValueError(label + ': 수강신청 포함 학점이 이수 완료보다 작습니다.')
        result.append(dict(row, **{'이수 완료 기준 부족': max(0, need-done), '현재 수강 전부 통과 시 부족': max(0, need-enrolled)}))
    return dict(rows=result, remaining=max(0, required-completed), projected_remaining=max(0, required-including), in_progress=including-completed)
