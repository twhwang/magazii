#!/usr/bin/env python3
"""판별로 공식 홈페이지 문구를 비교한다. 원문과 요청 오류 내용은 저장하지 않는다."""
import datetime
import hashlib
import json
import os
import pathlib
import re
import unicodedata
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urldefrag, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.robotparser import RobotFileParser

ROOT = pathlib.Path(__file__).resolve().parent.parent
AGENT = "MagaziiBot/1.0"
MAX_BYTES = 4 * 1024 * 1024
MAX_LINES = 1500
MAX_REDIRECTS = 5


class FetchError(ValueError):
    """수집기가 직접 판별한 고정 코드만 전달한다."""

    CODES = {"robots", "redirect", "http_status", "timeout", "decode", "network",
             "content_type", "response_size", "blocked", "short_page", "empty", "config"}

    def __init__(self, code):
        self.code = code if code in self.CODES else "unknown"
        super().__init__(self.code)


def error_code(error):
    if isinstance(error, FetchError):
        return error.code
    if isinstance(error, HTTPError):
        return "redirect" if 300 <= error.code < 400 else "http_status"
    if isinstance(error, URLError):
        return "timeout" if isinstance(error.reason, TimeoutError) else "network"
    if isinstance(error, TimeoutError):
        return "timeout"
    if isinstance(error, UnicodeDecodeError):
        return "decode"
    if isinstance(error, OSError):
        return "network"
    return "unknown"


class NoRedirect(HTTPRedirectHandler):
    # 목적지와 robots.txt를 확인한 뒤 직접 따라간다.
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def checked_url(url, origin):
    parts = urlsplit(url)
    if (parts.scheme not in ("http", "https") or not parts.hostname
            or parts.username is not None or "\\" in url
            or parts.port not in (None, 443 if parts.scheme == "https" else 80)
            or (origin.scheme == "https" and parts.scheme != "https")
            or parts.hostname.removeprefix("www.") != origin.hostname.removeprefix("www.")):
        raise FetchError("config")
    return parts


def download(opener, url, *, robots=False):
    origin = urlsplit(url)
    visited = set()
    policies = {}
    for _ in range(MAX_REDIRECTS + 1):
        url = urldefrag(url).url
        parts = checked_url(url, origin)
        if url in visited:
            raise FetchError("redirect")
        visited.add(url)
        if not robots:
            root = urljoin(url, "/robots.txt")
            if root not in policies:
                raw, _ = download(opener, root, robots=True)
                rules = RobotFileParser()
                rules.parse(raw.decode("utf-8-sig").splitlines())
                policies[root] = rules
            if not policies[root].can_fetch(AGENT, url):
                raise FetchError("robots")

        request = Request(url, headers={"User-Agent": AGENT, "Accept-Encoding": "identity"})
        try:
            response = opener.open(request, timeout=15)
        except HTTPError as error:
            with error:
                if robots and error.code in (404, 410):
                    return b"", None
                if error.code not in (301, 302, 303, 307, 308) or not error.headers.get("Location"):
                    raise
                try:
                    target = urljoin(url, error.headers["Location"])
                    checked_url(target, parts)
                except ValueError:
                    raise FetchError("redirect") from None
                url = target
                continue
        with response:
            if response.status != 200:
                raise FetchError("http_status")
            kind = response.headers.get_content_type()
            if robots and kind in ("text/html", "application/xhtml+xml"):
                return b"", None
            if not robots and kind not in ("text/html", "application/xhtml+xml"):
                raise FetchError("content_type")
            raw = response.read(MAX_BYTES + 1)
            size = response.headers.get("Content-Length")
            if len(raw) > MAX_BYTES or (size is not None and
                                       (not size.isdecimal() or int(size) != len(raw))):
                raise FetchError("response_size")
            # 일부 서버는 홈페이지 HTML을 text/plain으로 돌려준다.
            if robots and re.match(br"(?:\xef\xbb\xbf)?\s*<(?:!doctype\s+html|html|head|body)\b",
                                   raw, re.I):
                return b"", None
            return raw, response.headers.get_content_charset()
    raise FetchError("redirect")


