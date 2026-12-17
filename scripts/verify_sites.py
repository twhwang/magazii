#!/usr/bin/env python3
"""후보 홈페이지가 상호·주소·전화와 맞는지 대조한다. 결과만 docs/site_check.json에 쓴다. 키·로그인 없음."""
import json, re, pathlib, sys
from urllib.request import Request, build_opener
from urllib.parse import urlsplit
ROOT = pathlib.Path(__file__).resolve().parent.parent
UA = "MagaziiBot/1.0 (+https://twhwang.github.io/magazii/)"
def fetch(url):
    op = build_opener()
    r = op.open(Request(url, headers={"User-Agent": UA, "Accept-Language": "ko"}), timeout=25)
    raw = r.read(3_000_000)
    ct = r.headers.get("Content-Type", "")
    enc = re.search(r"charset=([\w-]+)", ct)
    cands = [enc.group(1)] if enc else []
    m = re.search(rb'charset=["\']?([\w-]+)', raw[:4000])
    if m: cands.append(m.group(1).decode())
    for e in cands + ["utf-8", "cp949"]:
        try: return r.geturl(), r.status, raw.decode(e)
        except Exception: pass
    return r.geturl(), r.status, raw.decode("utf-8", "ignore")
def text(h):
    h = re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", h)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h))
def digits(s): return re.sub(r"\D", "", s)
out = []
for c in json.load(open(ROOT / "scripts/site_candidates.json", encoding="utf-8")):
    r = {"who": c["who"], "url": c["url"]}
    if not c["url"]:
        r["result"] = "no-url"; out.append(r); continue
    pages = [c["url"]]
    root = "{0.scheme}://{0.netloc}/".format(urlsplit(c["url"]))
    if root != c["url"]: pages.append(root)
    for u in pages:
        key = "page" if u == c["url"] else "root"
        try:
            fu, st, h = fetch(u); t = text(h); td = digits(t)
            addr = c["address_on_site"]
            road = re.search(r"([가-힣0-9]+(?:로|길)\s?\d*번?길?\s?\d+)", addr)
            phone = [digits(p) for p in re.split(r"[/~,]", c["phone_on_site"]) if len(digits(p)) >= 8][:1]
            nm = re.sub(r"\s", "", c["name_on_site"])
            title = re.search(r"(?is)<title>(.*?)</title>", h)
            r[key] = {"final": fu, "status": st, "len": len(t),
                      "name": bool(nm) and nm in re.sub(r"\s", "", t),
                      "road": bool(road) and re.sub(r"\s", "", road.group(1)) in re.sub(r"\s", "", t),
                      "phone": bool(phone) and phone[0][-8:] in td,
                      "title": (title.group(1).strip()[:60] if title else "")}
        except Exception as e:
            r[key] = {"error": type(e).__name__ + ": " + str(e)[:80]}
    out.append(r)
(ROOT / "docs/site_check.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print("done", len(out))
