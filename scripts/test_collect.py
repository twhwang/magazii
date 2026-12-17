"""Run from the repository root with python -m unittest discover -s scripts."""
import html
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from email.message import Message
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

import collect


class Response(io.BytesIO):
    status = 200

    def __init__(self, raw, kind="text/html"):
        super().__init__(raw)
        self.headers = Message()
        self.headers["Content-Type"] = kind


def redirect(location):
    headers = Message()
    headers["Location"] = location
    return HTTPError("https://a.test/", 302, "redirect", headers, io.BytesIO())


class RequestTests(unittest.TestCase):
    def test_encodings(self):
        page = "<p>진료 일정 안내</p>"
        for charset in ("euc-kr", "ks_c_5601-1987", "utf-8", None):
            with self.subTest(charset=charset):
                self.assertEqual(collect.decode_page(page.encode("euc-kr"), charset), page)
        meta = '<meta http-equiv="Content-Type" content="text/html; charset=EUC-KR">'
        self.assertEqual(collect.decode_page((meta + page).encode("cp949"), None), meta + page)
        self.assertEqual(collect.decode_page(page.encode("utf-8-sig"), "euc-kr"), page)
        with self.assertRaises(ValueError):
            collect.decode_page(b"\xff", None)

    def test_redirect_and_charset(self):
        opener = Mock()
        body = "<div>진료 일정 안내</div>" + " " * 2100
        opener.open.side_effect = [
            Response(b"User-agent: *\nAllow: /", "text/plain"), redirect("/home"),
            Response(body.encode("cp949"), "text/html; charset=euc-kr"),
        ]
        with patch.object(collect, "build_opener", return_value=opener):
            self.assertEqual(collect.fetch("https://a.test/"), body)
        self.assertEqual([call.args[0].full_url for call in opener.open.call_args_list],
                         ["https://a.test/robots.txt", "https://a.test/", "https://a.test/home"])

    def test_reject_loop_unsafe_or_disallowed_destination(self):
        for location in ("/", "/private", "http://a.test/", "https://b.test/",
                         "file:///sample", "https://user@a.test/"):
            with self.subTest(location=location):
                opener = Mock()
                opener.open.side_effect = [
                    Response(b"User-agent: *\nDisallow: /private", "text/plain"),
                    redirect(location),
                ]
                with self.assertRaises(ValueError):
                    collect.download(opener, "https://a.test/")
                self.assertEqual(opener.open.call_count, 2)

    def test_html_robots_is_absent_only_on_success(self):
        for kind in ("text/html", "application/xhtml+xml", "text/plain"):
            with self.subTest(kind=kind):
                opener = Mock()
                opener.open.side_effect = [
                    Response(b"<!DOCTYPE html><html>\nUser-agent: *\nDisallow: /\n</html>", kind),
                    Response(b"home"),
                ]
                self.assertEqual(collect.download(opener, "https://a.test/")[0], b"home")
                self.assertEqual(opener.open.call_count, 2)

    def test_fixed_error_codes_from_requests(self):
        def allow():
            return Response(b"User-agent: *\nAllow: /", "text/plain")

        cases = [
            ("robots", [Response(b"User-agent: *\nDisallow: /", "text/plain")]),
            ("http_status", [HTTPError("https://a.test/robots.txt", 403, "private", {},
                                      io.BytesIO(b"<html>restricted</html>"))]),
            ("http_status", [allow(), HTTPError("https://a.test/", 503, "private", {}, io.BytesIO())]),
            ("redirect", [allow(), redirect("/")]),
            ("redirect", [allow(), redirect("https://other.test/")]),
            ("timeout", [allow(), URLError(TimeoutError("private"))]),
            ("network", [allow(), URLError("private")]),
            ("decode", [allow(), Response(b"\xff")]),
            ("content_type", [allow(), Response(b"private", "image/png")]),
            ("blocked", [allow(), Response(b"<title>Access denied</title>")]),
            ("short_page", [allow(), Response(b"<p>private</p>")]),
        ]
        for expected, sequence in cases:
            with self.subTest(expected=expected):
                opener = Mock()
                opener.open.side_effect = sequence
                with patch.object(collect, "build_opener", return_value=opener):
                    self.assertEqual(collect.collect_lines("https://a.test/"), ([], expected))
                self.assertEqual(opener.open.call_count, len(sequence))

    def test_http_failure_and_truncation(self):
        for result in (HTTPError("https://a.test/", 503, "unavailable", {}, io.BytesIO()),
                       Response(b"short"), Response(b"binary", "image/png")):
            opener = Mock()
            if isinstance(result, Response):
                result.headers["Content-Length"] = "9999"
            opener.open.side_effect = [
                HTTPError("https://a.test/robots.txt", 404, "missing", {}, io.BytesIO()), result,
            ]
            with self.assertRaises((HTTPError, ValueError)):
                collect.download(opener, "https://a.test/")
            self.assertEqual(opener.open.call_count, 2)


