# 데이터 계약 (v0.2)

모든 화면과 위젯은 `data/` 아래 JSON만 읽는다. 수집·회원·디자인 작업은 이 형식을 바꾸지 않고 붙는다. 형식을 바꿔야 하면 먼저 이 문서를 고치고 Claude의 검토를 받는다. 모든 JSON은 UTF-8, 날짜는 `YYYY-MM-DD`.

## 판(지역 × 진료과목) 구조 (v0.2, 적용됨)
서면은 첫 번째 판일 뿐이다. 모든 데이터는 판 단위로 나뉜다.
```
data/boards.json                       판 목록 [{id,name,short,brand,default}]
data/boards/<판>/board.json            판 설정(지역, 진료과목, 추적 홈페이지 sites)
data/boards/<판>/{clinics,monthly,new,changes,auto,articles}.json
data/boards/<판>/snap/state.json       홈페이지 기준본
data/shared/{changes,articles}.json    모든 판이 공유하는 기사(제도 등)
```
- 판 식별자: `<지역>-<진료과목>` 예) `busan-seomyeon-derm`(현재 기본 판).
- `board.json`: `id` · `name` · `short`(화면 문구용 짧은 지역명) · `brand` · `default` · `region{sido,sigungu,dongs[]}` · `specialty[]` · `sites{도메인:{who,url}}`.
- 화면·위젯은 `?board=<판>`을 받는다. 없으면 직전에 고른 판(localStorage), 그다음 default. 판이 둘 이상이면 머리글에 판 선택이 생긴다. `embed.js`는 `data-board="<판>"`을 받는다.
- ‘오늘’ 피드는 판의 `auto.json` + 판의 `changes.json` + 공유 `changes.json`을 합쳐 보여 준다. 기사는 판 것이 공유 것을 덮어쓴다.
- 수집기(`scripts/collect.py`)는 `data/boards/*/board.json`을 모두 순회한다. 새 판은 폴더와 `board.json`을 만들고 `boards.json`에 한 줄 추가하면 된다(기준본이 없는 첫 수집은 변화로 기록하지 않는다).
- ‘이번 호’ 화면의 편집 문구는 판마다 `issue.json`에 둔다. 파일이 없으면 화면은 “이번 호는 준비 중” 안내를 보인다. 차트와 수치 문장은 `clinics.json`에서 화면이 계산한다.

## 원칙
- 사실만 기록한다. 해석은 `articles.json`의 편집자 해석 구간에서만 한다.
- 가격·할인·시술 전후 사진·특정 의원 평가는 어떤 파일에도 넣지 않는다.
- `clinics.json`은 **의도적으로 의원 이름과 식별자가 없다.** 집계 단위(층·면적·개설연도·건물)만 둔다. 이름이 필요한 정보(신규 인허가, 변화 항목)는 사실 기록으로만 쓰고, 순위·비교에 쓰지 않는다.
- 모든 항목에 출처(`src`)와 관측일(`obs`)이 있어야 한다.

## 파일
| 파일 | 내용 | 갱신 |
|---|---|---|
| `boards/<판>/clinics.json` | 서면 영업 피부·성형 의원 집계 단위 197건 | 월 1회(공공 인허가 자료) |
| `boards/<판>/monthly.json` | 월별 개폐업 시계열 | 월 1회 |
| `boards/<판>/new.json` | 최근 새 인허가 의원(이름 포함) | 월 1회 |
| `boards/<판>/changes.json`, `shared/changes.json` | 편집한 ‘오늘 바뀐 것’ 항목 | 수시, 편집자 |
| `boards/<판>/auto.json` | 자동 감지한 홈페이지 문구 변화 | 매일, 수집 스크립트 |
| `boards/<판>/issue.json` | ‘이번 호’ 편집 문구(제목, 요약, 해석, 트렌드 카드, 편집 메모) | 월 1회, 편집자 |
| `boards/<판>/articles.json`, `shared/articles.json` | 항목별 상세 기사 본문 | 수시, 편집자 |
| `boards/<판>/snap/state.json` | 추적 홈페이지의 정규화 텍스트 기준본 | 매일, 수집 스크립트 |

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

### issue.json (객체)
`label` · `title`(줄바꿈은 `\n`) · `dek`(`{n}`은 의원 수로 치환) · `floors_interp`(편집자 해석 한 단락) · `floors_src[]` · `hours_src[]` · `trend{title,text,note}` · `memo{chosen,skipped,next}`. 모든 문자열은 일반 텍스트(HTML 불가).

### snap/state.json
`date` · `sites{도메인:{who,lines[≤1500],n,sha,failures?,last_attempt?,last_error?,retry_used?}}`

- `failures`는 연속으로 실패한 수집일 수(기본 0)다. 같은 날 두 번 실패해도 한 번만 센다. 성공하면 0으로 초기화한다.
- `last_attempt`는 마지막 시도일(한국 시간)이다. `retry_used`는 그날 두 번째 예약 실행에서 이미 시도했는지 나타내는 불리언(기본 false)이다. 그날 첫 시도가 실패한 사이트만 두 번째 예약 실행에서 한 번 더 요청한다. 첫 실행이 누락됐다면 두 번째 실행에서 정상 수집한다. 수동 실행은 당일 재시도 기회를 소모하지 않는다.
- `last_error`는 마지막 실패의 종류다. 성공하면 null로 지운다. 기존 자료에 필드가 없으면 원인을 알 수 없다. 실패 응답 본문, 요청 URL, 예외 메시지는 저장하지 않는다.
  - `robots`(접근 금지), `redirect`(허용되지 않은 이동·루프·한도 초과), `http_status`(HTTP 오류), `timeout`(시간 초과), `decode`(디코딩 실패), `network`(기타 연결 실패)
  - `content_type`(응답 유형), `response_size`(크기·잘림), `blocked`(차단 페이지), `short_page`(짧은 페이지), `empty`(유효 문구 없음), `config`(설정 오류), `unknown`(기타)
- 네 필드는 수집기 내부용이며 화면에 표시하지 않는다.
- 실패하면 민감한 문구와 소음을 제외한 마지막 정상 기준본을 유지한다. 첫 성공 전에는 `lines`는 빈 배열, `n`은 0, `sha`는 빈 문자열이다.

## 변경 규칙
1. 필드 추가는 허용(기존 필드는 유지). 삭제·이름 변경은 금지.
2. 새 파일을 만들면 이 표에 추가한다.
3. 화면은 모르는 필드를 무시해야 하고, 파일이 없으면 빈 배열로 취급한다.
