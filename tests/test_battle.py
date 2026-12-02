import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import battle  # noqa: E402
import shorts  # noqa: E402


class BattleTest(unittest.TestCase):
    def test_grade_numbers_and_nonsense(self):
        truth, result = battle.grade({"type": "count", "text": "strawberry", "char": "r"}, {"Claude": "3", "Gemini": "2개입니다"})
        self.assertEqual((truth, result), ("3", {"Claude": True, "Gemini": False}))

        # 넌센스: 목록의 정답(여러 표기)이 답 안에 있으면 정답, 띄어쓰기·문장부호 무시
        check = {"type": "nonsense", "answers": ["추적60분"]}
        truth, result = battle.grade(check, {"Claude": "추적 60분!", "Gemini": "장마"})
        self.assertEqual((truth, result), ("추적60분", {"Claude": True, "Gemini": False}))
        self.assertEqual(battle.grade(None, {"Claude": "아무 답"}), (None, {}))

    def test_clean_answer_strips_markdown_emoji_and_long_text(self):
        self.assertEqual(battle.clean_answer('**"냥냥펀치 😺"**'), "냥냥펀치")
        self.assertTrue(battle.clean_answer("가" * 100).endswith("…"))

    def test_verdicts(self):
        times = {"Claude": 3.4, "Gemini": 1.2}
        say, sticker, wrong = battle.verdict_of("열바다", {"Claude": False, "Gemini": False}, times)
        self.assertTrue(wrong)
        self.assertIn("둘 다 땡", say)
        say, sticker, _ = battle.verdict_of("열바다", {"Claude": True, "Gemini": True}, times)
        # 둘 다 맞히면 빠른 쪽 승
        self.assertIn("제미나이가 2.2초 더 빨랐어요", say)
        self.assertTrue(sticker.startswith("Gemini 승!"))
        say, sticker, _ = battle.verdict_of(None, {}, times)
        self.assertIn("댓글", say)

    def test_script_reads_real_answers(self):
        item = {"id": "ns-hot-sea", "kind": "nonsense", "hook": "넌센스 퀴즈를", "cover": "세상에서 가장 뜨거운\n바다는?",
                "title": "AI한테 넌센스 퀴즈 냈더니", "prompt": "넌센스 퀴즈야. 세상에서 가장 뜨거운 바다는? 정답만 짧게 답해 줘.",
                "check": {"type": "nonsense", "answers": ["열바다"]}}
        answers = {"Claude": "용암이 흐르는 바다", "Gemini": "열바다"}
        script, grading = battle.build_script(item, answers, {"Claude": 1.8, "Gemini": 0.7})
        roles = [cut["role"] for cut in script["cuts"]]
        self.assertEqual(roles, ["hook", "question", "Claude", "Gemini", "verdict", "cta"])
        # 답은 고치지 않고 그대로 읽는다
        self.assertIn("용암이 흐르는 바다", script["cuts"][2]["line"])
        self.assertEqual(grading["result"], {"Claude": False, "Gemini": True})
        self.assertEqual(script["series"], "AI 개멍청 테스트")
        self.assertIn("내 봤어요", script["cuts"][0]["line"])

        joke = {"id": "dadjoke-cat", "kind": "dadjoke", "hook": "아재개그 대결을", "cover": "AI 아재개그\n누가 더 웃길까",
                "title": "AI 아재개그 대결", "prompt": "고양이로 아재개그 하나만 해 줘."}
        script, grading = battle.build_script(joke, {"Claude": "냥차", "Gemini": "헬로키티"}, {"Claude": 1.0, "Gemini": 1.0})
        self.assertEqual([cut["role"] for cut in script["cuts"]], ["hook", "question", "Claude", "Gemini", "verdict"])
        self.assertEqual(script["series"], "AI 아재개그 대결")

    def test_follow_up_turns_in_script(self):
        joke = {"id": "dadjoke-phone", "kind": "dadjoke", "hook": "스마트폰 아재개그를", "cover": "스마트폰 아재개그\nAI 대결",
                "title": "AI 아재개그", "prompt": "스마트폰으로 아재개그 하나만 해 줘."}
        answers = {"Claude": "나 진동모드야, 부르르르!", "Gemini": "스마트폰이 화가 나면 스마트폰이 된다."}
        extra = {"explain": {"Claude": "진동처럼 떠는 거예요.", "Gemini": "스마트하게 화를 낸다는 뜻이에요."},
                 "rating": {"Claude": {"score": 2, "comment": "무슨 말인지 모르겠어요."}, "Gemini": {"score": 7, "comment": "귀엽네요."}}}
        script, _ = battle.build_script(joke, answers, {"Claude": 1.3, "Gemini": 0.6}, extra)
        roles = [cut["role"] for cut in script["cuts"]]
        self.assertEqual(roles, ["hook", "question", "Claude", "Gemini", "ask-explain", "Claude-explain", "Gemini-explain",
                                 "ask-rate", "Claude-rate", "Gemini-rate", "verdict"])
        # 해명·점수도 실제로 한 말 그대로 말풍선에
        self.assertEqual(script["cuts"][6]["message"]["text"], "스마트하게 화를 낸다는 뜻이에요.")
        self.assertEqual(script["cuts"][8]["message"]["text"], "Gemini 2점. 무슨 말인지 모르겠어요.")
        self.assertEqual(script["cuts"][8]["reaction"]["text"], "(팩폭)")
        # 받은 점수: Claude 7점(제미나이가 매김) vs Gemini 2점 → 클로드 승
        self.assertTrue(script["sticker"].startswith("Claude 승!"))
        self.assertIn("7점 vs 2점", script["sticker"])

    def test_pick_unused_battle(self):
        items = [{"id": "a"}, {"id": "b"}]
        self.assertEqual(battle.pick_battle(items, [{"link": "battle:a"}])["id"], "b")
        self.assertIsNone(battle.pick_battle(items, [{"link": "battle:a"}, {"link": "battle:b"}]))
        self.assertEqual(battle.pick_battle(items, [], "a")["id"], "a")

    def test_battle_list_is_valid(self):
        items = shorts.load_json(battle.BATTLES_FILE, [])
        self.assertGreaterEqual(len(items), 30)
        self.assertEqual(len({item["id"] for item in items}), len(items))
        for item in items:
            self.assertTrue(all(item.get(key) for key in ("id", "kind", "hook", "cover", "title", "prompt")), item)
            self.assertLessEqual(len(item["title"]), 40, item)
            self.assertIn(item["kind"], battle.SERIES_BY_KIND)


if __name__ == "__main__":
    unittest.main()