class SnapshotTests(unittest.TestCase):
    def test_replay_saved_lines_with_noise_does_not_publish(self):
        # 실제 판 자료는 읽기만 한다. 실패해도 원문을 로그에 출력하지 않는다.
        for path in (collect.ROOT / "data/boards").glob("*/snap/state.json"):
            state = json.loads(path.read_text(encoding="utf-8"))
            for site in state["sites"].values():
                old = collect.clean(site["lines"])
                page = "".join(f"<p>{html.escape(line)}</p>" for line in site["lines"])
                current = collect.norm(page + "<p>누적 방문자 123명</p><p>김**님 예약</p>")
                item = collect.change_item("2026-06-01", "a.test", "a", old, current)
                self.assertTrue(item is None, "unchanged snapshot produced an item")


class BoardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        self.config = folder / "board.json"
        self.state = folder / "snap/state.json"
        self.auto = folder / "auto.json"
        self.auto.write_text("[]", encoding="utf-8")
        self.sites = {f"{key}.test": {"who": key, "url": f"https://{key}.test/"}
                      for key in ("a", "b")}
        self.config.write_text(json.dumps({"id": "sample", "sites": self.sites}), encoding="utf-8")
        self.log = io.StringIO()

    def run_day(self, day, *responses, retry=False):
        with patch.object(collect, "fetch", side_effect=responses) as fetch, redirect_stdout(self.log):
            collect.collect_board(self.config, day, {}, retry_slot=retry)
        self.assertEqual(fetch.call_count, len(responses))
        return json.loads(self.state.read_text(encoding="utf-8"))["sites"]

    def test_noise_only_keeps_empty_feed_and_cleans_legacy_snapshot(self):
        stable = "공휴일 휴진 안내"
        legacy = [stable, "김**님이 예약했어요", "특가 안내", "방문자 123명", "현재 11:00"]
        self.state.parent.mkdir()
        self.state.write_text(json.dumps({"sites": {"a.test": {
            "who": "a", **collect.snapshot(legacy),
        }}}), encoding="utf-8")
        noise = [
            "누적 1,234건", "오늘 456명", "TODAY: 99", "슬라이드 02 / 12", "조회수 987",
            "오늘 : 123", "접속 135", "카운터 4567", "전체 486", "금일 120",
            "오후 3시 20분", "10 : 34 : 56", "방금 5분 전", "김*수", "이 ○ ○", "박OO님",
            "최●● 접수", "예약자 안내", "홍** 상담", "시술 1.9만원", "행사 9,900 원",
            "할 인 안내", "２０％ OFF", "혜택가 안내", "한정 1 + 1", "₩ 10000", "시술 전후 사진",
        ]
        html = "".join(f"<p>{line}</p>" for line in [stable, *noise])
        sites = self.run_day("2026-06-01", html, html)
        for site in sites.values():
            self.assertEqual(site["lines"], [stable])
            self.assertEqual(site["n"], 1)
        self.run_day("2026-06-02", html.replace("456", "789"), f"<p>{stable}</p>")
        self.assertEqual(self.auto.read_text(encoding="utf-8"), "[]")

    def test_keep_dated_notices_and_ignore_clock_updates(self):
        self.run_day("2026-06-01", "<p>야간 진료 안내</p>", "<p>진료 일정 안내</p>")
        self.run_day("2026-06-02", "<p>야간 진료 안내</p><p>6/6 공휴일 휴진</p>",
                     "<p>진료 일정 안내</p><p>오전 09:45 현재</p>")
        items = json.loads(self.auto.read_text(encoding="utf-8"))
        self.assertEqual(len(items), 1)
        self.assertIn("6/6 공휴일 휴진", items[0]["body"])

    def test_failure_isolation_daily_count_and_recovery(self):
        baseline = "<p>진료 일정 안내</p>"
        changed = "<p>공휴일 휴진 안내</p>"
        first = self.run_day("2026-06-01", baseline, baseline)
        self.assertEqual(self.auto.read_text(encoding="utf-8"), "[]")
        failed = self.run_day("2026-06-02", TimeoutError("private detail"), changed)
        self.assertEqual(failed["a.test"]["failures"], 1)
        self.assertNotIn("private detail", self.log.getvalue())
        self.assertEqual(self.run_day("2026-06-02"), failed)
        failed = self.run_day("2026-06-03", "<p>실시간 예약</p>", changed)
        self.assertEqual(failed["a.test"]["failures"], 2)
        for key in ("lines", "n", "sha"):
            self.assertEqual(failed["a.test"][key], first["a.test"][key])
        recovered = self.run_day("2026-06-04", changed, changed)
        self.assertEqual(recovered["a.test"]["failures"], 0)
        items = json.loads(self.auto.read_text(encoding="utf-8"))
        self.assertEqual([item["who"] for item in items], ["a", "b"])
        self.assertIn("새로 나타난 문구: ‘공휴일 휴진 안내’", items[0]["body"])
        self.assertIn("사라진 문구: ‘진료 일정 안내’", items[0]["body"])

    def test_only_retry_failed_site_once_and_count_days(self):
        day = "2026-06-01"
        page = "<p>진료 일정 안내</p>"
        first = self.run_day(day, TimeoutError("private detail"), page)
        self.assertEqual(first["a.test"]["last_error"], "timeout")
        self.assertEqual(self.run_day(day), first)
        error = HTTPError("https://a.test/private-url", 503, "private reason", {},
                          io.BytesIO(b"private body"))
        second = self.run_day(day, error, retry=True)
        self.assertEqual(second["a.test"]["last_error"], "http_status")
        self.assertEqual(second["a.test"]["failures"], 1)
        self.assertTrue(second["a.test"]["retry_used"])
        self.assertEqual(second["b.test"], first["b.test"])
        self.assertEqual(self.run_day(day, retry=True), second)
        self.assertEqual(self.run_day(day), second)
        for output in (self.log.getvalue(), self.state.read_text(), self.auto.read_text()):
            self.assertNotIn("private", output)
        next_day = self.run_day("2026-06-02", OSError("private"), page)
        self.assertEqual(next_day["a.test"]["failures"], 2)
        self.assertFalse(next_day["a.test"]["retry_used"])
        recovered = self.run_day("2026-06-02", page, retry=True)
        self.assertEqual(recovered["a.test"]["failures"], 0)
        self.assertIsNone(recovered["a.test"]["last_error"])
        self.assertEqual(self.auto.read_text(), "[]")

    def test_legacy_failure_retry_and_first_success(self):
        day = "2026-06-01"
        self.state.parent.mkdir()
        old = {"who": "a", "lines": [], "sha": "", "n": 0, "last_attempt": day, "failures": 1}
        self.state.write_text(json.dumps({"sites": {"a.test": old}}), encoding="utf-8")
        page = "<p>진료 일정 안내</p>"
        result = self.run_day(day, page, page, retry=True)
        for site in result.values():
            self.assertEqual(site["failures"], 0)
            self.assertIsNone(site["last_error"])
        self.assertEqual(self.run_day(day, retry=True), result)
        self.assertEqual(self.auto.read_text(), "[]")

    def test_shared_url_caches_code_without_exception_text(self):
        self.sites["b.test"]["url"] = self.sites["a.test"]["url"]
        self.config.write_text(json.dumps({"id": "sample", "sites": self.sites}), encoding="utf-8")
        result = self.run_day("2026-06-01", RuntimeError("private detail"))
        self.assertEqual([site["last_error"] for site in result.values()], ["unknown", "unknown"])
        self.assertNotIn("private", self.log.getvalue() + self.state.read_text())

    def test_second_schedule_flag_from_environment(self):
        with patch.object(collect, "ROOT", self.config.parent), patch.object(
                collect, "collect_board", return_value=0) as run, redirect_stdout(self.log):
            config = self.config.parent / "data/boards/board/board.json"
            config.parent.mkdir(parents=True)
            config.write_text("{}", encoding="utf-8")
            for flag in ("false", "true"):
                with patch.dict(os.environ, {"COLLECT_RETRY": flag}):
                    collect.main()
                self.assertEqual(run.call_args.kwargs["retry_slot"], flag == "true")

    def test_failure_before_first_success_and_snapshot_limit(self):
        long_page = "".join(f"<p>안내 항목 {i}</p>" for i in range(1510))
        failed = self.run_day("2026-06-01", OSError(), long_page)
        self.assertEqual(failed["a.test"]["lines"], [])
        self.assertEqual(failed["a.test"]["failures"], 1)
        self.assertEqual(len(failed["b.test"]["lines"]), 1500)
        self.assertEqual(failed["b.test"]["n"], 1510)
        self.run_day("2026-06-02", long_page, long_page)
        self.assertEqual(self.auto.read_text(encoding="utf-8"), "[]")


if __name__ == "__main__":
    unittest.main()
