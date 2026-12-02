"""AI 대결 쇼츠: 같은 문제를 Claude와 Gemini에게 실제로 던지고, 받은 답을 그대로 나란히 보여 준다.

11/28 조사(국내 IT 채널 상위 100곳): 뉴스형 AI 쇼츠는 구독자 대비 조회수가 가장 낮고,
"GPT vs 심심이 끝말잇기 대결"(타임리스, 쇼츠 중앙값이 구독자의 1.9배)처럼 AI를 직접 시켜 본 영상이 잘 퍼진다.

사실 규칙: 화면·대사의 답은 두 AI가 실제로 한 답 그대로다 (지어내지 않는다). 승패는 정답이 있는 문제만 코드가 채점하고,
정답이 없는 문제는 시청자에게 댓글로 묻는다. 문제 목록은 config/battles.json, 기록은 shorts_history.json에 link "battle:<id>".
"""

import argparse
import os
import re
import shutil
import urllib.parse
from datetime import datetime
from zoneinfo import ZoneInfo

import shorts

BATTLES_FILE = "config/battles.json"
OUTPUT_DIR = "runtime/battle"
ANSWER_MAX = 70  # 답 하나가 이보다 길면 잘라서 "…" (읽는 데 7초 안쪽)
CLAUDE_LABEL = "Claude"
GEMINI_LABEL = "Gemini"

ANSWER_SYSTEM = (
    "너는 쇼츠 영상에 나오는 AI 대결 참가자다. 한국어로 답한다. 반드시 70자 이내, 한두 문장.\n"
    "이모지·마크다운·따옴표 꾸밈 없이 답만 쓴다. 문제에서 숫자로만 답하라고 하면 숫자만 쓴다."
)
ANSWER_SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "string"}},
    "required": ["answer"],
    "additionalProperties": False,
}


def clean_answer(text):
    text = re.sub(r"[*_`#>]+", "", text or "")
    text = re.sub(r"[\U0001F000-\U0001FAFF☀-➿]", "", text)
    text = re.sub(r"\s+", " ", text).strip().strip('"“”').strip()

    if len(text) > ANSWER_MAX:
        text = text[:ANSWER_MAX].rstrip() + "…"

    return text


def ask_both(prompt):
    """같은 문제를 두 AI에게. 돌려주는 값: ({"Claude": 답, "Gemini": 답}, {"Claude": 초, "Gemini": 초}).

    시간은 답을 받기까지 걸린 API 시간이다 (Claude는 Claude Code가 잰 API 시간, Gemini는 성공한 요청 왕복 시간)."""
    claude_meta, gemini_meta = {}, {}
    claude = shorts.claude_json(ANSWER_SYSTEM, prompt, ANSWER_SCHEMA, model=shorts.CANDIDATE_MODEL, meta=claude_meta)["answer"]
    # 짧은 답이라 오래 기다릴 필요가 없다 (응답이 안 오면 60초 만에 다시 시도)
    gemini = shorts.gemini_json(ANSWER_SYSTEM, prompt, ANSWER_SCHEMA, timeout=60, meta=gemini_meta)["answer"]
    answers = {CLAUDE_LABEL: clean_answer(claude), GEMINI_LABEL: clean_answer(gemini)}
    times = {CLAUDE_LABEL: round(claude_meta.get("seconds", 0), 1), GEMINI_LABEL: round(gemini_meta.get("seconds", 0), 1)}
    return answers, times


def first_number(text):
    match = re.search(r"-?\d+(?:\.\d+)?", (text or "").replace(",", ""))
    return float(match.group()) if match else None


SERIES_BY_KIND = {
    "dadjoke": "AI 아재개그 대결",
    "nonsense": "AI 개멍청 테스트",
    "quiz": "AI 개멍청 테스트",
    "mission": "AI 병맛 미션",
}

# 정답이 없는 문제(아재개그·미션)에서 답 뒤에 붙는 반응 자막. AI를 놀리는 농담이지 사실 주장이 아니다.
FUNNY_REACTIONS = ["(정적…)", "(진지함)", "(웃으라고 한 거지?)", "(나름 뿌듯)", "(썰렁)", "(이게 맞나)", "(자신감 무엇)"]


