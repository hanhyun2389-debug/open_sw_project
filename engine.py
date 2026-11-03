"""Deterministic graduation audit. No LLM is involved in credit decisions."""
import csv
import io
import math
from collections import Counter

GRADES = ('A+', 'A0', 'A', 'A-', 'B+', 'B0', 'B', 'B-', 'C+', 'C0', 'C', 'C-', 'D+', 'D0', 'D', 'D-', 'P', 'F', 'NP', 'W', 'IP')
FAILED = {'F', 'NP', 'W', 'IP'}
CATEGORIES = ('전공필수', '전공선택', '교양', '일반선택')


def number(value, label, minimum=0, maximum=300):
    if isinstance(value, bool):
        raise ValueError(f'{label}: 숫자를 입력하세요.')
    try:
        n = float(value)
    except (TypeError, ValueError):
        raise ValueError(f'{label}: 숫자를 입력하세요.') from None
    if not math.isfinite(n) or not minimum <= n <= maximum:
        raise ValueError(f'{label}: {minimum}~{maximum} 범위여야 합니다.')
    return n


def validate_rules(rules):
    if not isinstance(rules, dict):
        raise ValueError('졸업 요건은 JSON 객체여야 합니다.')
    for key in ('department', 'cohort', 'total_credits', 'category_minimums', 'area_minimums', 'required_courses', 'catalog'):
        if key not in rules:
            raise ValueError(f'졸업 요건에 {key} 항목이 없습니다.')
    if not all(isinstance(rules[k], str) and rules[k].strip() for k in ('department', 'cohort')):
        raise ValueError('department와 cohort는 비어 있지 않은 문자열이어야 합니다.')
    number(rules['total_credits'], '졸업 학점', 1)
    for key in ('category_minimums', 'area_minimums'):
        if not isinstance(rules[key], dict):
            raise ValueError(f'{key}는 객체여야 합니다.')
        for label, value in rules[key].items():
            if not isinstance(label, str) or not label.strip():
                raise ValueError('영역 이름은 비어 있을 수 없습니다.')
            number(value, label)
    if set(rules['category_minimums']) - set(CATEGORIES):
        raise ValueError('지원하지 않는 이수 구분입니다.')
    if not isinstance(rules['catalog'], list) or not rules['catalog']:
        raise ValueError('catalog에 과목을 한 개 이상 등록하세요.')
    ids = set()
    for c in rules['catalog']:
        if not isinstance(c, dict) or any(k not in c for k in ('id', 'name', 'credits', 'category', 'area', 'terms', 'prerequisites')):
            raise ValueError('과목의 id, name, credits, category, area, terms, prerequisites를 확인하세요.')
        if not isinstance(c['id'], str) or not c['id'].strip() or c['id'] in ids:
            raise ValueError('학수번호는 비어 있지 않은 고유 문자열이어야 합니다.')
        ids.add(c['id'])
        if not isinstance(c['name'], str) or not c['name'].strip():
            raise ValueError('과목 이름을 입력하세요.')
        number(c['credits'], c['id'], 0.5, 30)
        if c['category'] not in CATEGORIES or not isinstance(c['area'], str):
            raise ValueError('과목 구분 또는 교양 영역을 확인하세요.')
        if c['category'] == '교양' and c['area'] not in rules['area_minimums']:
            raise ValueError(f"{c['id']}: 교양 영역을 area_minimums에 등록하세요.")
        if not isinstance(c['terms'], list) or not c['terms'] or any(type(t) is not int or t not in (1, 2) for t in c['terms']):
            raise ValueError('terms에는 개설 학기 [1], [2], [1, 2]만 사용할 수 있습니다.')
        if not isinstance(c['prerequisites'], list) or any(not isinstance(p, str) for p in c['prerequisites']):
            raise ValueError('prerequisites는 학수번호 목록이어야 합니다.')
    if not isinstance(rules['required_courses'], list) or any(not isinstance(x, str) or x not in ids for x in rules['required_courses']):
        raise ValueError('필수 과목이 catalog에 없습니다.')
    catalog = {c['id']: c for c in rules['catalog']}
    visited, active = set(), set()
    def visit(cid):
        if cid in active:
            raise ValueError('선수과목 관계에 순환이 있습니다.')
        if cid in visited:
            return
        active.add(cid)
        for p in catalog[cid]['prerequisites']:
            if p not in ids:
                raise ValueError(f'{cid}: 존재하지 않는 선수과목 {p}')
            visit(p)
        active.remove(cid)
        visited.add(cid)
    for cid in ids:
        visit(cid)
    return rules


