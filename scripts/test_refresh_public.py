"""공개 응답 형식을 본뜬 가상 자료만 사용한다. 외부 요청과 인증이 필요 없다."""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import refresh_public as refresh

FIXTURE = Path(__file__).with_name("fixtures") / "clinics_response.json"
BOARD = {
    "region": {"sido": "가상광역시", "sigungu": "예시구", "dongs": ["가동", "나동"]},
    "specialty": ["피부과", "성형외과"],
}
TODAY = date(2025, 4, 4)


def fixture():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


import refresh_public as _rp
_rp.time.sleep = lambda seconds: None  # 재시도 대기는 테스트에서 건너뛴다

class ApiTests(unittest.TestCase):
    def test_key_encoded_once(self):
        for value in ("+/=", "%2B%2F%3D", "%2b%2f%3d"):
            url = urlsplit(refresh.request_url(value, "가상광역시 예시구", 2))
            self.assertEqual(url.scheme, "https")
            self.assertIn("serviceKey=%2B%2F%3D&", url.query)
            args = parse_qs(url.query)
            self.assertEqual(args["serviceKey"], ["+/="])
            self.assertEqual(args["cond[ROAD_NM_ADDR::LIKE]"], ["가상광역시 예시구"])
            self.assertEqual(args["pageNo"], ["2"])
            self.assertEqual(args["returnType"], ["json"])

    def test_skip_without_key(self):
        output = io.StringIO()
        with patch.dict(os.environ, {}, clear=True), patch.object(refresh, "read_page") as read:
            with redirect_stdout(output):
                self.assertEqual(refresh.main(), 0)
            read.assert_not_called()
        self.assertIn("건너뜀", output.getvalue())

    def test_two_pages(self):
        first, last = fixture(), fixture()
        a = first["response"]["body"]
        b = last["response"]["body"]
        a["items"]["item"] = a["items"]["item"][:5]
        b["items"] = b["items"]["item"][5:]
        a["numOfRows"] = b["numOfRows"] = 5
        b["pageNo"] = "2"
        with patch.object(refresh, "PAGE_SIZE", 5), patch.object(
                refresh, "read_page", side_effect=[first, last]) as read:
            rows = refresh.fetch_district("", "가상광역시 예시구")
        self.assertEqual(len(rows), 8)
        self.assertIn("pageNo=2", read.call_args.args[1])

    def test_api_error_empty_partial_duplicate(self):
        error, empty, partial, duplicate = (fixture() for _ in range(4))
        error["response"]["header"]["resultCode"] = "30"
        empty["response"]["body"].update(items=[], totalCount=0)
        partial["response"]["body"]["totalCount"] += 1
        rows = duplicate["response"]["body"]["items"]["item"]
        rows[1]["MNG_NO"] = rows[0]["MNG_NO"]
        for data in (error, empty, partial, duplicate):
            with patch.object(refresh, "read_page", return_value=data):
                with self.assertRaises(refresh.RefreshError):
                    refresh.fetch_district("", "가상광역시 예시구")


class RefreshTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.board = self.root / "sample"
        self.board.mkdir()
        self.write("board.json", BOARD)
        self.write("monthly.json", [{"m": "2025-01", "n": 1, "c": 0, "t": 2}])
        self.write("new.json", [])
        self.write("clinics.json", [])

    def write(self, name, data):
        (self.board / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def read(self, name):
        return json.loads((self.board / name).read_text(encoding="utf-8"))

    def run_fixture(self, data):
        with patch.object(refresh, "read_page", return_value=data):
            refresh.refresh_all(self.root, "", TODAY)

    def test_cli_with_offline_http_response(self):
        response = io.BytesIO(FIXTURE.read_bytes())
        response.status = 200
        output = io.StringIO()
        with patch.dict(os.environ, {"DATA_GO_KR_KEY": "%2B%2F%3D"}), patch.object(
                refresh, "BOARDS", self.root), patch.object(
                refresh, "build_opener") as opener, patch.object(refresh, "datetime") as clock:
            clock.strptime = datetime.strptime
            clock.now.return_value = datetime(2025, 4, 4)
            opener.return_value.open.return_value = response
            with redirect_stdout(output), redirect_stderr(output):
                self.assertEqual(refresh.main(), 0)
        request = opener.return_value.open.call_args.args[0]
        self.assertEqual(urlsplit(request).hostname, "apis.data.go.kr")
        self.assertEqual(urlsplit(request).path, "/1741000/clinics/info")
        self.assertIn("serviceKey=%2B%2F%3D&", request)
        for marker in ("+/=", "%2B%2F%3D", "예시1의원", "sample-1"):
            self.assertNotIn(marker, output.getvalue())
        self.assertEqual(len(self.read("clinics.json")), 3)
        self.assertEqual(len(self.read("monthly.json")), 3)
        self.assertEqual(len(self.read("new.json")), 4)

    def test_filters_counts_and_anonymous_schema(self):
        self.run_fixture(fixture())
        clinics = self.read("clinics.json")
        self.assertEqual(len(clinics), 3)
        for row in clinics:
            self.assertEqual(set(row), {"f", "a", "y", "d", "s", "c", "sat", "sun", "b"})
        by_address = {row["b"]: row for row in clinics}
        self.assertEqual(by_address["예시로 12-3"], {
            "f": 4, "a": 120.6, "y": 2024, "d": "가동", "s": "피부+성형",
            "c": None, "sat": None, "sun": None, "b": "예시로 12-3",
        })
        self.assertEqual(by_address["샘플로10길 27"]["f"], -1)
        self.assertEqual(by_address["샘플로10길 27"]["d"], "나동")
        self.assertIsNone(by_address["예시로 18"]["f"])
        self.assertEqual(self.read("monthly.json"), [
            {"m": "2025-01", "n": 1, "c": 0, "t": 2},
            {"m": "2025-02", "n": 1, "c": 0, "t": 3},
            {"m": "2025-03", "n": 1, "c": 1, "t": 3},
        ])

    def test_no_partial_update_or_exception_details(self):
        before = {p: p.read_bytes() for p in self.board.glob("*.json")}
        output = io.StringIO()
        with patch.dict(os.environ, {"DATA_GO_KR_KEY": "+/="}), patch.object(
                refresh, "BOARDS", self.root), patch.object(
                refresh, "read_page", side_effect=OSError("private detail %2B%2F%3D")):
            with redirect_stderr(output), redirect_stdout(output):
                self.assertNotEqual(refresh.main(), 0)
        for marker in ("private detail", "%2B%2F%3D", "+/="):
            self.assertNotIn(marker, output.getvalue())
        self.assertEqual(before, {p: p.read_bytes() for p in self.board.glob("*.json")})

    def test_bad_values_keep_existing_data(self):
        for field, value in (("GFA", "NaN"), ("LCPMT_YMD", "20251301"),
                             ("BPLC_NM", "<script>")):
            data = fixture()
            data["response"]["body"]["items"]["item"][3][field] = value
            with self.assertRaises((refresh.RefreshError, ValueError)):
                self.run_fixture(data)
            self.assertEqual(self.read("clinics.json"), [])
            self.assertEqual(self.read("new.json"), [])

    def test_reflected_query_is_not_saved(self):
        data = fixture()
        data["response"]["body"]["items"]["item"][3]["BPLC_NM"] = "예시%2B%2F%3D의원"
        with patch.object(refresh, "read_page", return_value=data):
            with self.assertRaises(refresh.RefreshError):
                refresh.refresh_all(self.root, "+/=", TODAY)
        self.assertEqual(self.read("new.json"), [])

    def test_hours_match_uniquely_on_both_sides(self):
        self.run_fixture(fixture())
        original = self.read("clinics.json")
        hours = {"c": 18.5, "sat": True, "sun": False}
        old = [dict(row, **hours) for row in original]
        self.write("clinics.json", old)
        self.run_fixture(fixture())
        self.assertEqual(self.read("clinics.json"), old)
        for before, after in ((old * 2, original), (old, original * 2)):
            fresh = [row.copy() for row in after]
            refresh.carry_hours(before, fresh)
            self.assertEqual(fresh, after)
        for field in ("d", "b", "f", "y", "a", "s"):
            changed = [dict(old[0], **{field: "different"})]
            fresh = [original[0].copy()]
            refresh.carry_hours(changed, fresh)
            self.assertEqual(fresh, original[:1])

    def test_recent_24_completed_months_and_closed_permits(self):
        data = fixture()
        rows = data["response"]["body"]["items"]["item"]
        rows[0]["LCPMT_YMD"] = "20230331"
        rows[1]["LCPMT_YMD"] = "20230401"
        self.run_fixture(data)
        new = self.read("new.json")
        self.assertEqual([r["date"] for r in new], ["2023-04-01", "2025-02-01", "2025-03-05"])
        self.assertEqual(new[-1], {"name": "예시4의원", "date": "2025-03-05",
                                   "a": 77, "f": -1, "addr": "샘플로10길 27"})

    def test_shared_district_separate_boards_and_idempotence(self):
        other = self.root / "other"
        other.mkdir()
        board = dict(BOARD, specialty=["성형외과"])
        (other / "board.json").write_text(json.dumps(board), encoding="utf-8")
        with patch.object(refresh, "read_page", return_value=fixture()) as read:
            refresh.refresh_all(self.root, "", TODAY)
            self.assertEqual(read.call_count, 1)
        rows = json.loads((other / "clinics.json").read_text(encoding="utf-8"))
        self.assertEqual([r["s"] for r in rows], ["성형", "성형"])
        self.assertEqual(len(json.loads((other / "monthly.json").read_text(encoding="utf-8"))), 24)
        with patch.object(Path, "write_text") as write:
            self.run_fixture(fixture())
            write.assert_not_called()

    def test_invalid_second_board_does_not_update_first(self):
        other = self.root / "zz"
        other.mkdir()
        (other / "board.json").write_text(json.dumps(dict(BOARD, specialty=["안과"])),
                                        encoding="utf-8")
        with self.assertRaises(refresh.RefreshError):
            self.run_fixture(fixture())
        self.assertEqual(self.read("clinics.json"), [])


if __name__ == "__main__":
    unittest.main()
