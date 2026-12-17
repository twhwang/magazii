#!/usr/bin/env python3
"""행안부 의원 인허가 자료로 판별 공개 JSON 세 개를 갱신한다."""
import json
import math
import os
import re
import sys
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, unquote, urlencode
from urllib.request import HTTPRedirectHandler, build_opener

BOARDS = Path(__file__).resolve().parents[1] / "data/boards"
API = "https://apis.data.go.kr/1741000/clinics/info"
PAGE_SIZE = 100
KST = timezone(timedelta(hours=9))


class RefreshError(Exception):
    """운영 로그에 남겨도 되는 고정 문구만 사용한다."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request_url(key, district, page):
    # unquote_plus는 Decoding 키의 '+'를 공백으로 바꾸므로 사용하지 않는다.
    params = {
        "serviceKey": unquote(key) if "%" in key else key,
        "pageNo": page,
        "numOfRows": PAGE_SIZE,
        "returnType": "json",
        "cond[ROAD_NM_ADDR::LIKE]": district,
    }
    return API + "?" + urlencode(params, quote_via=quote)


def read_page(opener, url):
    with opener.open(url, timeout=30) as response:
        if response.status != 200:
            raise RefreshError("HTTP 응답 오류")
        limit = 4 * 1024 * 1024
        raw = response.read(limit + 1)
        if len(raw) > limit:
            raise RefreshError("응답 크기 초과")
    return json.loads(raw.decode("utf-8-sig"))


def fetch_district(key, district):
    opener = build_opener(NoRedirect())
    rows, seen = [], set()
    total = None
    page = 1
    while total is None or len(rows) < total:
        for attempt in range(7):
            try:
                data = read_page(opener, request_url(key, district, page))
                break
            except (OSError, ValueError):
                # 서버가 연결을 끊거나 응답이 깨진 경우만 다시 시도한다. 원인 문구는 남기지 않는다.
                if attempt == 6:
                    raise RefreshError("요청 반복 실패")
                time.sleep(3 * 2 ** attempt)
        time.sleep(1.0)
        response = data["response"]
        code = str(response["header"]["resultCode"])
        if code not in ("0", "00", "0000", "NORMAL_SERVICE"):
            raise RefreshError("공공데이터 API 오류")
        body = response["body"]
        count = int(body["totalCount"])
        if not 0 < count <= 200_000 or (total is not None and count != total):
            raise RefreshError("응답 건수 불일치 또는 빈 결과")
        total = count
        items = body["items"]
        if isinstance(items, dict):
            items = items["item"]
        if isinstance(items, dict):
            items = [items]
        if (int(body.get("pageNo", page)) != page or not isinstance(items, list)
                or len(items) != min(PAGE_SIZE, total - len(rows))):
            raise RefreshError("누락되거나 순서가 잘못된 페이지")
        for row in items:
            number = row.get("MNG_NO")
            if not number or number in seen:
                raise RefreshError("관리번호 누락 또는 중복")
            seen.add(number)
            rows.append(row)
        page += 1
    return rows


def parse_date(value):
    value = str(value).strip()
    return datetime.strptime(value, "%Y%m%d" if len(value) == 8 else "%Y-%m-%d").date()


def district_name(board):
    region = board["region"]
    return f'{region["sido"]} {region["sigungu"]}'


def location(row, district, dongs):
    road = " ".join(row["ROAD_NM_ADDR"].split())
    if not road.startswith(district + " "):
        return None
    lot = " ".join((row.get("LOTNO_ADDR") or "").split())
    dong = next((d for d in dongs if re.search(
        r"\(\s*" + re.escape(d) + r"(?=[,\s)])", road)), None)
    if not dong and lot.startswith(district + " "):
        dong = next((d for d in dongs if d in lot.split()), None)
    if not dong:
        return None
    road = road[len(district):]
    match = re.search(r"(?:^|\s)([^\s,()]+(?:로|길))\s+(지하\s*)?(\d+(?:-\d+)?)",
                      road)
    if not match:
        raise RefreshError("도로명 건물번호를 확인할 수 없음")
    building = match[1] + " " + ("지하 " if match[2] else "") + match[3]
    level = re.search(r"(지하|B)?\s*(?<!\d)(\d{1,2})\s*층", road[match.end():], re.I)
    floor = int(level[2]) * (-1 if level[1] else 1) if level else None
    return dong, building, floor


def subject_label(row, subjects):
    names = re.split(r"[,，/;·\s]+", row.get("MDEXM_SBJCT_CN_NM") or "")
    short = {"피부과": "피부", "성형외과": "성형"}
    return "+".join(short.get(s, s) for s in subjects if s in names)


def public_text(value):
    if (not isinstance(value, str) or not value.strip() or len(value) > 150
            or re.search(r"[<>\x00-\x1f]|https?://|@|0\d{1,2}[-. ]?\d{3,4}[-. ]?\d{4}", value)):
        raise RefreshError("공개용 명칭 또는 주소 확인 필요")
    return value.strip()


def month_index(day):
    return day.year * 12 + day.month - 1


def monthly_counts(opened, closed, start, stop):
    active = (sum(n for m, n in opened.items() if m < start)
              - sum(n for m, n in closed.items() if m < start))
    result = []
    for index in range(start, stop):
        active += opened[index] - closed[index]
        year, month = divmod(index, 12)
        result.append({"m": f"{year:04}-{month + 1:02}", "n": opened[index],
                       "c": closed[index], "t": active})
    return result


def summarize(board, rows, today, start):
    district = district_name(board)
    clinics, new = [], []
    opened, closed = Counter(), Counter()
    stop = month_index(today)
    bad = 0
    for row in rows:
        try:
            if (row.get("MDLCR_INST_BTP_NM") or row.get("BZSTAT_SE_NM")) != "의원":
                continue
            label = subject_label(row, board["specialty"])
            if not label:
                continue
            address = location(row, district, board["region"]["dongs"])
            if not address:
                continue
            dong, building, floor = address
            building = public_text(building)
            permit = parse_date(row["LCPMT_YMD"])
            if permit > today:
                continue
            status = str(row["SALS_STTS_CD"]).zfill(2)
            endings = [parse_date(row[field]) for field in ("CLSBIZ_YMD", "LCPMT_RTRCN_YMD")
                       if row.get(field)]
            end = min(endings) if endings else None
            if (end and end < permit) or (not end and status not in ("01", "02")):
                raise RefreshError("영업 상태 또는 종료일 확인 필요")
            month = month_index(permit)
            opened[month] += 1
            if end:
                closed[month_index(end)] += 1

            active = status == "01" and (not end or end > today)
            is_new = stop - 24 <= month < stop
            if not (active or is_new):
                continue
            area = float(row["GFA"])
            if not math.isfinite(area) or area < 0:
                raise RefreshError("면적 확인 필요")
            if active:
                clinics.append({"f": floor, "a": round(area, 1), "y": permit.year, "d": dong,
                                "s": label, "c": None, "sat": None, "sun": None, "b": building})
            if is_new:
                new.append({"name": public_text(row["BPLC_NM"]), "date": permit.isoformat(),
                            "f": floor, "a": round(area), "addr": building})

        except (RefreshError, KeyError, ValueError, TypeError):
            bad += 1  # 형식이 깨진 개별 행은 건너뛰고 개수만 센다. 내용은 남기지 않는다.
    print("건너뛴 행", bad)
    if bad > 0.10 * (len(clinics) + bad):
        raise RefreshError("형식 오류 행이 너무 많음")
    if not clinics:
        raise RefreshError("영업 중인 의원이 없어 기존 자료 유지")
    clinics.sort(key=lambda r: (r["d"], -r["y"], r["b"], r["f"] or 0, r["a"], r["s"]))
    new.sort(key=lambda r: (r["date"], r["name"], r["addr"]))
    return {"clinics.json": clinics, "monthly.json": monthly_counts(opened, closed, start, stop),
            "new.json": new}


def existing(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def carry_hours(old, current):
    def signature(row):
        return tuple(row[k] for k in ("d", "b", "f", "y", "a", "s"))

    previous = Counter(map(signature, old))
    incoming = Counter(map(signature, current))
    unique = {signature(r): r for r in old if previous[signature(r)] == 1}
    for row in current:
        key = signature(row)
        if incoming[key] == 1 and key in unique:
            row.update({field: unique[key].get(field) for field in ("c", "sat", "sun")})


def refresh_all(root, key, today):
    cache, pending = {}, {}
    stop = month_index(today)
    for config in sorted(root.glob("*/board.json")):
        folder = config.parent
        board = existing(config)
        district = district_name(board)
        if district not in cache:
            cache[district] = fetch_district(key, district)
        history = existing(folder / "monthly.json")
        # 새 판은 기존 시작월이 없으므로 최근 24개월로 시작한다.
        start = month_index(date.fromisoformat(history[0]["m"] + "-01")) if history else stop - 24
        if start >= stop or (history and history[-1]["m"] >= today.strftime("%Y-%m")):
            raise RefreshError("기존 통계 기간 확인 필요")
        result = summarize(board, cache[district], today, start)
        carry_hours(existing(folder / "clinics.json"), result["clinics.json"])
        for name, records in result.items():
            path = folder / name
            if not path.exists() or existing(path) != records:
                pending[path] = json.dumps(records, ensure_ascii=False, indent=1, allow_nan=False) + "\n"
        print(folder.name, "영업", len(result["clinics.json"]), "신규", len(result["new.json"]))

    # 모든 판의 페이지와 변환을 검증한 뒤에만 파일을 갱신한다.
    if key:
        decoded = unquote(key) if "%" in key else key
        for content in pending.values():
            if any(form in content for form in (key, decoded, quote(decoded, safe=""))):
                raise RefreshError("인증 정보 반영 차단")
    for path, content in pending.items():
        path.write_text(content, encoding="utf-8")


def main():
    key = os.environ.get("DATA_GO_KR_KEY", "").strip()
    if not key:
        print("건너뜀")
        return 0
    try:
        refresh_all(BOARDS, key, datetime.now(KST).date())
    except RefreshError as error:
        print(f"갱신 실패: {error}", file=sys.stderr)
        return 1
    except Exception:
        # HTTP 예외와 원본 응답에는 인증 정보가 포함될 수 있다.
        print("갱신 실패: 요청, 응답 형식 또는 파일을 확인하세요.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
