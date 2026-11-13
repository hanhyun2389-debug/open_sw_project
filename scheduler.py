"""Bounded exhaustive search over sections. Hard constraints are never relaxed."""
import math
import re
import unicodedata

DAYS = ['월', '화', '수', '목', '금']
MAJOR_CATEGORIES = {'전공필수', '전공선택'}


def minutes(value):
    if not isinstance(value, str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d', value):
        raise ValueError('시간은 HH:MM 형식이어야 합니다.')
    h, m = map(int, value.split(':'))
    return h * 60 + m


def validate_offerings(rows, catalog):
    if not isinstance(rows, list):
        raise ValueError('강좌 데이터는 JSON 목록이어야 합니다.')
    ids = set()
    for row in rows:
        if not isinstance(row, dict) or any(k not in row for k in ('section_id', 'course_id', 'term', 'meetings')):
            raise ValueError('section_id, course_id, term, meetings 항목이 필요합니다.')
        if not isinstance(row['section_id'], str) or not row['section_id'].strip() or row['section_id'] in ids:
            raise ValueError('분반 번호는 비어 있지 않은 고유 문자열이어야 합니다.')
        ids.add(row['section_id'])
        if row['course_id'] not in catalog:
            raise ValueError(f"미등록 과목: {row['course_id']}")
        if type(row['term']) is not int or row['term'] not in (1, 2):
            raise ValueError('강좌 학기는 1 또는 2여야 합니다.')
        if not isinstance(row['meetings'], list) or (not row['meetings'] and row.get('virtual') is not True):
            raise ValueError('분반에 하나 이상의 수업 시간이 필요합니다.')
        checked = []
        for m in row['meetings']:
            if not isinstance(m, dict) or any(k not in m for k in ('day', 'start', 'end')) or m['day'] not in DAYS:
                raise ValueError('수업 시간에 day(월~금), start, end가 필요합니다.')
            start, end = minutes(m['start']), minutes(m['end'])
            if end <= start:
                raise ValueError('수업 종료는 시작 시간보다 늦어야 합니다.')
            if any(day == m['day'] and start < b and a < end for day, a, b in checked):
                raise ValueError('같은 분반 안에 겹치는 수업 시간이 있습니다.')
            checked.append((m['day'], start, end))
    return rows


def parse_preferences(text, catalog=None, offerings=()):
    """Small transparent Korean grammar; unsupported text is never silently enforced."""
    values = {}
    patterns = [
        (r'(?:하루(?:에)?\s*)?최대\s*(\d+)\s*과목', 'max_daily'),
        (r'(?:주\s*)?(\d+)\s*일\s*공강', 'min_free_days'),
    ]
    for pattern, key in patterns:
        found = re.findall(pattern, text)
        if found:
            values[key] = int(found[-1])
    days = re.findall(r'([월화수목금])(?:요일)?\s*(?:은|는)?\s*공강', text)
    if days:
        values['off_days'] = sorted(set(days), key=DAYS.index)
    if re.search(r'공강(?:을)?\s*(?:만들|원|갖)', text) and 'min_free_days' not in values:
        values['min_free_days'] = 1
    if '공강' in text:
        values['prefer_free'] = True
    one_of = re.search(r'중(?:에서)?\s*(?:1\s*개|한\s*개|하나)', text)
    def compact_name(value):
        return re.sub(r'\s+', '', unicodedata.normalize('NFKC', value).casefold())
    compact = compact_name(text.replace('\n', ';'))
    named_one = re.search(r'(?:1개|한개|하나|1과목|한과목)만(?:포함|넣|듣)', compact)
    if one_of or named_one:
        if catalog is None:
            raise ValueError('과목 선택 조건을 해석하려면 과목 목록이 필요합니다.')
        matched = set()
        if one_of:
            for cid, c in catalog.items():
                name = compact_name(c['name'])
                if re.search(re.escape(name) + r'(?=$|[^\w]|중|과|와)', compact) or re.search(r'(?<!\w)' + re.escape(cid) + r'(?!\w)', text):
                    matched.add(cid)
            for section in offerings:
                if re.search(r'(?<!\w)' + re.escape(section['section_id']) + r'(?!\w)', text):
                    matched.add(section['course_id'])
            if len(matched) < 2:
                raise ValueError('“중 하나” 조건의 과목을 두 개 이상 찾지 못했습니다. 정확한 과목명 또는 괄호 안 수강번호를 입력하세요.')
        else:
            subject = re.split(r'[,;]', compact[:named_one.start()])[-1].lstrip('"“”\'')
            matches = {}
            for cid, c in catalog.items():
                name = compact_name(c['name'])
                if re.fullmatch(re.escape(name) + r'["“”\']?(?:수업|강좌|과목)?(?:은|는|을|를)?', subject):
                    matches[cid] = len(name)
            if not matches:
                raise ValueError('“한 개만 포함” 조건에 해당하는 강좌를 찾지 못했습니다. 엑셀의 과목명을 확인해주세요.')
            longest = max(matches.values())
            matched = {cid for cid, length in matches.items() if length == longest}
        values['exactly_one_groups'] = [sorted(matched)]
    return values


def solve(rules, offerings, remaining_required, completed, total_remaining, major_remaining,
          target=18, term=1, max_daily=3, min_free_days=1, off_days=(),
          prefer_free=True, earliest='09:00', latest='18:00', must_include=(), node_limit=200000,
          minimum_credits=0, candidate_ids=None, exactly_one_groups=(), mixed_schedule=False,
          liberal_count=None):
    catalog = {c['id']: c for c in rules['catalog']}
    validate_offerings(offerings, catalog)
    for label, value in [('남은 총학점', total_remaining), ('남은 전공필수 학점', major_remaining), ('목표 학점', target)]:
        if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value) or value < 0:
            raise ValueError(f'{label}은 0 이상의 숫자여야 합니다.')
    if term not in (None, 1, 2) or type(max_daily) is not int or not 1 <= max_daily <= 10 or type(min_free_days) is not int or not 0 <= min_free_days <= 5:
        raise ValueError('학기·하루 과목 수·공강 일수를 확인하세요.')
    if not set(off_days) <= set(DAYS):
        raise ValueError('공강 요일을 확인하세요.')
    lo, hi = minutes(earliest), minutes(latest)
    if lo >= hi:
        raise ValueError('수강 가능 종료 시간은 시작 시간보다 늦어야 합니다.')
    remaining_required, completed, must_include = set(remaining_required), set(completed), set(must_include)
    if not (remaining_required | completed | must_include) <= catalog.keys():
        raise ValueError('등록되지 않은 과목이 선택되었습니다.')
    if remaining_required & completed or must_include & completed:
        raise ValueError('미이수·반드시 포함할 과목과 이수 완료 과목이 중복됩니다.')
    if not remaining_required <= set(rules['required_courses']):
        raise ValueError('미이수 필수 목록에는 지정 필수만 선택하세요.')
    if major_remaining > total_remaining:
        raise ValueError('남은 전공필수 학점은 남은 총학점보다 클 수 없습니다.')
    required_credits = sum(float(catalog[c]['credits']) for c in remaining_required)
    if required_credits > total_remaining:
        raise ValueError('미이수 필수 과목의 학점 합계가 남은 총학점보다 큽니다.')
    if major_remaining < sum(float(catalog[c]['credits']) for c in remaining_required if catalog[c]['category'] == '전공필수'):
        raise ValueError('남은 전공필수 학점이 선택한 미이수 전공필수 과목의 합계보다 작습니다.')
    cap = min(float(target), float(total_remaining))
    if isinstance(minimum_credits, bool) or not isinstance(minimum_credits, (int, float)) or not math.isfinite(minimum_credits) or minimum_credits < 0:
        raise ValueError('이번 학기 필요한 학점은 0 이상의 숫자여야 합니다.')
    if minimum_credits > cap:
        raise ValueError('이번 학기 필요한 학점이 최대 수강 학점 또는 남은 총학점보다 큽니다.')
    candidates = set(catalog) if candidate_ids is None else set(candidate_ids)
    if not candidates <= catalog.keys():
        raise ValueError('등록되지 않은 추천 후보입니다.')
    if not must_include <= candidates:
        raise ValueError('반드시 포함할 과목을 추천 후보에도 추가하세요.')
    if liberal_count is not None and (type(liberal_count) is not int or liberal_count < 0):
        raise ValueError('교양 과목 수는 0 이상의 정수여야 합니다.')
    choice_groups = [set(group) for group in exactly_one_groups]
    for group in choice_groups:
        if not group or not group <= catalog.keys():
            raise ValueError('하나만 선택할 그룹에 등록된 과목을 지정하세요.')
        if len(group & must_include) > 1:
            raise ValueError('하나만 선택할 그룹의 여러 과목을 동시에 반드시 포함하도록 지정했습니다.')
    by_course = {}
    for section in offerings:
        by_course.setdefault(section['course_id'], []).append(section)
    groups, excluded = {}, []
    for cid, c in catalog.items():
        if cid in completed or cid not in candidates:
            continue
        reasons = []
        if term is not None and term not in c['terms']:
            reasons.append('학과 과목 정보상 미개설')
        missing = set(c['prerequisites']) - completed
        if missing:
            reasons.append('선수 미이수: ' + ', '.join(catalog[p]['name'] for p in sorted(missing)))
        sections = []
        for s in by_course.get(cid, ()):
            if term is not None and s['term'] != term:
                continue
            if any(m['day'] in off_days or minutes(m['start']) < lo or minutes(m['end']) > hi for m in s['meetings']):
                continue
            sections.append(s)
        if not sections:
            reasons.append('조건에 맞는 개설 분반 없음')
        if reasons:
            excluded.append({'course_id': cid, 'name': c['name'], 'reason': ' / '.join(reasons)})
        else:
            groups[cid] = sections
    order = sorted(groups, key=lambda cid: (cid not in must_include, cid not in remaining_required, catalog[cid]['category'] != '전공필수', cid))
    suffix_required = [0] * (len(order) + 1)
    suffix_credits = [0] * (len(order) + 1)
    suffix_liberal = [0] * (len(order) + 1)
    positions = {cid: i for i, cid in enumerate(order)}
    last_choices = [max((positions.get(cid, -1) for cid in group)) for group in choice_groups]
    course_kinds = {
        cid: '전공' if catalog[cid]['category'] in MAJOR_CATEGORIES else catalog[cid]['category']
        for cid in order
    }
    # Reserve enough credits for each missing kind, including before reaching a leaf.
    mixed_kinds = ('전공', '교양') if mixed_schedule else ()
    cheapest = {kind: [math.inf] * (len(order) + 1) for kind in mixed_kinds}
    for i in range(len(order) - 1, -1, -1):
        cid = order[i]
        credits = float(catalog[cid]['credits'])
        suffix_required[i] = suffix_required[i + 1] + (cid in remaining_required)
        suffix_credits[i] = suffix_credits[i + 1] + credits
        suffix_liberal[i] = suffix_liberal[i + 1] + (course_kinds[cid] == '교양')
        for kind in mixed_kinds:
            cheapest[kind][i] = min(cheapest[kind][i + 1], credits) if course_kinds[cid] == kind else cheapest[kind][i + 1]
    best, nodes, truncated = [], 0, False
    def search(i, selected, credits, req_count, major, liberal, occupied, day_courses):
        nonlocal nodes, truncated, best
        if nodes >= node_limit:
            truncated = True
            return
        nodes += 1
        if credits + suffix_credits[i] < minimum_credits:
            return
        if liberal_count is not None and not liberal <= liberal_count <= liberal + suffix_liberal[i]:
            return
        selected_ids = {s['course_id'] for s in selected}
        if any(i > last and not group & selected_ids for group, last in zip(choice_groups, last_choices)):
            return
        if mixed_schedule:
            selected_kinds = {course_kinds[s['course_id']] for s in selected}
            if credits + sum(cheapest[kind][i] for kind in mixed_kinds if kind not in selected_kinds) > cap:
                return
        if len(best) >= 3 and req_count + suffix_required[i] < best[-1]['score'][0]:
            return
        if i == len(order):
            if not must_include <= selected_ids or credits < minimum_credits:
                return
            if any(len(group & selected_ids) != 1 for group in choice_groups):
                return
            days = [d for d in DAYS if occupied.get(d)]
            gaps = sum(max(b for a, b in occupied[d]) - min(a for a, b in occupied[d]) - sum(b - a for a, b in occupied[d]) for d in days)
            score = (req_count, min(major, major_remaining), -len(days) if prefer_free else 0, -gaps, credits)
            item = dict(sections=list(selected), credits=credits, required_count=req_count, liberal_count=liberal,
                        major_credits=major, free_days=[d for d in DAYS if d not in days], gaps=gaps, score=score)
            best.append(item)
            best.sort(key=lambda x: x['score'], reverse=True)
            best = best[:3]
            return
        cid = order[i]
        c = catalog[cid]
        cr = float(c['credits'])
        exclusive_conflict = any(cid in group and group & selected_ids for group in choice_groups)
        if credits + cr <= cap and not exclusive_conflict:
            for s in groups[cid]:
                added = {}
                valid = True
                for m in s['meetings']:
                    d, a, b = m['day'], minutes(m['start']), minutes(m['end'])
                    if any(a < y and x < b for x, y in occupied.get(d, [])):
                        valid = False; break
                    added.setdefault(d, []).append((a, b))
                if not valid or any(len(day_courses.get(d, set())) >= max_daily for d in added):
                    continue
                new_occupied = {d: list(v) for d, v in occupied.items()}
                new_counts = {d: set(v) for d, v in day_courses.items()}
                for d, times in added.items():
                    new_occupied.setdefault(d, []).extend(times)
                    new_counts.setdefault(d, set()).add(cid)
                if len(new_occupied) > 5 - min_free_days:
                    continue
                children.append((i + 1, selected + [s], credits + cr, req_count + (cid in remaining_required),
                       major + (cr if c['category'] == '전공필수' else 0),
                       liberal + (c['category'] == '교양'), new_occupied, new_counts))
        if cid not in must_include:
            children.append((i + 1, selected, credits, req_count, major, liberal, occupied, day_courses))
        stack.extend(reversed(children))
    # Iterative DFS supports thousands of uploaded courses without a Python recursion limit.
    stack = [(0, [], 0, 0, 0, 0, {}, {})]
    while stack:
        if nodes >= node_limit:
            truncated = True
            break
        children = []
        search(*stack.pop())
    return dict(plans=best, optimal=not truncated, nodes=nodes, excluded=excluded,
                target=cap, remaining_required=sorted(remaining_required), major_remaining=major_remaining,
                total_remaining=total_remaining, minimum_credits=minimum_credits)


def demo_offerings(rules):
    rows = []
    # Two alternative sections per course. All weekly meetings belong to one section.
    for i, c in enumerate(rules['catalog']):
        for term in c['terms']:
            for j in range(2):
                hour = 9 + ((i // 5 + j * 2) % 5) * 2
                day = DAYS[(i + j * 2) % 5]
                rows.append(dict(section_id=f"{c['id']}-{term}-{j+1}", course_id=c['id'], term=term,
                                 instructor=f'예시 교수 {i+1}', room=f'예시관 {101+i}',
                                 meetings=[dict(day=day, start=f'{hour:02}:00', end=f'{hour+2:02}:00')]))
    return rows
