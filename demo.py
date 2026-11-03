"""Fictional curricula for demonstration; never presented as official university rules."""
def course(cid, name, category, credits=3, area='', terms=(1, 2), prerequisites=()):
    return dict(id=cid, name=name, category=category, credits=credits, area=area,
                terms=list(terms), prerequisites=list(prerequisites))


def demo_rules(department='컴퓨터공학과'):
    common = [
        course('GE101', '논리적 글쓰기', '교양', area='인문·소통'),
        course('GE102', '철학과 삶', '교양', area='인문·소통'),
        course('GE201', '사회와 윤리', '교양', area='사회·윤리'),
        course('GE202', '디지털 시민과 법', '교양', area='사회·윤리'),
        course('GE301', '과학기술과 미래', '교양', area='과학·융합'),
        course('GE302', '기후와 지속가능성', '교양', area='과학·융합'),
        course('GE401', '실용영어', '교양', area='글로벌·언어'),
        course('GE402', '세계문화의 이해', '교양', area='글로벌·언어'),
        course('GE501', '예술의 이해', '교양', area='예술·체육'),
        course('GE502', '생활 스포츠', '교양', area='예술·체육'),
        course('EL101', '창업 입문', '일반선택'),
    ]
    if department == '컴퓨터공학과':
        major = [
            course('CS101', '프로그래밍 기초', '전공필수'),
            course('CS102', '이산수학', '전공필수', terms=(1,)),
            course('CS201', '자료구조', '전공필수', terms=(1,), prerequisites=('CS101',)),
            course('CS202', '컴퓨터구조', '전공필수', terms=(2,)),
            course('CS301', '알고리즘', '전공필수', terms=(2,), prerequisites=('CS201',)),
            course('CS302', '운영체제', '전공필수', terms=(1,), prerequisites=('CS202',)),
            course('CS401', '캡스톤 디자인', '전공필수', prerequisites=('CS301',)),
            course('CS210', '데이터베이스', '전공선택', prerequisites=('CS101',)),
            course('CS211', '웹 프로그래밍', '전공선택', prerequisites=('CS101',)),
            course('CS310', '인공지능 입문', '전공선택', prerequisites=('CS201',)),
            course('CS311', '컴퓨터 네트워크', '전공선택'),
            course('CS312', '소프트웨어 공학', '전공선택'),
        ]
    else:
        major = [
            course('BA101', '경영학 원론', '전공필수'),
            course('BA102', '경제학 원론', '전공필수'),
            course('BA201', '회계 원리', '전공필수', terms=(1,)),
            course('BA202', '마케팅 관리', '전공필수', terms=(2,), prerequisites=('BA101',)),
            course('BA301', '재무 관리', '전공필수', prerequisites=('BA201',)),
            course('BA302', '조직 행동', '전공필수', terms=(1,)),
            course('BA401', '경영 전략', '전공필수', prerequisites=('BA301',)),
            course('BA210', '소비자 행동', '전공선택'),
            course('BA211', '비즈니스 데이터 분석', '전공선택'),
            course('BA310', '인적자원 관리', '전공선택'),
            course('BA311', '국제 경영', '전공선택'),
            course('BA312', '서비스 운영', '전공선택'),
        ]
    return dict(department=department, cohort='2024학번 (가상 예시)', total_credits=130,
                category_minimums={'전공필수': 21, '전공선택': 39, '교양': 30},
                area_minimums={'인문·소통': 6, '사회·윤리': 3, '과학·융합': 3, '글로벌·언어': 6, '예술·체육': 3},
                required_courses=[c['id'] for c in major if c['category'] == '전공필수'],
                catalog=major + common,
                notes='실제 학교 규정이 아닌 시연용 요건입니다. 예시 과목 목록은 일부만 포함하므로 전체 졸업 계획에는 실제 전체 목록을 등록하세요.')


def demo_transcript(department='컴퓨터공학과'):
    ids = ['CS101', 'CS102', 'CS202', 'CS210'] if department == '컴퓨터공학과' else ['BA101', 'BA102', 'BA201', 'BA210']
    return [dict(course_id=cid, grade='A0') for cid in ids + ['GE101', 'GE201', 'GE401', 'GE501']]