def normalize(text):
    return re.sub(r"[^0-9A-Za-z가-힣]", "", text or "").lower()


def grade(check, answers):
    """정답이 있는 문제만 채점. 돌려주는 값: (화면에 쓸 정답, {이름: 맞았나}). 채점할 수 없으면 (None, {})."""
    if not check:
        return None, {}

    if check["type"] == "nonsense":
        # 넌센스 퀴즈: 우리 목록의 정답(여러 표기 허용)이 답 안에 들어 있으면 정답
        accepted = [normalize(answer) for answer in check["answers"]]
        shown = check.get("show") or check["answers"][0]
        return shown, {name: any(word in normalize(answer) for word in accepted) for name, answer in answers.items()}

    if check["type"] == "count":
        truth = float(check["text"].count(check["char"]))
    elif check["type"] == "number":
        truth = float(check["value"])
    else:
        return None, {}

    shown = f"{truth:g}"
    return shown, {name: first_number(answer) == truth for name, answer in answers.items()}


def chunk_line(text, words=3):
    """자막 끊기: 어절 3개씩 " / "로."""
    parts = text.split()
    return " / ".join(" ".join(parts[index:index + words]) for index in range(0, len(parts), words))


def speak_seconds(value):
    return f"{value:g}초"


RATING_SCHEMA = {
    "type": "object",
    "properties": {"score": {"type": "integer"}, "comment": {"type": "string"}},
    "required": ["score", "comment"],
    "additionalProperties": False,
}
NAMES = (CLAUDE_LABEL, GEMINI_LABEL)
SPOKEN = {CLAUDE_LABEL: "클로드", GEMINI_LABEL: "제미나이"}


def other(name):
    return GEMINI_LABEL if name == CLAUDE_LABEL else CLAUDE_LABEL


def ask(name, prompt, schema=ANSWER_SCHEMA):
    """한 AI에게 한 번 묻는다. 돌려주는 값: (JSON 답, 걸린 초)."""
    meta = {}

    if name == CLAUDE_LABEL:
        result = shorts.claude_json(ANSWER_SYSTEM, prompt, schema, model=shorts.CANDIDATE_MODEL, meta=meta)
    else:
        result = shorts.gemini_json(ANSWER_SYSTEM, prompt, schema, timeout=60, meta=meta)

    return result, round(meta.get("seconds", 0), 1)


def follow_ups(battle, answers, grading):
    """2·3번째 턴 (12/02 사용자: "화가 나면 왜 스마트폰이야? 이해가 안 돼"):
    해명 — 자기 답이 무슨 뜻인지(퀴즈를 틀렸으면 변명, 맞혔으면 자랑), 점수 — 상대 답을 10점 만점으로 평가.
    모두 두 AI가 실제로 한 말 그대로다."""
    truth, result = grading["truth"], grading["result"]
    question = battle["cover"].replace("\n", " ")
    explain, rating = {}, {}

    for name in NAMES:
        if truth is not None and not result.get(name):
            prompt = f"퀴즈 '{question}'의 정답은 '{truth}'였어. 너는 '{answers[name]}'라고 답했어. 틀린 이유를 한두 문장으로 변명해 봐."
        elif truth is not None:
            prompt = f"퀴즈 '{question}'의 정답 '{truth}'를 맞혔어! 어떻게 알았는지 한 문장으로 자랑해 봐."
        else:
            prompt = f"너는 '{battle['prompt']}'라는 부탁에 '{answers[name]}'라고 답했어. 이게 무슨 뜻이고 왜 웃긴지 한두 문장으로 설명해 줘."

        explain[name] = clean_answer(ask(name, prompt)[0]["answer"])

    for name in NAMES:
        prompt = (f"'{battle['prompt']}'라는 부탁에 상대 AI가 '{answers[other(name)]}'라고 답했어. "
                  "10점 만점에 몇 점인지 매기고, 한 줄로 솔직하게 평가해 줘.")
        rated = ask(name, prompt, RATING_SCHEMA)[0]
        rating[name] = {"score": max(0, min(10, int(rated["score"]))), "comment": clean_answer(rated["comment"])}

    return {"explain": explain, "rating": rating}


