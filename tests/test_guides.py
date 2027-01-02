import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import guides

LONG = "설정에서 2단계 인증을 켭니다. " * 20


class OfficialSiteTests(unittest.TestCase):
    def test_accepts_only_listed_official_sites(self):
        for url in ("https://kidc.eprivacy.go.kr/main.do", "https://support.google.com/accounts/answer/185839?hl=ko",
                    "https://www.kisa.or.kr/1"):
            self.assertIsNotNone(guides.official_site(url), url)

        for url in ("http://kidc.eprivacy.go.kr", "https://kidc.eprivacy.go.kr.evil.com", "https://evilgo.kr", "https://go.kr@evil.com",
                    "https://go.kr:8443/", "https://blog.naver.com/a", "https://support.google.com/accounts/thread/123",
                    "https://support.google.com/accounts/%74hread/1", "https://www.somecity.go.kr/bbs/free/1", "https://msit.go.kr/free/1",
                    "file:///etc/passwd", "https://[bad", "", None):
            self.assertIsNone(guides.official_site(url), url)

    def test_publisher_uses_most_specific_name_or_host(self):
        self.assertEqual(guides.publisher("https://kidc.eprivacy.go.kr/"), "개인정보보호위원회")
        self.assertEqual(guides.publisher("https://www.gov.kr/a"), "정부24")

    def test_redirect_outside_official_sites_is_refused(self):
        request = guides.urllib.request.Request("https://korea.kr/a")
        with self.assertRaises(ValueError):
            guides.OfficialOnlyRedirect().redirect_request(request, None, 302, "", {}, "https://evil.com/")


class FetchGuidesTests(unittest.TestCase):
    def test_keeps_only_readable_official_pages(self):
        pages = {"https://korea.kr/a": LONG, "https://korea.kr/short": "메뉴"}

        def download(url):
            if url not in pages:
                raise OSError("404")
            return url, pages[url]

        found, failed = guides.fetch_guides(["https://blog.example.com/x", "https://korea.kr/short", "https://korea.kr/gone", "https://korea.kr/a"],
                                    lambda html: html, download)
        self.assertEqual([guide["url"] for guide in found], ["https://korea.kr/a"])
        self.assertEqual(found[0]["publisher"], "대한민국 정책브리핑")
        self.assertEqual(failed, ["https://korea.kr/gone"])

    def test_missing_page_is_not_a_connection_failure(self):
        def download(url):
            raise guides.urllib.error.HTTPError(url, 404, "Not Found", {}, None)

        self.assertEqual(guides.fetch_guides(["https://korea.kr/none"], str, download), ([], []))

    def test_decodes_korean_page_without_header_charset(self):
        response = mock.MagicMock()
        response.__enter__.return_value = response
        response.headers.get_content_type.return_value = "text/html"
        response.headers.get_content_charset.return_value = None
        response.read.return_value = '<meta charset="euc-kr"><p>비밀번호</p>'.encode("euc-kr")
        response.geturl.return_value = "https://korea.kr/a"

        with mock.patch.object(guides.urllib.request, "build_opener") as opener:
            opener.return_value.open.return_value = response
            self.assertIn("비밀번호", guides.download_guide("https://korea.kr/a?b=1")[1])
            guides.download_guide("https://korea.kr/설정")
            requested = [call.args[0].full_url for call in opener.return_value.open.call_args_list]
            self.assertEqual(requested, ["https://korea.kr/a?b=1", "https://korea.kr/%EC%84%A4%EC%A0%95"])


class CatalogTests(unittest.TestCase):
    def test_saved_guides_are_official_and_expire(self):
        import json
        from datetime import date, timedelta

        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), guides.CATALOG_FILE)
        with open(path, encoding="utf-8") as file:
            entries = json.load(file)

        newest = max(date.fromisoformat(entry["checked"]) for entry in entries)
        oldest = min(date.fromisoformat(entry["checked"]) for entry in entries)
        self.assertEqual(len(guides.load_catalog(path, oldest)), len(entries))
        self.assertEqual(guides.load_catalog(path, newest + timedelta(days=guides.CATALOG_MAX_AGE_DAYS + 1)), [])

        for entry in entries:
            self.assertIsNotNone(guides.official_site(entry["url"]), entry["url"])
            source = guides.with_guide("", {**entry, "publisher": ""}, 9999)
            self.assertEqual(guides.unknown_addresses({"tips": [entry["text"]]}, source), [], entry["topic"])


