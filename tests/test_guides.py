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
                    "file:///etc/passwd", "https://[bad", "", None):
            self.assertIsNone(guides.official_site(url), url)

    def test_publisher_uses_most_specific_name_or_host(self):
        self.assertEqual(guides.publisher("https://kidc.eprivacy.go.kr/"), "개인정보보호위원회")
        self.assertEqual(guides.publisher("https://www.gov.go.kr/a"), "www.gov.go.kr")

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

        found = guides.fetch_guides(["https://blog.example.com/x", "https://korea.kr/short", "https://korea.kr/gone", "https://korea.kr/a"],
                                    lambda html: html, download)
        self.assertEqual([guide["url"] for guide in found], ["https://korea.kr/a"])
        self.assertEqual(found[0]["publisher"], "대한민국 정책브리핑")

    def test_decodes_korean_page_without_header_charset(self):
        response = mock.MagicMock()
        response.__enter__.return_value = response
        response.headers.get_content_type.return_value = "text/html"
        response.headers.get_content_charset.return_value = None
        response.read.return_value = '<meta charset="euc-kr"><p>비밀번호</p>'.encode("euc-kr")
        response.geturl.return_value = "https://korea.kr/a"

        with mock.patch.object(guides.urllib.request, "build_opener") as opener:
            opener.return_value.open.return_value = response
            self.assertIn("비밀번호", guides.download_guide("https://korea.kr/a")[1])


class PlanTests(unittest.TestCase):
    def test_chosen_guide_ignores_bad_numbers(self):
        found = [{"url": "u1"}, {"url": "u2"}]
        self.assertEqual(guides.chosen_guide({"guide": 2}, found), {"url": "u2"})
        for number in (0, 3, -1, None):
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
        bad = {**good, "tips": ["https://kidc-eprivacy.com 접속"]}
        self.assertEqual(guides.unknown_addresses(bad, source), ["kidc-eprivacy.com"])


if __name__ == "__main__":
    unittest.main()