def verdict_of(truth, result, times, rating=None):
    """(말할 문장, 화면 스티커 글씨, 둘 다 틀렸나)."""
    if truth is None:
        if rating:
            # 받은 점수 = 상대가 매긴 점수
            got = {name: rating[other(name)]["score"] for name in NAMES}

            if got[CLAUDE_LABEL] != got[GEMINI_LABEL]:
                winner = max(NAMES, key=lambda name: got[name])
                return (f"서로 매긴 점수로는 / {SPOKEN[winner]} 승! / 근데 여러분 생각은? / 댓글로 골라 주세요.",
                        f"{winner} 승!\n{got[CLAUDE_LABEL]}점 vs {got[GEMINI_LABEL]}점", False)

        return "누가 더 웃겨요? / 댓글로 골라 주세요.", f"누가 더 웃겨요?\n댓글로 투표!", False

    winners = [name for name, ok in result.items() if ok]

    if len(winners) == 2:
        # 둘 다 맞히면 승부는 빠르기로 (11/28 사용자)
        fast, slow = sorted(winners, key=lambda name: times[name])
        gap = round(times[slow] - times[fast], 1)

        if gap <= 0:
            return f"정답은 {truth}. / 둘 다 정답!", f"둘 다 정답!\n정답: {truth}", False

        return (f"정답은 {truth}. / 둘 다 맞혔는데 / {SPOKEN[fast]}가 {speak_seconds(gap)} 더 빨랐어요.",
                f"{fast} 승!\n{speak_seconds(gap)} 더 빠름", False)

    if winners:
        return f"정답은 {truth}. / {SPOKEN[winners[0]]}만 맞혔어요!", f"{winners[0]} 승!\n정답: {truth}", False

    return f"정답은 {truth}. / 둘 다 땡!", f"둘 다 땡!\n정답: {truth}", True


