#!/usr/bin/env python3
"""판별로 공식 홈페이지 문구를 비교한다. 원문과 요청 오류 내용은 저장하지 않는다."""
import datetime
import hashlib
import json
import pathlib
import re
import unicodedata
from html.parser import HTMLParser
from urllib.error import HTTPError
from urllib.parse import urldefrag, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.robotparser import RobotFileParser

ROOT = pathlib.Path(__file__).resolve().parent.parent
AGENT = "MagaziiBot/1.0"
MAX_BYTES = 4 * 1024 * 1024
MAX_LINES = 1500
MAX_REDIRECTS = 5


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
        raise ValueError("unsafe URL")
    return parts


def download(opener, url, *, robots=False):
    origin = urlsplit(url)
    visited = set()
    policies = {}
    for _ in range(MAX_REDIRECTS + 1):
        url = urldefrag(url).url
        parts = checked_url(url, origin)
        if url in visited:
            raise ValueError("redirect loop")
        visited.add(url)
        if not robots:
            root = urljoin(url, "/robots.txt")
            if root not in policies:
                raw, _ = download(opener, root, robots=True)
                rules = RobotFileParser()
                rules.parse(raw.decode("utf-8-sig").splitlines())
                policies[root] = rules
            if not policies[root].can_fetch(AGENT, url):
                raise ValueError("robots denied")

        request = Request(url, headers={"User-Agent": AGENT, "Accept-Encoding": "identity"})
        try:
            response = opener.open(request, timeout=15)
        except HTTPError as error:
            with error:
                if robots and error.code in (404, 410):
                    return b"", None
                if error.code not in (301, 302, 303, 307, 308) or not error.headers.get("Location"):
                    raise
                target = urljoin(url, error.headers["Location"])
                checked_url(target, parts)
                url = target
                continue
        with response:
            if response.status != 200:
                raise ValueError("incomplete response")
            kind = response.headers.get_content_type()
            if robots and kind == "text/html":
                raise ValueError("invalid robots response")
            if not robots and kind not in ("text/html", "application/xhtml+xml"):
                raise ValueError("unexpected content type")
            raw = response.read(MAX_BYTES + 1)
            size = response.headers.get("Content-Length")
            if len(raw) > MAX_BYTES or (size is not None and int(size) != len(raw)):
                raise ValueError("invalid response size")
            return raw, response.headers.get_content_charset()
    raise ValueError("too many redirects")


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
    raise ValueError("invalid encoding")


def fetch(url):
    raw, charset = download(build_opener(NoRedirect()), url)
    body = decode_page(raw, charset)
    if len(body) <= 2000 or re.search(
            r"<title[^>]*>\s*(?:access denied|just a moment|forbidden|captcha|접근 차단)",
            body, re.I):
        raise ValueError("short or blocked page")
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


def collect_board(config, today, cache):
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
        if site.get("last_attempt") == today:
            continue
        site["last_attempt"] = today
        try:
            url = meta["url"]
            if url not in cache:
                cache[url] = None
                cache[url] = norm(fetch(url))
            lines = cache[url]
            if not lines:
                raise ValueError("no usable text")
            current = snapshot(lines)
            item = change_item(today, dom, meta["who"], old, current["lines"])
        except Exception as error:
            # 응답, URL 및 예외 문자열에는 개인정보가 포함될 수 있다.
            site["failures"] = site.get("failures", 0) + 1
            print("skip", board["id"], dom, type(error).__name__, "failures", site["failures"])
            continue
        site.update(current, who=meta["who"], failures=0)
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
    print("total", sum(collect_board(config, today, cache) for config in boards))


if __name__ == "__main__":
    main()
