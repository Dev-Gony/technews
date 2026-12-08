import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ranking  # noqa: E402

CSV = '''"Date","IE","Chrome","Safari","Other"
2009,89.1,2.04,1.2,7.66
2010,93.4,2.1,1.5,3.0
2011,60.2,30.5,5.1,4.2
'''
TOPIC = {"id": "t", "top": 2, "subject": "브라우저", "title": ["a", "b"],
         "names": {"IE": "인터넷 익스플로러", "Chrome": "크롬", "Safari": "사파리"}, "exclude": ["Other"]}


class RankingTest(unittest.TestCase):
    def setUp(self):
        self.series = ranking.parse_csv(CSV, TOPIC["exclude"])

    def test_parse_csv_drops_excluded_columns(self):
        self.assertEqual(self.series["years"], [2009, 2010, 2011])
        self.assertEqual(list(self.series["items"]), ["IE", "Chrome", "Safari"])
        self.assertEqual(self.series["items"]["Chrome"], [2.04, 2.1, 30.5])

    def test_parse_csv_rejects_unexpected_response(self):
        with self.assertRaises(ValueError):
            ranking.parse_csv("<html>blocked</html>")

    def test_shown_items_are_those_ever_in_top(self):
        # top 2: IE·Chrome은 늘 상위 2, Safari는 한 번도 못 들어감
        self.assertEqual(ranking.shown_items(self.series, 2), ["IE", "Chrome"])

    def test_facts_and_allowed_numbers(self):
        facts, allowed = ranking.build_facts(self.series, TOPIC)
        self.assertIn("2010년: 1위 인터넷 익스플로러 93%, 2위 크롬 2%", facts)
        self.assertIn("인터넷 익스플로러: 2009년 89% → 최고 2010년 93% → 2011년 60%", facts)
        self.assertTrue({"93", "93.4", "2010", "60", "30.5", "2", "3"} <= allowed)
        self.assertNotIn("33", allowed)  # 93-60 같은 새로 계산한 숫자는 안 된다

    def test_pct_keeps_small_values(self):
        self.assertEqual((ranking.pct(0.22), ranking.pct(0), ranking.pct(57.4)), ("0.2%", "0%", "57%"))

    def test_stray_numbers_catches_numbers_not_in_data(self):
        _, allowed = ranking.build_facts(self.series, TOPIC)
        script = {"hook": "2010년 93%가 IE", "segments": [{"year": 2011, "text": "33%p 떨어져 60%", "focus": "IE"}], "outro": "끝"}
        self.assertEqual(ranking.stray_numbers(script, allowed), ["33"])

    def test_spoken_replaces_english_names_whole_word(self):
        self.assertEqual(ranking.spoken("IE와 Chrome, IExplorer", TOPIC), "인터넷 익스플로러와 크롬, IExplorer")

    def test_race_keyframes_never_go_back(self):
        years = [2009, 2010, 2011, 2012]
        keyframes = ranking.race_keyframes(years, [(90, 2009), (200, 2011), (200, 2010)], 400)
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
        self.assertEqual(chunks[0]["start"], 0.0)

    def test_build_props_timeline(self):
        script = {"hook": "h", "segments": [{"year": 2010, "text": "a b", "focus": "IE"}, {"year": 2011, "text": "c", "focus": "Nope"}], "outro": "o"}
        word = lambda s, e: {"text": "x", "startMs": s, "endMs": e}  # noqa: E731
        per_line = [[word(0, 900)], [word(1000, 1400), word(1500, 2000)], [word(2500, 3000)], [word(3500, 4000)]]
        props = ranking.build_props(TOPIC, self.series, script, "run/voice.mp3", per_line, 4.2)
        self.assertEqual(props["keyframes"][0], {"frame": 36, "t": 0.0})  # 훅 끝(0.9초+0.3초 여백)에 첫 해에서 출발
        self.assertEqual(props["keyframes"][-1]["t"], 2.0)
        # 첫 문단(2010): 시작 1.0초 + 0.8초에 도착해 끝(2.0초)까지 머문다
        self.assertIn({"frame": 63, "t": 1.0}, props["keyframes"])
        self.assertIn({"frame": 69, "t": 1.0}, props["keyframes"])
        self.assertEqual([f["name"] for f in props["focus"]], ["IE"])  # 없는 항목 강조는 버린다
        self.assertEqual([item["name"] for item in props["items"]], ["IE", "Chrome"])
        self.assertEqual(props["durationInFrames"], round((4.2 + ranking.LEAD_IN + ranking.TAIL) * 30))


if __name__ == "__main__":
    unittest.main()