def build_script(battle, answers, times, extra=None):
    """채팅형 쇼츠 대본. 컷마다 role과 (있으면) 채팅 말풍선 message·반응 reaction이 붙는다.
    extra는 follow_ups() 결과(해명·서로 점수). 없으면 첫 답까지만."""
    truth, result = grade(battle.get("check"), answers)
    say, sticker, all_wrong = verdict_of(truth, result, times, (extra or {}).get("rating"))
    kind = battle.get("kind") or ("nonsense" if (battle.get("check") or {}).get("type") == "nonsense" else "mission")
    quiz = kind in ("nonsense", "quiz")
    verb = "내 봤어요." if quiz else "시켜 봤어요."
    question = battle["cover"].replace("\n", " ")
    funny = sum(ord(ch) for ch in battle["id"])

    def cut(role, line, emphasis=(), message=None, reaction=None):
        return {"role": role, "line": shorts.speakable_numbers(line), "emphasis": list(emphasis), "heading": "", "section": "",
                "visual": {"type": "none"}, **({"message": message} if message else {}), **({"reaction": reaction} if reaction else {})}

    cuts = [
        cut("hook", f"AI 두 개한테 / {battle['hook']} / {verb}"),
        cut("question", chunk_line(question)),
    ]

    for number, name in enumerate(NAMES):
        stamp = None if truth is None else ("right" if result.get(name) else "wrong")
        reaction = ({"text": "(??????)", "color": "#FF4D4D", "sfx": "impact"} if stamp == "wrong"
                    else {"text": "(오… 맞힘)", "color": "#3DDC84", "sfx": "chime"} if stamp == "right"
                    else {"text": FUNNY_REACTIONS[(funny + number) % len(FUNNY_REACTIONS)]})
        meta = f"{shorts.CANDIDATE_MODEL.title() if name == CLAUDE_LABEL else shorts.GEMINI_SCRIPT_MODEL} · {speak_seconds(times[name])}"
        cuts.append(cut(name, f"{SPOKEN[name]}는요, / {chunk_line(answers[name])}",
                        message={"who": name, "text": answers[name], "meta": meta, **({"stamp": stamp} if stamp else {})},
                        reaction=reaction))

    if extra:
        ask_text = f"정답은 {truth}! 왜 그렇게 답했어?" if quiz and truth else "근데 그게 무슨 뜻이야?"
        cuts.append(cut("ask-explain", "근데 / 그게 무슨 / 뜻이에요?" if not quiz else f"정답은 / {truth}. / 왜 그렇게 답했냐고 / 물어봤어요.",
                        message={"who": "me", "text": ask_text}))

        for number, name in enumerate(NAMES):
            text = extra["explain"][name]
            cuts.append(cut(f"{name}-explain", f"{SPOKEN[name]}의 해명, / {chunk_line(text)}", message={"who": name, "text": text},
                            reaction={"text": ["(변명 시작)", "(진지하게 해명 중)", "(설명하면 더 썰렁)"][(funny + number) % 3]}))

        cuts.append(cut("ask-rate", "이번엔 / 서로 점수를 / 매겨 보라고 했어요.", message={"who": "me", "text": "서로 상대 답에 점수 매겨 봐. 10점 만점!"}))

        for name in NAMES:
            score, comment = extra["rating"][name]["score"], extra["rating"][name]["comment"]
            text = f"{other(name)} {score}점. {comment}"
            reaction = ({"text": "(팩폭)", "color": "#FF4D4D", "sfx": "impact"} if score <= 3
                        else {"text": "(후하네)", "color": "#3DDC84"} if score >= 8 else {"text": "(애매)"})
            cuts.append(cut(f"{name}-rate", f"{SPOKEN[name]}가 본 / {SPOKEN[other(name)]}는 / {score}점. / {chunk_line(comment)}",
                            [f"{score}점"], message={"who": name, "text": text}, reaction=reaction))

    cuts.append(cut("verdict", say, [truth] if truth else []))

    if truth is not None:
        cuts.append(cut("cta", "AI 솔직히 / 좀 멍청하죠? / 정답 알면 댓글로!" if all_wrong else "여러분은 / 바로 맞히셨나요? / 댓글로 알려 주세요."))

    script = {
        "title": battle["title"],
        "cover": battle["cover"],
        "series": SERIES_BY_KIND.get(kind, "AI 대결"),
        "hashtags": ["AI개멍청", "넌센스퀴즈" if quiz else "아재개그" if kind == "dadjoke" else "AI병맛", "Claude", "Gemini", "AI"],
        "sticker": sticker,
        "cuts": cuts,
    }
    return script, {"truth": truth, "result": result, "all_wrong": all_wrong}


def build_chat_props(script, battle, narration_path, cut_words, run_name):
    """ChatShort(video/src/chat/ChatShort.tsx) props. 말풍선은 그 말을 읽기 시작할 때 나타나고, 반응·자막은 내레이션 단어 시각에 맞춘다."""
    public_dir = os.path.join(shorts.VIDEO_PROJECT_DIR, "public", run_name)
    os.makedirs(public_dir, exist_ok=True)
    shutil.copyfile(narration_path, os.path.join(public_dir, "narration.mp3"))

    total = shorts.ms_to_frame(shorts.audio_duration(narration_path) * 1000 + 900)
    cuts = script["cuts"]
    starts = [0] + [shorts.ms_to_frame(words[0]["startMs"]) if words else 0 for words in cut_words[1:]]
    ends = starts[1:] + [total]
    # 첫 화면부터 채팅방이 비어 있지 않게, 두 AI에게 준 문제 문장 그대로를 시작 직후에 보낸다
    messages = [{"who": "me", "text": battle["prompt"], "from": 8}]
    reactions, captions = [], []
    sfx = [{"src": "sfx/impact.wav", "from": 0, "volume": 0.45}, {"src": "sfx/pop.wav", "from": 8, "volume": 0.4}]

    for index, (cut, words) in enumerate(zip(cuts, cut_words)):
        chunks = shorts.caption_chunks(words, cut["emphasis"], shorts.caption_segments(cut))
        froms = [shorts.ms_to_frame(chunk["startMs"]) for chunk in chunks]

        for number, chunk in enumerate(chunks):
            to = froms[number + 1] if number + 1 < len(froms) else ends[index]
            captions.append({"text": chunk["text"], "from": froms[number], "to": max(to, froms[number] + 1), "emphasis": chunk["emphasis"]})

        message = cut.get("message")

        if not message:
            continue

        at = starts[index]
        ai = message["who"] != "me"
        type_frames = max(int((ends[index] - at) * 0.5), 8) if ai else 0
        messages.append({**message, "from": at, **({"typeFrames": type_frames} if ai else {})})
        sfx.append({"src": "sfx/pop.wav", "from": at, "volume": 0.35})

        if cut.get("reaction"):
            reaction = cut["reaction"]
            done = at + (10 + type_frames + 6 if ai else 12)
            reactions.append({"text": reaction["text"], "from": done, **({"color": reaction["color"]} if reaction.get("color") else {})})

            if reaction.get("sfx"):
                sfx.append({"src": f"sfx/{reaction['sfx']}.wav", "from": done, "volume": 0.55})

    verdict_at = starts[[cut["role"] for cut in cuts].index("verdict")]
    sfx.append({"src": "sfx/whoosh1.wav", "from": max(verdict_at - 3, 0), "volume": 0.35})

    return {
        "tag": f"{shorts.CHANNEL_NAME.upper()} · {script['series']}",
        "title": [line.strip() for line in battle["cover"].split("\n") if line.strip()][:2],
        "room": "AI 단톡방",
        "messages": messages,
        "reactions": reactions,
        "captions": captions,
        "verdict": {"text": script["sticker"], "from": verdict_at},
        "audio": f"{run_name}/narration.mp3",
        "sfx": sfx,
        "durationInFrames": total,
    }


