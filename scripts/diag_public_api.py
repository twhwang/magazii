#!/usr/bin/env python3
"""행안부 API 응답 형식 진단. 키와 요청 주소는 출력하지 않는다. 응답의 구조(키 이름·코드)만 출력한다."""
import json, os, re, sys
from urllib.parse import quote, unquote, urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None
key = os.environ.get("DATA_GO_KR_KEY", "").strip()
print("key set:", bool(key), "len>0:", len(key) > 0, "has%:", "%" in key, "has+:", "+" in key)
def scrub(t): return t.replace(key, "***") if key else t
def call(api, extra, label):
    p = {"serviceKey": unquote(key) if "%" in key else key, "pageNo": 1, "numOfRows": 3}
    p.update(extra)
    url = api + "?" + urlencode(p, quote_via=quote)
    print("---", label)
    try:
        r = build_opener(NoRedirect()).open(Request(url), timeout=30)
        raw = r.read(200000); ct = r.headers.get("Content-Type", "")
        print("status", r.status, "ctype", ct, "bytes", len(raw))
        t = raw.decode("utf-8-sig", "ignore")
        try:
            d = json.loads(t); print("json top keys:", list(d)[:6])
            resp = d.get("response", d)
            h = resp.get("header", {}) if isinstance(resp, dict) else {}
            print("header:", scrub(json.dumps(h, ensure_ascii=False))[:200])
            b = resp.get("body", {}) if isinstance(resp, dict) else {}
            print("body keys:", list(b)[:8] if isinstance(b, dict) else type(b), "totalCount:", b.get("totalCount") if isinstance(b, dict) else None)
            it = b.get("items") if isinstance(b, dict) else None
            print("items type:", type(it).__name__)
            first = (it[0] if isinstance(it, list) and it else (it.get("item") if isinstance(it, dict) else None))
            if isinstance(first, list) and first: first = first[0]
            if isinstance(first, dict): print("item fields:", sorted(first)[:60])
        except Exception as e:
            print("not json:", type(e).__name__, "| head:", scrub(re.sub(r"\s+", " ", t))[:300])
    except HTTPError as e:
        print("HTTPError", e.code, scrub(re.sub(r"\s+", " ", e.read(400).decode("utf-8", "ignore")))[:300])
    except (URLError, OSError) as e:
        print("net error", type(e).__name__, scrub(str(e))[:120])
A = "https://apis.data.go.kr/1741000/clinics/info"
call(A, {"returnType": "json", "cond[ROAD_NM_ADDR::LIKE]": "부산광역시 부산진구"}, "codex request shape")
call(A, {"returnType": "json"}, "no filter")
call("http://apis.data.go.kr/1741000/clinics/info", {"returnType": "json", "cond[ROAD_NM_ADDR::LIKE]": "부산광역시 부산진구"}, "http variant")
print("--- run codex fetch_district")
import traceback; sys.path.insert(0, os.path.dirname(__file__))
try:
    import refresh_public as R
    rows = R.fetch_district(key, "부산광역시 부산진구")
    print("fetched rows:", len(rows))
    import collections
    print("keys of row0:", sorted(rows[0])[:5])
except Exception as e:
    print("EXC", type(e).__name__, "| args are hidden")
    for f in traceback.extract_tb(e.__traceback__)[-4:]:
        print("  at", os.path.basename(f.filename), f.lineno, f.name, "|", (f.line or "")[:110])
