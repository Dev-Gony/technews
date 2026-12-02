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


def verdict_of(truth, result, times):
    """(말할 문장, 화면 스티커 글씨, 둘 다 틀렸나)."""
    spoken = {CLAUDE_LABEL: "클로드", GEMINI_LABEL: "제미나이"}

    if truth is None:
        return "누가 더 웃겨요? / 댓글로 골라 주세요.", "누가 더 웃겨요?\n댓글로 투표!", False

    winners = [name for name, ok in result.items() if ok]

    if len(winners) == 2:
        # 둘 다 맞히면 승부는 빠르기로 (11/28 사용자)
        fast, slow = sorted(winners, key=lambda name: times[name])
        gap = round(times[slow] - times[fast], 1)

        if gap <= 0:
            return f"정답은 {truth}. / 둘 다 정답!", f"둘 다 정답!\n정답: {truth}", False

        return (f"정답은 {truth}. / 둘 다 맞혔는데 / {spoken[fast]}가 {speak_seconds(gap)} 더 빨랐어요.",
                f"{fast} 승!\n{speak_seconds(gap)} 더 빠름", False)

    if winners:
        return f"정답은 {truth}. / {spoken[winners[0]]}만 맞혔어요!", f"{winners[0]} 승!\n정답: {truth}", False

    return f"정답은 {truth}. / 둘 다 땡!", f"둘 다 땡!\n정답: {truth}", True


def build_script(battle, answers, times):
    """채팅형 쇼츠 대본. 돌려주는 값: (script, grading). cut마다 role이 있다 (hook/question/Claude/Gemini/verdict/cta)."""
    truth, result = grade(battle.get("check"), answers)
    say, sticker, all_wrong = verdict_of(truth, result, times)
    kind = battle.get("kind") or ("nonsense" if (battle.get("check") or {}).get("type") == "nonsense" else "mission")
    verb = "내 봤어요." if kind in ("nonsense", "quiz") else "시켜 봤어요."
    question = battle["cover"].replace("\n", " ")

    def cut(role, line, emphasis=()):
        return {"role": role, "line": shorts.speakable_numbers(line), "emphasis": list(emphasis), "heading": "", "section": "",
                "visual": {"type": "none"}}

    cuts = [
        cut("hook", f"AI 두 개한테 / {battle['hook']} / {verb}"),
        cut("question", chunk_line(question)),
        cut(CLAUDE_LABEL, f"클로드는요, / {chunk_line(answers[CLAUDE_LABEL])}"),
        cut(GEMINI_LABEL, f"제미나이는요, / {chunk_line(answers[GEMINI_LABEL])}"),
        cut("verdict", say, [truth] if truth else []),
    ]

    if truth is not None:
        cuts.append(cut("cta", "AI 솔직히 / 좀 멍청하죠? / 정답 알면 댓글로!" if all_wrong else "여러분은 / 바로 맞히셨나요? / 댓글로 알려 주세요."))

    series = SERIES_BY_KIND.get(kind, "AI 대결")
    script = {
        "title": battle["title"],
        "cover": battle["cover"],
        "series": series,
        "hashtags": ["AI개멍청", "넌센스퀴즈" if kind in ("nonsense", "quiz") else "아재개그" if kind == "dadjoke" else "AI병맛", "Claude", "Gemini", "AI"],
        "sticker": sticker,
        "cuts": cuts,
    }
    return script, {"truth": truth, "result": result, "all_wrong": all_wrong}