def parse_csv(raw):
    if isinstance(raw, bytes):
        try:
            raw = raw.decode('utf-8-sig')
        except UnicodeDecodeError:
            raise ValueError('CSV를 UTF-8 형식으로 저장해주세요.') from None
    reader = csv.DictReader(io.StringIO(raw.lstrip('\ufeff')))
    if not reader.fieldnames or not {'course_id', 'grade'} <= set(reader.fieldnames):
        raise ValueError('CSV에 course_id,grade 열이 필요합니다.')
    return list(reader)


def audit(rules, rows, term=1, credit_limit=18):
    validate_rules(rules)
    if term not in (1, 2):
        raise ValueError('학기는 1 또는 2여야 합니다.')
    credit_limit = number(credit_limit, '수강 상한', 0, 30)
    catalog = {c['id']: c for c in rules['catalog']}
    passed, seen, warnings = set(), Counter(), []
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError(f'{i}행: 올바른 수강 내역이 아닙니다.')
        cid = str(row.get('course_id') or '').strip()
        grade = str(row.get('grade') or '').strip().upper()
        if not cid and not grade:
            continue
        if cid not in catalog:
            raise ValueError(f'{i}행: 미등록 학수번호 {cid}. 졸업 요건 catalog에 먼저 등록하세요.')
        if grade not in GRADES:
            raise ValueError(f'{i}행: 성적 {grade}를 확인하세요. 수강 중은 IP로 입력하세요.')
        seen[cid] += 1
        if grade not in FAILED:
            passed.add(cid)
    for cid, count in seen.items():
        if count > 1:
            warnings.append(f'{catalog[cid]["name"]}: 재수강/중복 {count}건 → 통과한 과목은 1회만 인정')
    credits, areas = Counter(), Counter()
    for cid in passed:
        c = catalog[cid]
        credits[c['category']] += float(c['credits'])
        if c['category'] == '교양':
            areas[c['area']] += float(c['credits'])
    total = sum(credits.values())
    deficits = {k: max(0, float(v) - credits[k]) for k, v in rules['category_minimums'].items()}
    area_deficits = {k: max(0, float(v) - areas[k]) for k, v in rules['area_minimums'].items()}
    missing = sorted(set(rules['required_courses']) - passed)
    # Prerequisites on the path to an uncompleted mandatory course get priority.
    needed = set(missing)
    def ancestors(cid):
        for p in catalog[cid]['prerequisites']:
            if p not in passed and p not in needed:
                needed.add(p)
                ancestors(p)
    for cid in missing:
        ancestors(cid)
    candidates, blocked = [], []
    for cid, c in catalog.items():
        if cid in passed:
            continue
        reasons, score = [], 0
        if cid in missing:
            reasons.append('지정 필수 미이수'); score += 100
        if cid in needed - set(missing):
            reasons.append('필수 과목의 선수과목'); score += 90
        if deficits.get(c['category'], 0):
            reasons.append(f"{c['category']} {deficits[c['category']]:g}학점 부족"); score += 30
        if c['category'] == '교양' and area_deficits.get(c['area'], 0):
            reasons.append(f"{c['area']} 영역 {area_deficits[c['area']]:g}학점 부족"); score += 50
        if not reasons and total < float(rules['total_credits']):
            reasons.append('졸업 총학점 보충'); score += 5
        if not reasons:
            continue
        if len(set(c['terms'])) == 1:
            reasons.append('연 1회 개설'); score += 10
        unavailable = []
        if term not in c['terms']:
            unavailable.append('선택 학기 미개설')
        prerequisites = [p for p in c['prerequisites'] if p not in passed]
        if prerequisites:
            unavailable.append('선수 미이수: ' + ', '.join(catalog[p]['name'] for p in prerequisites))
        item = dict(c, score=score, reason=' · '.join(reasons))
        if unavailable:
            blocked.append(dict(item, blocked_reason=' / '.join(unavailable)))
        else:
            candidates.append(item)
    candidates.sort(key=lambda c: (-c['score'], c['id']))
    # Greedy priority plan. Recheck deficits to avoid filling the same area repeatedly.
    plan, plan_credits, projected, projected_areas = [], 0, credits.copy(), areas.copy()
    for c in candidates:
        useful = (c['id'] in needed or projected[c['category']] < float(rules['category_minimums'].get(c['category'], 0))
                  or (c['category'] == '교양' and projected_areas[c['area']] < float(rules['area_minimums'].get(c['area'], 0)))
                  or total + plan_credits < float(rules['total_credits']))
        if useful and plan_credits + float(c['credits']) <= credit_limit:
            plan.append(c)
            plan_credits += float(c['credits'])
            projected[c['category']] += float(c['credits'])
            if c['category'] == '교양':
                projected_areas[c['area']] += float(c['credits'])
    remaining = max(0, float(rules['total_credits']) - total)
    return dict(department=rules['department'], cohort=rules['cohort'], total=total,
                total_required=float(rules['total_credits']), total_remaining=remaining,
                credits=dict(credits), areas=dict(areas), deficits=deficits, area_deficits=area_deficits,
                passed=sorted(passed), missing_required=missing, candidates=candidates, blocked=blocked,
                plan=plan, plan_credits=plan_credits, term=term, warnings=warnings,
                eligible=not (remaining or any(deficits.values()) or any(area_deficits.values()) or missing))