def decode_page(raw, charset):
    # 선언이 없거나 틀린 한국어 페이지도 손실 없이 읽는다.
    meta = re.search(br"""<meta\b[^>]*?\bcharset\s*=\s*['"]?\s*([\w.-]+)""",
                     raw[:8192], re.I)
    labels = (charset, meta[1].decode("ascii") if meta else None)
    encodings = ["utf-8-sig", "cp949"]
    for label in labels:
        if not label:
            continue
        key = label.lower().replace("_", "-")
        if key in ("euc-kr", "cp949", "windows-949", "ks-c-5601-1987", "x-windows-949"):
            encodings.reverse()
            break
        if key in ("utf-8", "utf8"):
            break
    if raw.startswith(b"\xef\xbb\xbf"):
        encodings = ["utf-8-sig"]
    for encoding in encodings:
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise FetchError("decode")


def fetch(url):
    raw, charset = download(build_opener(NoRedirect()), url)
    body = decode_page(raw, charset)
    if re.search(
            r"<title[^>]*>\s*(?:access denied|just a moment|forbidden|captcha|접근 차단)",
            body, re.I):
        raise FetchError("blocked")
    if len(body) <= 2000:
        raise FetchError("short_page")
    return body


class PageText(HTMLParser):
    HIDDEN = {"script", "style", "noscript", "svg"}
    BLOCK = {"p", "div", "li", "br", "h1", "h2", "h3", "h4", "tr", "a", "section"}

    def __init__(self):
        super().__init__()
        self.hidden = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in self.HIDDEN:
            self.hidden += 1
        if not self.hidden and tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.HIDDEN and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


# 판정뿐 아니라 기준본 저장 전에도 같은 규칙을 적용한다.
NOISE = re.compile(
    r"^[\d\s,.:/+~\-|()]+(?:명|건|개|회|번|분|일|위)?$"
    r"|방문자|누적|실시간|접속자|조회|카운트|카운터|오늘.*진료시간은"
    r"|(?:오늘|금일|어제|전체|현재|방문|접속|총)\s*[:=]?\s*[\d,]+(?:\s|$)"
    r"|(?:슬라이드|페이지|slide|page)\s*\d+\s*/\s*\d+"
    r"|(?:today|total|views?|visitors?|hits?)\s*[:=]?\s*\d"
    r"|\d\s*(?:명|건|개|회|샷|분\s*전|초\s*전|시간\s*전)"
    r"|\d\s*:\s*\d{2}|\d\s*시(?!술)|(?:오전|오후|[ap]\.?m\.?)\s*\d"
    r"|[*○●◯〇□■•×◉]|[가-힣]\s*[ox](?:\s*[가-힣ox])?|[ox]{2}\s*[가-힣]"
    r"|님|예\s*약|상담|접수|신청자|고객명|환자명|이름\s*[:：]|성명|개인정보|전화|사업자"
    r"|0\d{1,2}[-.\s]?\d{3,4}[-.\s]?\d{4}|@|[<>]"
    r"|가\s*격|비용|금액|수가표|할\s*인|특가|특별가|최저가|정상가|정가|증정|쿠폰|혜택|이벤트가|한정가"
    r"|무료|반값|프로모션|부가세|vat|sale|discount|\boff\b|[₩$%]|krw"
    r"|\d,\d{3}|\d\s*(?:천|만|억|원|퍼센트)|만\s*원|[일이삼사오육칠팔구십백천만]\s*(?:만|천)\s*원"
    r"|\d\s*\+\s*\d|\d\.\d+\s*~|전\s*[·/ㆍ-]?\s*후|before\s*.{0,4}after"
    r"|후기|리뷰|순위|저작권|copyright|맨위로",
    re.I,
)


def clean(lines):
    seen = {}
    for line in lines:
        line = re.sub(r"\s+", " ", line).strip()
        if not 4 <= len(line) <= 1000:
            continue
        check = unicodedata.normalize("NFKC", line)
        check = re.sub(r"[\u200b-\u200f\ufeff]", "", check)
        if not NOISE.search(check):
            seen[line] = None
    return list(seen)


def norm(raw):
    page = PageText()
    page.feed(raw)
    page.close()
    return clean("".join(page.parts).split("\n"))