def build_chat_props(script, battle, answers, times, grading, narration_path, cut_words, run_name):
    """ChatShort(video/src/chat/ChatShort.tsx) props. 말풍선·반응·자막 타이밍은 내레이션 단어 시각에 맞춘다."""
    public_dir = os.path.join(shorts.VIDEO_PROJECT_DIR, "public", run_name)
    os.makedirs(public_dir, exist_ok=True)
    shutil.copyfile(narration_path, os.path.join(public_dir, "narration.mp3"))

    total = shorts.ms_to_frame(shorts.audio_duration(narration_path) * 1000 + 900)
    cuts = script["cuts"]
    starts = [0] + [shorts.ms_to_frame(words[0]["startMs"]) if words else 0 for words in cut_words[1:]]
    ends = starts[1:] + [total]
    role_at = {cut["role"]: index for index, cut in enumerate(cuts)}
    messages, reactions, sfx, captions = [], [], [{"src": "sfx/impact.wav", "from": 0, "volume": 0.45}], []

    for index, (cut, words) in enumerate(zip(cuts, cut_words)):
        chunks = shorts.caption_chunks(words, cut["emphasis"], shorts.caption_segments(cut))
        froms = [shorts.ms_to_frame(chunk["startMs"]) for chunk in chunks]

        for number, chunk in enumerate(chunks):
            to = froms[number + 1] if number + 1 < len(froms) else ends[index]
            captions.append({"text": chunk["text"], "from": froms[number], "to": max(to, froms[number] + 1), "emphasis": chunk["emphasis"]})

    # 두 AI에게 준 문제 문장 그대로 (넌센스 퀴즈라는 말까지)
    # 첫 화면부터 채팅방이 비어 있지 않게 질문은 영상 시작 직후에 보낸다 (대사로 읽는 건 question 컷)
    messages.append({"who": "me", "text": battle["prompt"], "from": 8})
    sfx.append({"src": "sfx/pop.wav", "from": 8, "volume": 0.4})
    model = {CLAUDE_LABEL: f"{shorts.CANDIDATE_MODEL.title()} · {speak_seconds(times[CLAUDE_LABEL])}",
             GEMINI_LABEL: f"{shorts.GEMINI_SCRIPT_MODEL} · {speak_seconds(times[GEMINI_LABEL])}"}
    funny = sum(ord(ch) for ch in battle["id"])

    for number, name in enumerate((CLAUDE_LABEL, GEMINI_LABEL)):
        at = starts[role_at[name]]
        length = max(ends[role_at[name]] - at, 20)
        type_frames = max(int(length * 0.5), 8)
        stamp = None if grading["truth"] is None else ("right" if grading["result"].get(name) else "wrong")
        messages.append({"who": name, "text": answers[name], "from": at, "typeFrames": type_frames, "meta": model[name],
                         **({"stamp": stamp} if stamp else {})})
        sfx.append({"src": "sfx/pop.wav", "from": at, "volume": 0.35})
        done = at + 10 + type_frames + 6

        if stamp == "wrong":
            reactions.append({"text": "(??????)", "from": done, "color": "#FF4D4D"})
            sfx.append({"src": "sfx/impact.wav", "from": done, "volume": 0.6})
        elif stamp == "right":
            reactions.append({"text": "(오… 맞힘)", "from": done, "color": "#3DDC84"})
            sfx.append({"src": "sfx/chime.wav", "from": done, "volume": 0.5})
        else:
            reactions.append({"text": FUNNY_REACTIONS[(funny + number) % len(FUNNY_REACTIONS)], "from": done})

    verdict_at = starts[role_at["verdict"]]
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


def build_description(script, battle, answers, grading, times):
    lines = [
        f"문제: {battle['prompt']}",
        "",
        f"Claude ({shorts.CANDIDATE_MODEL}, {speak_seconds(times[CLAUDE_LABEL])}): {answers[CLAUDE_LABEL]}",
        f"Gemini ({shorts.GEMINI_SCRIPT_MODEL}, {speak_seconds(times[GEMINI_LABEL])}): {answers[GEMINI_LABEL]}",
    ]

    if grading["truth"] is not None:
        lines += ["", f"정답: {grading['truth']}"]

    lines += ["", "두 AI에게 같은 문제를 그대로 주고, 받은 답을 고치지 않고 보여 줍니다.",
              "걸린 시간은 답을 받기까지의 API 시간입니다 (Claude는 Claude Code가 잰 시간, Gemini는 요청 왕복 시간).", "누가 이겼는지 댓글로 알려 주세요!", "",
              "이 영상의 음성은 AI로 생성되었습니다.", "#shorts #AI대결 #Claude #Gemini #AI"]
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
    script, grading = build_script(battle, answers, times)
    shorts.save_json(os.path.join(work_dir, "answers.json"), {"battle": battle, "answers": answers, "times": times, "grading": grading})
    shorts.save_json(os.path.join(work_dir, "script.json"), script)

    voice = shorts.GEMINI_TTS_VOICES[0]
    narration, cut_words, voice = shorts.synthesize_narration(script["cuts"], work_dir, voice)
    run_name = f"run-battle-{battle['id']}"
    props = build_chat_props(script, battle, answers, times, grading, narration, cut_words, run_name)
    video = render_chat(props, work_dir, os.path.join(work_dir, "short.mp4"), run_name)
    description = build_description(script, battle, answers, grading, times)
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
