# 데이터 계약 (v0.2)

모든 화면과 위젯은 `data/*.json`만 읽는다. 수집·회원·디자인 작업은 이 형식을 바꾸지 않고 붙는다. 형식을 바꿔야 하면 먼저 이 문서를 고치고 Claude의 검토를 받는다. 모든 JSON은 UTF-8, 날짜는 `YYYY-MM-DD`.

## 지역·진료과목 축 (v0.2, 설계 방향)
서면은 첫 번째 지역일 뿐이다. 데이터는 ‘판’(지역 × 진료과목) 단위로 나눈다.
- 판 식별자: `<지역>-<진료과목>` 예) `busan-seomyeon-derm`(현재 기본 판).
- 판별 데이터는 `data/boards/<판>/` 아래에 둔다: `clinics.json` `monthly.json` `new.json` `changes.json` `auto.json` `articles.json` `snap/state.json`. 공통 기사(제도·트렌드)는 `data/shared/changes.json`, `data/shared/articles.json`.
- 판 설정 파일 `data/boards/<판>/board.json`: `id` · `name`(‘부산 서면 피부·성형’) · `region`(`{sido, sigungu, dongs[]}` 또는 도로명 범위) · `specialty`(진료과목 키워드 목록) · `sites`(추적 홈페이지 `{도메인:{who,url}}`) · `default`(true/false).
- 화면과 위젯은 `?board=<판>`(없으면 default 판)을 받아 해당 경로의 파일을 읽는다. 공통 항목과 판별 항목을 합쳐 보여 준다.
- **전환 규칙:** 현재의 `data/*.json`은 당분간 그대로 둔다. 전환 작업은 Claude가 한 번에 하고, 그 전까지 다른 에이전트는 경로를 바꾸지 않는다. 새 코드는 경로를 설정에서 받도록 짠다(‘서면’ 하드코딩 금지).
- 판 활성화: 회원이 있는 판만 일일 수집 대상으로 한다.

## 원칙
- 사실만 기록한다. 해석은 `articles.json`의 편집자 해석 구간에서만 한다.
- 가격·할인·시술 전후 사진·특정 의원 평가는 어떤 파일에도 넣지 않는다.
- `clinics.json`은 **의도적으로 의원 이름과 식별자가 없다.** 집계 단위(층·면적·개설연도·건물)만 둔다. 이름이 필요한 정보(신규 인허가, 변화 항목)는 사실 기록으로만 쓰고, 순위·비교에 쓰지 않는다.
- 모든 항목에 출처(`src`)와 관측일(`obs`)이 있어야 한다.

## 파일
| 파일 | 내용 | 갱신 |
|---|---|---|
| `clinics.json` | 서면 영업 피부·성형 의원 집계 단위 197건 | 월 1회(공공 인허가 자료) |
| `monthly.json` | 월별 개폐업 시계열 | 월 1회 |
| `new.json` | 최근 새 인허가 의원(이름 포함) | 월 1회 |
| `changes.json` | 편집한 ‘오늘 바뀐 것’ 항목 | 수시, 편집자 |
| `auto.json` | 자동 감지한 홈페이지 문구 변화 | 매일, 수집 스크립트 |
| `articles.json` | 항목별 상세 기사 본문 | 수시, 편집자 |
| `snap/state.json` | 추적 홈페이지의 정규화 텍스트 기준본 | 매일, 수집 스크립트 |

## 스키마

### clinics.json (배열)
`f` 층(정수, 없으면 null) · `a` 면적㎡(소수 1자리) · `y` 개설연도 · `d` 동 · `s` 진료과목 구분 · `c` 평일 마감 시각(시, 소수 가능, 모르면 null) · `sat` 토요일 진료 · `sun` 일요일 진료 · `b` 도로명 건물(‘중앙대로 677’ 형식)

### monthly.json (배열, 월 오름차순)
`m` 'YYYY-MM' · `n` 새 인허가 수 · `c` 영업 종료 수 · `t` 신고 의원 수(휴업 포함)

### new.json (배열)
`name` · `date` 인허가일 · `f` 층 · `a` 면적 · `addr` 도로명

### changes.json / auto.json (배열, 최신 순 권장)
`id`(고유, auto는 `autoYYYYMMDD-도메인`) · `date` · `tag`(‘경쟁 변화’ ‘시장’ ‘제도’ ‘트렌드’ 중 하나) · `who` · `title` · `body`(2문장 이내) · `src` · `obs`(‘12/15 관측’ 형식) · `kind`(‘사실’) · `pick`(고른 이유 한 문장) · 선택: `ahead`(true면 앞으로 시행될 일정)

### articles.json (객체, 키는 changes의 id 또는 i1~i3)
`lede` · `sections[]`(`h`, 그리고 `p[]` | `bullets[]` | `table{head[],rows[][]}` 중 하나 이상) · `watch`(다음에 볼 것) · `srcs[][제목, url]` · 선택 `dyn`(‘c4’ ‘floors’ ‘hours’: 화면이 데이터로 그리는 블록) · 이번 호 기사는 `meta`(tag/date/title/src/obs/kind/pick)와 `back`

### snap/state.json
`date` · `sites{도메인:{who,lines[≤1500],n,sha}}`

## 변경 규칙
1. 필드 추가는 허용(기존 필드는 유지). 삭제·이름 변경은 금지.
2. 새 파일을 만들면 이 표에 추가한다.
3. 화면은 모르는 필드를 무시해야 하고, 파일이 없으면 빈 배열로 취급한다.