def snapshot(lines):
    return {
        "lines": lines[:MAX_LINES],
        "n": len(lines),
        "sha": hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16],
    }


def change_item(today, dom, who, old, current):
    if not old:
        return None
    before, after = set(old), set(current)
    parts = []
    for label, lines, other in (("새로 나타난 문구", current, before),
                                ("사라진 문구", old, after)):
        changes = [f"‘{line}’" for line in lines if line not in other and len(line) <= 80]
        if changes:
            parts.append(label + ": " + " / ".join(changes[:6]))
    if not parts:
        return None
    return {
        "id": "auto%s-%s" % (today.replace("-", ""), dom.split(".")[0]),
        "date": today, "tag": "경쟁 변화", "who": who,
        "title": f"{who} 공식 홈페이지 문구 변화 감지",
        "body": " · ".join(parts) + ". 원문 비교만 한 자동 기록이며, 의미 해석은 하지 않았습니다.",
        "src": "병원 공식 홈페이지", "obs": today[5:].replace("-", "/") + " 자동 관측",
        "kind": "사실",
        "pick": "공식 홈페이지의 변화는 경쟁 의원이 무엇을 앞세우는지 보여 주는 신호라서 올렸습니다.",
    }


def collect_lines(url):
    # 여러 판이 URL을 공유해도 같은 결과와 오류 코드를 사용한다.
    try:
        lines = norm(fetch(url))
        return (lines, None) if lines else ([], "empty")
    except Exception as error:
        return [], error_code(error)


def collect_board(config, today, cache, *, retry_slot=False):
    board = json.loads(config.read_text(encoding="utf-8"))
    state_path = config.parent / "snap/state.json"
    auto_path = config.parent / "auto.json"
    state = (json.loads(state_path.read_text(encoding="utf-8"))
             if state_path.exists() else {"sites": {}})
    auto = json.loads(auto_path.read_text(encoding="utf-8")) if auto_path.exists() else []
    ids = {item["id"] for item in auto}
    new = []
    for dom, meta in board.get("sites", {}).items():
        if not isinstance(meta, dict):
            meta = {}
        site = state["sites"].setdefault(dom, {
            "who": meta.get("who", ""), "lines": [], "n": 0, "sha": "",
        })
        # 구 기준본에서도 민감한 줄을 제거한다. 삭제 기사로 발행하지 않는다.
        old = clean(site["lines"])
        if old != site["lines"]:
            site.update(snapshot(old))
        same_day = site.get("last_attempt") == today
        failures = site.get("failures", 0)
        if same_day and (not retry_slot or not failures or site.get("retry_used")):
            continue
        site.update(last_attempt=today, retry_used=retry_slot)
        url = meta.get("url")
        try:
            if not isinstance(url, str) or not url or not meta.get("who"):
                raise FetchError("config")
            if url not in cache:
                cache[url] = collect_lines(url)
            lines, code = cache[url]
            if code:
                raise FetchError(code)
            current = snapshot(lines)
            item = change_item(today, dom, meta["who"], old, current["lines"])
        except Exception as error:
            # 재시도 실패도 같은 날에는 한 번만 집계한다.
            site["failures"] = failures if same_day else failures + 1
            site["last_error"] = error_code(error)
            print("skip", board["id"], dom, site["last_error"], "failures", site["failures"])
            continue
        site.update(current, who=meta["who"], failures=0, last_error=None)
        if item and item["id"] not in ids:
            new.append(item)
            ids.add(item["id"])

    state["date"] = today
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, ensure_ascii=False, separators=(",", ":")),
                          encoding="utf-8")
    if new or not auto_path.exists():
        auto_path.write_text(json.dumps((new + auto)[:40], ensure_ascii=False, indent=1),
                             encoding="utf-8")
    print(board["id"], "new items", len(new))
    return len(new)


def main():
    kst = datetime.timezone(datetime.timedelta(hours=9))
    today = datetime.datetime.now(kst).date().isoformat()
    cache = {}
    boards = sorted((ROOT / "data/boards").glob("*/board.json"))
    retry_slot = os.environ.get("COLLECT_RETRY") == "true"
    total = sum(collect_board(config, today, cache, retry_slot=retry_slot) for config in boards)
    print("total", total)


if __name__ == "__main__":
    main()
