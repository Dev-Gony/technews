import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ranking  # noqa: E402

CSV = '''"Date","IE","Chrome","Safari","Other"
2009-12,89.1,2.04,1.2,7.66
2010-01,93.4,2.1,1.5,3.0
2010-02,60.2,30.5,5.1,4.2
2010-03,40.0,50.6,5.0,4.4
2010-04,39.0,51.0,5.0,5.0
'''
TOPIC = {"id": "t", "top": 2, "subject": "브라우저", "title": ["a", "b"], "from": "2009-12",
         "device": "desktop+mobile", "stat": "browser", "stat_name": "Browser", "region": "KR", "region_name": "South Korea",
         "names": {"IE": "인터넷 익스플로러", "Chrome": "크롬", "Safari": "사파리"}, "exclude": ["Other"]}


class RankingTest(unittest.TestCase):
    def setUp(self):
        self.series = ranking.parse_csv(CSV, TOPIC["exclude"])

    def test_periods(self):
        self.assertEqual(ranking.last_complete_month(date(2026, 12, 8)), "2026-11")
        self.assertEqual(ranking.last_complete_month(date(2027, 1, 1)), "2026-12")
        self.assertEqual((ranking.period_label("2016-05"), ranking.period_spoken("2016-05")), ("2016.05", "2016년 5월"))

    def test_statcounter_url_is_monthly(self):
        url = ranking.statcounter_url(TOPIC, "2026-11")
        for part in ("granularity=monthly", "fromInt=200912", "toInt=202611", "fromMonthYear=2009-12", "toMonthYear=2026-11"):
            self.assertIn(part, url)

    def test_parse_csv_drops_excluded_columns_and_unfinished_month(self):
        self.assertEqual(self.series["periods"], ["2009-12", "2010-01", "2010-02", "2010-03", "2010-04"])
        self.assertEqual(list(self.series["items"]), ["IE", "Chrome", "Safari"])
        cut = ranking.parse_csv(CSV, TOPIC["exclude"], until="2010-02")
        self.assertEqual(cut["periods"], ["2009-12", "2010-01", "2010-02"])
        self.assertEqual(cut["items"]["Chrome"], [2.04, 2.1, 30.5])

    def test_parse_csv_rejects_unexpected_response(self):
        with self.assertRaises(ValueError):
            ranking.parse_csv("<html>blocked</html>")

    def test_shown_items_are_those_ever_in_top(self):
        self.assertEqual(ranking.shown_items(self.series, 2), ["IE", "Chrome"])

    def test_shown_items_keeps_everything_that_was_ever_in_top(self):
        many = {"periods": ["2026-10", "2026-11"], "items": {f"B{i}": [float(20 - i), float(20 - i)] for i in range(10)}}
        many["items"]["Edge"] = [0.1, 15.0]  # 마지막 달에만 상위권 → 반드시 보여야 한다
        shown = ranking.shown_items(many, 10)
        self.assertIn("Edge", shown)
        self.assertEqual(len(shown), 11)

    def test_facts_and_allowed_numbers(self):
        facts, allowed = ranking.build_facts(self.series, TOPIC)
        self.assertIn("2010년 1월: 1위 인터넷 익스플로러 93%, 2위 크롬 2%", facts)  # 매년 1월
        self.assertIn("2010년 4월: 1위 크롬 51%, 2위 인터넷 익스플로러 39%", facts)  # 마지막 달
        self.assertIn("2010년 3월: 1위가 인터넷 익스플로러에서 크롬로 바뀜 (크롬 51%, 인터넷 익스플로러 40%)", facts)
        self.assertNotIn("2010년 2월: 1위 인터넷 익스플로러 60%, 2위 크롬 30%", facts)  # 1월·마지막 달이 아닌 달은 순위표 없음
        self.assertTrue({"93", "93.4", "2010", "3", "12", "50.6", "51"} <= allowed)
        self.assertNotIn("33", allowed)  # 93-60 같은 새로 계산한 숫자는 안 된다
        # 1·2위 차이 3%p 이하가 처음 된 달 = 캐스터가 "따라붙습니다!"를 외칠 수 있는 달 (2010-04: 크롬 51 vs IE 39 → 아님)
        self.assertFalse(any("접전" in fact for fact in facts))
        close = ranking.parse_csv(CSV.replace("2010-04,39.0,51.0", "2010-04,49.0,51.0"), TOPIC["exclude"])
        facts, _ = ranking.build_facts(close, TOPIC)
        self.assertIn("2010년 4월: 1·2위 접전 시작 (크롬 51%, 인터넷 익스플로러 49%)", facts)

    def test_speech_check_catches_extra_or_missing_speech(self):
        heard = lambda text: [{"text": w, "startMs": 0, "endMs": 1} for w in text.split()]  # noqa: E731
        text = "2010년 1월 인터넷 익스플로러가 97%였어요"
        self.assertEqual(ranking.speech_check(text, heard(text)), (1.0, 1.0))
        match, extra = ranking.speech_check(text, heard(text + " " + text))  # 반복
        self.assertGreater(extra, ranking.MAX_EXTRA)
        match, extra = ranking.speech_check(text, heard("2010년 1월"))  # 빠뜨림
        self.assertLess(match, ranking.MIN_MATCH)

    def test_pct_keeps_small_values(self):
        self.assertEqual((ranking.pct(0.22), ranking.pct(0), ranking.pct(57.4)), ("0.2%", "0%", "57%"))

    def test_stray_numbers_catches_numbers_not_in_data(self):
        _, allowed = ranking.build_facts(self.series, TOPIC)
        script = {"hook": "2010년 1월 93%가 IE", "segments": [{"period": "2010-03", "text": "33%p 떨어져 40%", "focus": "IE"}], "outro": "끝"}
        self.assertEqual(ranking.stray_numbers(script, allowed), ["33"])

    def test_spoken_replaces_english_names_whole_word(self):
        self.assertEqual(ranking.spoken("IE와 Chrome, IExplorer", TOPIC), "인터넷 익스플로러와 크롬, IExplorer")

    def test_race_keyframes_never_go_back(self):
        keyframes = ranking.race_keyframes(4, [(90, 0), (200, 2), (200, 1)], 400)
        frames = [k["frame"] for k in keyframes]
        ts = [k["t"] for k in keyframes]
        self.assertEqual(frames, sorted(set(frames)))
        self.assertEqual(ts, sorted(ts))
        self.assertEqual(keyframes[-1], {"frame": 400, "t": 3.0})

    def test_caption_chunks_respect_limit(self):
        words = [{"text": w, "startMs": i * 300, "endMs": i * 300 + 250} for i, w in enumerate("2010년 한국 브라우저 93%가 인터넷 익스플로러였어요".split())]
        chunks = ranking.caption_chunks(words, limit=12)
        self.assertTrue(all(len(chunk["text"]) <= 12 or " " not in chunk["text"] for chunk in chunks))
        self.assertEqual(" ".join(chunk["text"] for chunk in chunks), " ".join(w["text"] for w in words))

    def test_build_props_flows_and_holds(self):
        script = {"hook": "h", "segments": [{"period": "2010-03", "text": "a b", "focus": "Chrome"}, {"period": "2010-04", "text": "c", "focus": "Nope"}],
                  "outro": "o"}
        word = lambda s, e: {"text": "x", "startMs": s, "endMs": e}  # noqa: E731
        per_line = [[word(0, 900)], [word(1000, 1400), word(1500, 3000)], [word(3500, 4000)], [word(4500, 5000)]]
        props = ranking.build_props(TOPIC, self.series, script, "run/voice.mp3", per_line, 5.2)
        self.assertEqual(props["periods"][0], "2009.12")
        self.assertEqual(props["keyframes"][0], {"frame": 36, "t": 0.0})  # 훅 끝(0.9초+0.3초 여백)에 첫 달에서 출발
        # 첫 문단(2010-03 = index 3): 1.0+0.6초에 도착, 1초 멈춤
        self.assertIn({"frame": 57, "t": 3.0}, props["keyframes"])
        self.assertIn({"frame": 87, "t": 3.0}, props["keyframes"])
        self.assertEqual(props["holds"][0], {"from": 57, "to": 87})
        self.assertEqual(props["keyframes"][-1]["t"], 4.0)
        self.assertEqual([f["name"] for f in props["focus"]], ["Chrome"])  # 없는 항목 강조는 버린다
        # 마지막 말(5.0초) + 여백 뒤에 ITGONY 엔딩 카드
        self.assertEqual(props["endCard"], round((5.2 + ranking.LEAD_IN + ranking.TAIL) * 30))
        self.assertEqual(props["durationInFrames"], round((5.2 + ranking.LEAD_IN + ranking.TAIL + ranking.END_CARD) * 30))

    def test_upload_metadata_is_public_with_readable_data_link(self):
        topic = dict(TOPIC, page="https://gs.statcounter.com/browser-market-share/all/south-korea", tags=["IT"])
        saved = {"title": "제목", "description": "훅\n데이터: https://gs.statcounter.com/chart.php?csv=1\n#IT"}
        meta = ranking.upload_metadata(topic, saved)
        self.assertEqual(meta["status"]["privacyStatus"], "public")
        self.assertNotIn("publishAt", meta["status"])
        self.assertEqual(meta["snippet"]["description"], "훅\n데이터: https://gs.statcounter.com/browser-market-share/all/south-korea\n#IT")
        self.assertEqual(meta["snippet"]["tags"], ["IT"])


if __name__ == "__main__":
    unittest.main()