def render_chat(props, work_dir, output_path, run_name):
    """ChatShort 렌더 → 배경음. 렌더용 public 폴더는 끝나면 지운다."""
    import bgm

    bgm.write_sfx(os.path.join(shorts.VIDEO_PROJECT_DIR, "public", "sfx"))
    rendered = os.path.join(work_dir, "rendered.mp4")

    try:
        shorts.render_with_remotion(props, work_dir, rendered, composition="ChatShort")
    finally:
        shutil.rmtree(os.path.join(shorts.VIDEO_PROJECT_DIR, "public", run_name), ignore_errors=True)

    return shorts.add_bgm(rendered, work_dir, output_path) if shorts.BGM_VOLUME > 0 else rendered


def build_description(script, battle):
    """설명란: 채팅 내용 전부 (두 AI가 실제로 한 말 그대로)."""
    lines = [f"나: {battle['prompt']}"]

    for cut in script["cuts"]:
        message = cut.get("message")

        if message:
            lines.append(f"{'나' if message['who'] == 'me' else message['who']}: {message['text']}")

    lines += ["", "두 AI(Claude " + shorts.CANDIDATE_MODEL + ", " + shorts.GEMINI_SCRIPT_MODEL + ")에게 같은 말을 그대로 보내고, 받은 답을 고치지 않고 보여 줍니다.",
              "걸린 시간은 첫 답을 받기까지의 API 시간입니다.", "누가 이겼는지 댓글로 알려 주세요!", "",
              "이 영상의 음성은 AI로 생성되었습니다.", "#shorts #AI개멍청 #Claude #Gemini #AI"]
    return shorts.youtube_safe("\n".join(lines))


def pick_battle(battles, history, wanted=None):
    used = {entry.get("link") for entry in history}

    if wanted:
        return next((battle for battle in battles if battle["id"] == wanted), None)

    return next((battle for battle in battles if f"battle:{battle['id']}" not in used), None)


def parse_args():
    parser = argparse.ArgumentParser(description="AI 대결 쇼츠")
    parser.add_argument("--id", help="이 문제로 만들기 (시험용)")
    parser.add_argument("--no-upload", action="store_true")
    return parser.parse_args()