def local_answer(question, result, rules):
    shared = result.get('shared_summary')
    if shared and any(word in question for word in ('교양', '전공', '학점', '졸업', '남')):
        from credit_summary import calculate_summary
        checked = calculate_summary(shared['rows'], shared['required'], shared['completed'], shared['including'])
        subject = '교양' if '교양' in question else '전공' if '전공' in question else ''
        details = ' / '.join(f"{r['구분']}: {r['이수 완료 기준 부족']:g}학점 부족" for r in checked['rows'] if subject in r['구분'])
        return (f"공유된 졸업 학점 현황 기준으로 {shared['completed']:g}/{shared['required']:g}학점 이수, "
                f"{checked['remaining']:g}학점 부족입니다. 현재 수강을 모두 통과하면 {checked['projected_remaining']:g}학점 부족입니다.\n\n"
                + (details or '해당 구분의 학점 현황이 입력되지 않았습니다.')
                + '\n\n과목별 이수 여부는 입력한 수강 내역에서 별도로 확인합니다. 부족 학점은 서로 합산하지 않습니다.')
    names = {c['id']: c['name'] for c in rules['catalog']}
    if '교양' in question:
        lines = [f'{k}: {v:g}학점 부족' for k, v in result['area_deficits'].items() if v]
        return '교양 영역 진단: ' + (' / '.join(lines) if lines else '모든 교양 영역 최소 학점을 충족했습니다.')
    if any(word in question for word in ('추천', '다음', '우선', '필수')):
        plan = ', '.join(c['name'] for c in result['plan']) or '추천 가능한 과목 없음'
        missing = ', '.join(names[cid] for cid in result['missing_required']) or '없음'
        return f'미이수 지정 필수: {missing}\n\n다음 학기 추천: {plan} (총 {result["plan_credits"]:g}학점). 선수과목과 개설 학기를 반영한 우선순위이며 시간표는 별도로 확인하세요.'
    if any(word in question for word in ('전공', '학점', '졸업', '남')):
        detail = ' / '.join(f'{k} {v:g}학점 부족' for k, v in result['deficits'].items())
        return f'총 {result["total"]:g}/{result["total_required"]:g}학점 이수, 총학점 {result["total_remaining"]:g}학점 부족입니다.\n\n{detail}\n\n영역 부족 학점은 총학점에 포함되므로 서로 합산하지 않습니다.'
    return '현재는 기본 규칙 안내 모드입니다. “전공 학점이 얼마나 남았어?”, “미달 교양은?”, “다음 학기 추천해줘”를 질문해보세요.'