class PlanTests(unittest.TestCase):
    def test_chosen_guide_ignores_bad_numbers(self):
        found = [{"url": "u1"}, {"url": "u2"}]
        self.assertEqual(guides.chosen_guide({"guide": 2}, found), {"url": "u2"})
        for number in (0, 3, -1):
            self.assertIsNone(guides.chosen_guide({"guide": number}, found))

    def test_with_guide_keeps_guide_when_article_is_long(self):
        guide = {"publisher": "p", "url": "https://korea.kr/a", "text": "방법"}
        text = guides.with_guide("기" * 500, guide, 200)
        self.assertEqual(len(text), 200)
        self.assertIn("https://korea.kr/a]\n방법", text)
        self.assertEqual(guides.with_guide("기사", None, 200), "기사")

    def test_unknown_addresses_are_found_anywhere_in_script(self):
        source = "[공식 안내: p, https://kidc.eprivacy.go.kr/main]"
        good = {"cuts": [{"line": "주소 확인", "visual": {"items": ["kidc.eprivacy.go.kr"]}}], "tips": ["Node.js 아님"]}
        self.assertEqual(guides.unknown_addresses(good, source), [])
        # 원문 이미지 주소는 화면에 나오지 않는다. www.는 같은 주소로 본다
        with_image = {**good, "images": [{"url": "https://cdn.example.com/a.png"}], "caution": "www.kidc.eprivacy.go.kr인지 확인"}
        self.assertEqual(guides.unknown_addresses(with_image, source), [])

        for text, address in (("https://kidc-eprivacy.com 접속", "kidc-eprivacy.com"), ("kisa.or.kr로 가세요", "kisa.or.kr"),
                              ("bit.ly/abc", "bit.ly/abc"), ("evil.xyz에서", "evil.xyz"), ("확인.한국", "확인.한국"),
                              ("https://kidc.eprivacy.go.kr/fake", "kidc.eprivacy.go.kr/fake"),
                              ("kidc.eprivacy.go.kr/mai에서", "kidc.eprivacy.go.kr/mai"), ("https://evil.vip/x", "evil.vip/x")):
            self.assertIn(address, guides.unknown_addresses({**good, "tips": [text]}, source), text)

        # 기사(이용자 글)에 적혀 있어도 공식 사이트가 아니면 막는다
        self.assertEqual(guides.unknown_addresses({"tips": ["evil-check.com"]}, "확인은 evil-check.com에서"), ["evil-check.com"])

        self.assertEqual(guides.unknown_addresses({"tips": ["https://evil.vip/x"]}, "https://evil.vip/x"), ["evil.vip/x"])

    def test_known_service_names_and_exact_official_links_pass(self):
        source = "Character.AI와 claude.ai, Node.js 소식. https://kidc.eprivacy.go.kr/main 참고"
        script = {"title": "Character.AI 쓴다면", "tips": ["claude.ai에서 설정", "https://kidc.eprivacy.go.kr/main에서 확인", "Node.js 5.6버전"]}
        self.assertEqual(guides.unknown_addresses(script, source), [])
        # 서비스 이름이라도 경로가 붙으면 안내 주소로 보고 막는다
        self.assertEqual(guides.unknown_addresses({"tips": ["claude.ai/free"]}, "claude.ai/free"), ["claude.ai/free"])

    def test_checked_plan_rejects_wrong_shapes(self):
        plan = {"direct": True, "doable": True, "guide": 0, "action": "a", "steps": ["1"], "caveat": None, "reason": ""}
        self.assertEqual(guides.checked_plan(plan)["caveat"], "")
        # 기사와 직접 이어지지 않으면 방법이 있어도 만들지 않는다
        self.assertFalse(guides.checked_plan({**plan, "direct": False})["doable"])
        for wrong in ({"doable": "false"}, {"direct": None}, {"guide": "1"}, {"steps": "1"}, {"steps": []}, {"action": ""}):
            with self.assertRaises(ValueError):
                guides.checked_plan({**plan, **wrong})


if __name__ == "__main__":
    unittest.main()