def main():
    args = parse_args()
    history = shorts.load_json(shorts.SHORTS_HISTORY_FILE, [])
    battle = pick_battle(shorts.load_json(BATTLES_FILE, []), history, args.id)

    if not battle:
        print("새 AI 대결 문제가 없습니다. config/battles.json에 문제를 더 넣어 주세요.")
        shorts.notify_slack(f"[{shorts.CHANNEL_NAME}] AI 대결 문제가 다 떨어졌습니다 (config/battles.json)")
        return

    work_dir = os.path.join(OUTPUT_DIR, f"{shorts.today_kst()}_{battle['id']}")
    os.makedirs(work_dir, exist_ok=True)
    print(f"AI 대결: {battle['id']} — {battle['prompt']}")

    answers, times = ask_both(battle["prompt"])
    print(f"Claude ({times[CLAUDE_LABEL]}초): {answers[CLAUDE_LABEL]}\nGemini ({times[GEMINI_LABEL]}초): {answers[GEMINI_LABEL]}")
    truth, result = grade(battle.get("check"), answers)
    try:
        extra = follow_ups(battle, answers, {"truth": truth, "result": result})
        print(f"해명: {extra['explain']}\n점수: {extra['rating']}")
    except Exception as error:
        # 무료 Gemini가 붐벼서 뒤 턴을 못 받으면, 첫 답까지만으로 만든다 (영상을 거르지 않게)
        print(f"해명·점수 턴을 못 받아 첫 답까지만 씁니다: {error}")
        extra = None
    script, grading = build_script(battle, answers, times, extra)
    shorts.save_json(os.path.join(work_dir, "answers.json"),
                     {"battle": battle, "answers": answers, "times": times, "grading": grading, "follow_ups": extra})
    shorts.save_json(os.path.join(work_dir, "script.json"), script)

    voice = shorts.GEMINI_TTS_VOICES[0]
    narration, cut_words, voice = shorts.synthesize_narration(script["cuts"], work_dir, voice)
    run_name = f"run-battle-{battle['id']}"
    props = build_chat_props(script, battle, narration, cut_words, run_name)
    video = render_chat(props, work_dir, os.path.join(work_dir, "short.mp4"), run_name)
    description = build_description(script, battle)
    report = shorts.probe_video(video)
    problems = shorts.find_video_problems(report, [("제목", script["title"]), ("설명란", description),
                                                   ("자막", " ".join(cut["line"] for cut in script["cuts"]))])
    print(f"영상 완성: {video} ({report.get('duration', 0):.1f}초)")

    if problems:
        print("검수 실패:\n- " + "\n- ".join(problems))

    if args.no_upload:
        print("--no-upload: 업로드를 건너뜁니다.")
        return

    if problems:
        shorts.notify_slack(f"[{shorts.CHANNEL_NAME}] AI 대결 업로드 보류 (검수 실패)\n*{script['title']}*\n" + "\n".join(problems))
        raise SystemExit("검수 실패로 업로드하지 않았습니다.")

    publish_at = shorts.next_publish_slot(history) if shorts.UPLOAD_PRIVACY == "public" else None
    metadata = {
        "snippet": {"title": shorts.youtube_safe(script["title"])[:100], "description": shorts.cut_bytes(description, 5000),
                    "tags": script["hashtags"], "categoryId": "28", "defaultLanguage": "ko", "defaultAudioLanguage": "ko"},
        "status": {"privacyStatus": shorts.UPLOAD_PRIVACY, "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True},
    }

    if publish_at:
        metadata["status"]["privacyStatus"] = "private"
        metadata["status"]["publishAt"] = publish_at.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ")

    video_id, privacy = shorts.youtube_upload_file(video, metadata)
    note = ""

    # 채팅형 쇼츠는 잡지 썸네일과 화면이 달라서 썸네일을 따로 넣지 않는다 (YouTube가 영상 장면에서 고른다)

    when = f"예약 공개 {publish_at:%m/%d %H:%M} KST" if publish_at else privacy
    print(f"업로드 완료 ({when}): https://youtu.be/{video_id}{note}")
    shorts.notify_slack(f"[{shorts.CHANNEL_NAME}] AI 대결 쇼츠 ({when})\n*{script['title']}*\nhttps://youtu.be/{video_id}{note}")
    history.append({
        "date": shorts.today_kst(),
        "link": f"battle:{battle['id']}",
        "title": script["title"],
        "video_id": video_id,
        "voice": voice,
        "series": script["series"],
        **({"publish_at": publish_at.isoformat()} if publish_at else {}),
    })
    shorts.save_json(shorts.SHORTS_HISTORY_FILE, history)


if __name__ == "__main__":
    main()
