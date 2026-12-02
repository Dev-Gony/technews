"""AI 대결 쇼츠 ("AI 솔직히 개멍청"): 같은 말을 Claude와 Gemini에게 실제로 보내고, 받은 답을 채팅 화면으로 보여 준다.

11/28 조사(국내 IT 채널 상위 100곳): 뉴스형 AI 쇼츠는 구독자 대비 조회수가 가장 낮고,
"GPT vs 심심이 끝말잇기 대결"(타임리스)처럼 AI를 직접 시켜 본 영상이 잘 퍼진다.
12/02 사용자 피드백: 긴 글 읽는 영상이 되면 재미없다 → 답은 한 줄, 목소리 셋(진행·클로드·제미나이), 큰 말풍선, 30~40초.

흐름: 질문 → 두 AI 답 → "그게 무슨 뜻이야?"(해명) → "서로 점수 매겨 봐"(평가) → 판정 → 댓글 투표.
사실 규칙: 말풍선과 AI 목소리는 두 AI가 실제로 한 말 그대로다 (지어내지 않는다). 정답 있는 문제만 코드가 채점한다.
문제 목록은 config/battles.json, 기록은 shorts_history.json에 link "battle:<id>".
"""

import argparse
import os
import re
import shutil
import subprocess
import time
import urllib.error
from zoneinfo import ZoneInfo

import shorts

BATTLES_FILE = "config/battles.json"
OUTPUT_DIR = "runtime/battle"
CLAUDE_LABEL = "Claude"
GEMINI_LABEL = "Gemini"
NAMES = (CLAUDE_LABEL, GEMINI_LABEL)
SPOKEN = {CLAUDE_LABEL: "클로드", GEMINI_LABEL: "제미나이"}
FPS = shorts.VIDEO_FPS

ANSWER_SYSTEM = (
    "너는 쇼츠 영상에 나오는 AI 대결 참가자다. 한국어로 한 줄만 답한다. 반드시 25자 이내.\n"
    "설명·인사·이모지·마크다운·따옴표 없이 답만 쓴다. 숫자로만 답하라고 하면 숫자만 쓴다."
)
ANSWER_SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "string"}},
    "required": ["answer"],
    "additionalProperties": False,
}
RATING_SCHEMA = {
    "type": "object",
    "properties": {"score": {"type": "integer"}, "comment": {"type": "string"}},
    "required": ["score", "comment"],
    "additionalProperties": False,
}

SERIES_BY_KIND = {
    "dadjoke": "AI 아재개그 대결",
    "nonsense": "AI 개멍청 테스트",
    "quiz": "AI 개멍청 테스트",
    "mission": "AI 병맛 미션",
}

# 목소리 셋 (모두 여성 목소리: 사용자는 남성 목소리를 싫어한다). 말투 지시는 Gemini TTS 앞에 붙는다.
VOICES = {
    "narrator": ("Leda", "유튜브 쇼츠 진행자처럼 장난스럽고 빠르게, 친구한테 태클 거는 말투로 읽어 줘:\n"),
    CLAUDE_LABEL: ("Kore", "자신만만한 AI 챗봇처럼 또박또박, 살짝 잘난 척하는 말투로 읽어 줘:\n"),
    GEMINI_LABEL: ("Zephyr", "엉뚱하고 해맑은 AI 챗봇처럼 밝고 통통 튀게 읽어 줘:\n"),
}

# 정답이 없는 문제(아재개그·미션)에서 답 뒤에 붙는 반응. AI를 놀리는 농담이지 사실 주장이 아니다.
FUNNY_REACTIONS = ["(정적…)", "(진지함)", "(웃으라고 한 거지?)", "(나름 뿌듯)", "(썰렁)", "(이게 맞나)", "(자신감 무엇)"]
EXPLAIN_REACTIONS = ["(변명 시작)", "(진지하게 해명 중)", "(설명하니까 더 썰렁)"]


def clean_answer(text):
    """마크다운·이모지·따옴표만 걷어낸다. 내용은 자르지 않는다 (잘린 답은 깨진 것처럼 보이고 뜻이 바뀐다)."""
    text = re.sub(r"[*_`#>]+", "", text or "")
    text = re.sub(r"[\U0001F000-\U0001FAFF☀-➿]", "", text)
    return re.sub(r"\s+", " ", text).strip().strip('"“”').strip()


def ask(name, prompt, schema=ANSWER_SCHEMA):
    """한 AI에게 한 번 묻는다. 돌려주는 값: (JSON 답, 걸린 초 — Claude는 Claude Code가 잰 API 시간, Gemini는 요청 왕복)."""
    meta = {}

    if name == CLAUDE_LABEL:
        result = shorts.claude_json(ANSWER_SYSTEM, prompt, schema, model=shorts.CANDIDATE_MODEL, meta=meta)
    else:
        # 짧은 답이라 오래 기다릴 필요가 없다 (응답이 안 오면 60초 만에 다시 시도)
        result = shorts.gemini_json(ANSWER_SYSTEM, prompt, schema, timeout=60, meta=meta)

    return result, round(meta.get("seconds", 0), 1)


def ask_both(prompt):
    """같은 문제를 두 AI에게. 돌려주는 값: ({이름: 답}, {이름: 초})."""
    answers, times = {}, {}

    for name in NAMES:
        result, seconds = ask(name, prompt)
        answers[name], times[name] = clean_answer(result["answer"]), seconds

    return answers, times


def first_number(text):
    match = re.search(r"-?\d+(?:\.\d+)?", (text or "").replace(",", ""))
    return float(match.group()) if match else None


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

    return f"{truth:g}", {name: first_number(answer) == truth for name, answer in answers.items()}


def speak_seconds(value):
    return f"{value:g}초"


def other(name):
    return GEMINI_LABEL if name == CLAUDE_LABEL else CLAUDE_LABEL


def kind_of(battle):
    return battle.get("kind") or ("nonsense" if (battle.get("check") or {}).get("type") == "nonsense" else "mission")


def follow_ups(battle, answers, grading):
    """2·3번째 턴: 해명(자기 답이 무슨 뜻인지 / 퀴즈를 틀렸으면 변명, 맞혔으면 자랑)과 상대 답 평가(10점 만점 + 한 줄).
    모두 두 AI가 실제로 한 말 그대로 쓴다."""
    truth, result = grading["truth"], grading["result"]
    question = battle["cover"].replace("\n", " ")
    explain, rating = {}, {}

    for name in NAMES:
        if truth is not None and not result.get(name):
            prompt = f"퀴즈 '{question}'의 정답은 '{truth}'였어. 너는 '{answers[name]}'라고 답했어. 한 줄로 변명해 봐."
        elif truth is not None:
            prompt = f"퀴즈 '{question}'의 정답 '{truth}'를 맞혔어! 한 줄로 자랑해 봐."
        else:
            prompt = f"너는 '{battle['prompt']}'라는 부탁에 '{answers[name]}'라고 답했어. 이게 무슨 뜻인지 한 줄로 설명해 줘."

        explain[name] = clean_answer(ask(name, prompt)[0]["answer"])

    for name in NAMES:
        prompt = (f"'{battle['prompt']}'라는 부탁에 상대 AI가 '{answers[other(name)]}'라고 답했어. "
                  "10점 만점에 몇 점인지 매기고, 한 줄(25자 이내)로 솔직하게 평가해 줘.")
        rated = ask(name, prompt, RATING_SCHEMA)[0]
        rating[name] = {"score": max(0, min(10, int(rated["score"]))), "comment": clean_answer(rated["comment"])}

    return {"explain": explain, "rating": rating}


def verdict_of(truth, result, times, rating=None):
    """(진행자가 말할 문장, 화면 스티커 글씨, 둘 다 틀렸나)."""
    if truth is None:
        if rating:
            # 받은 점수 = 상대가 매긴 점수
            got = {name: rating[other(name)]["score"] for name in NAMES}

            if got[CLAUDE_LABEL] != got[GEMINI_LABEL]:
                winner = max(NAMES, key=lambda name: got[name])
                return (f"서로 매긴 점수로는 {SPOKEN[winner]} 승! 여러분 생각은요?",
                        f"{winner} 승!\n{got[CLAUDE_LABEL]}점 vs {got[GEMINI_LABEL]}점", False)

        return "누가 더 웃겨요? 댓글로 골라 주세요.", "누가 더 웃겨요?\n댓글로 투표!", False

    winners = [name for name, ok in result.items() if ok]

    if len(winners) == 2:
        # 둘 다 맞히면 승부는 빠르기로 (11/28 사용자)
        fast, slow = sorted(winners, key=lambda name: times[name])
        gap = round(times[slow] - times[fast], 1)

        if gap <= 0:
            return f"정답은 {truth}. 둘 다 정답!", f"둘 다 정답!\n정답: {truth}", False

        return (f"정답은 {truth}! 둘 다 맞혔는데 {SPOKEN[fast]}가 {speak_seconds(gap)} 더 빨랐어요.",
                f"{fast} 승!\n{speak_seconds(gap)} 더 빠름", False)

    if winners:
        return f"정답은 {truth}! {SPOKEN[winners[0]]}만 맞혔어요.", f"{winners[0]} 승!\n정답: {truth}", False

    return f"정답은 {truth}! 둘 다 땡! AI 솔직히… 좀 멍청하죠?", f"둘 다 땡!\n정답: {truth}", True


def build_script(battle, answers, times, extra=None):
    """대사 목록. 줄마다 말하는 사람(narrator/Claude/Gemini), 읽을 말, 채팅 말풍선, 반응, 뒤 쉼(초)."""
    truth, result = grade(battle.get("check"), answers)
    say, sticker, all_wrong = verdict_of(truth, result, times, (extra or {}).get("rating"))
    kind = kind_of(battle)
    quiz = kind in ("nonsense", "quiz")
    funny = sum(ord(ch) for ch in battle["id"])
    lines = [{"speaker": "narrator", "text": f"AI 두 개한테 {battle['hook']} {'내 봤어요' if quiz else '시켜 봤어요'}.", "caption": True}]

    for number, name in enumerate(NAMES):
        stamp = None if truth is None else ("right" if result.get(name) else "wrong")
        reaction = ({"text": "(??????)", "color": "#FF4D4D", "sfx": "impact"} if stamp == "wrong"
                    else {"text": "(오… 맞힘)", "color": "#3DDC84", "sfx": "chime"} if stamp == "right"
                    else {"text": FUNNY_REACTIONS[(funny + number) % len(FUNNY_REACTIONS)], "sfx": "pop"})
        meta = f"{shorts.CANDIDATE_MODEL.title() if name == CLAUDE_LABEL else shorts.GEMINI_SCRIPT_MODEL} · {speak_seconds(times[name])}"
        lines.append({"speaker": name, "text": answers[name], "reaction": reaction, "pause": 0.7,
                      "bubble": {"who": name, "text": answers[name], "meta": meta, **({"stamp": stamp} if stamp else {})}})

    if extra:
        tackle = ("둘 다 틀렸네? 왜 그렇게 답했어?" if all_wrong else f"정답은 {truth}! 왜 그렇게 답했어?") if quiz else "잠깐, 그게 무슨 뜻이야?"
        lines.append({"speaker": "narrator", "text": tackle, "caption": True, "bubble": {"who": "me", "text": tackle}})

        for number, name in enumerate(NAMES):
            text = extra["explain"][name]
            lines.append({"speaker": name, "text": text, "bubble": {"who": name, "text": text}, "pause": 0.6,
                          "reaction": {"text": EXPLAIN_REACTIONS[(funny + number) % len(EXPLAIN_REACTIONS)]}})

        ask_rate = "그럼 서로 점수 매겨 봐! 10점 만점!"
        lines.append({"speaker": "narrator", "text": ask_rate, "caption": True, "bubble": {"who": "me", "text": ask_rate}})

        for name in NAMES:
            score, comment = extra["rating"][name]["score"], extra["rating"][name]["comment"]
            text = f"{SPOKEN[other(name)]} {score}점. {comment}"
            reaction = ({"text": "(팩폭)", "color": "#FF4D4D", "sfx": "impact"} if score <= 3
                        else {"text": "(후하네)", "color": "#3DDC84", "sfx": "chime"} if score >= 8 else {"text": "(애매)", "sfx": "pop"})
            lines.append({"speaker": name, "text": text, "reaction": reaction, "pause": 0.6,
                          "bubble": {"who": name, "text": f"{other(name)} {score}점. {comment}"}})

    lines.append({"speaker": "narrator", "text": say, "caption": True, "verdict": True})

    for line in lines:
        line["text"] = shorts.speakable_numbers(line["text"])

    script = {
        "title": battle["title"],
        "cover": battle["cover"],
        "series": SERIES_BY_KIND.get(kind, "AI 대결"),
        "hashtags": ["AI개멍청", "넌센스퀴즈" if quiz else "아재개그" if kind == "dadjoke" else "AI병맛", "Claude", "Gemini", "AI"],
        "sticker": sticker,
        "lines": lines,
    }
    return script, {"truth": truth, "result": result, "all_wrong": all_wrong}


TTS_WAITS = [10, 30, 60]


def tts_clip(text, path, speaker):
    """대사 한 줄을 그 사람 목소리로. 앞뒤 무음은 잘라서 대화가 빠르게 이어지게 한다."""
    voice, style = VOICES[speaker]
    raw = path + ".raw.mp3"

    for attempt in range(len(TTS_WAITS) + 1):
        try:
            shorts.gemini_tts(text, raw, voice, style=style)
            break
        except (urllib.error.URLError, TimeoutError, KeyError) as error:
            if attempt == len(TTS_WAITS):
                raise
            print(f"TTS 실패({error}), {TTS_WAITS[attempt]}초 뒤 다시 ({speaker})")
            time.sleep(TTS_WAITS[attempt])

    trim = "silenceremove=start_periods=1:start_threshold=-45dB,areverse,silenceremove=start_periods=1:start_threshold=-45dB,areverse"
    subprocess.run([shorts.ffmpeg_exe(), "-v", "error", "-y", "-i", raw, "-af", trim, "-b:a", "160k", path], check=True, timeout=120)
    os.remove(raw)
    return path, shorts.audio_duration(path)


def synthesize(script, work_dir):
    """줄마다 목소리 파일을 만들고 시간표를 짠다. 돌려주는 값: [{line, file, from(초), seconds}], 전체 길이(초)."""
    timeline, at = [], 0.35

    for index, line in enumerate(script["lines"]):
        path, seconds = tts_clip(line["text"], os.path.join(work_dir, f"line{index:02d}.mp3"), line["speaker"])
        timeline.append({"line": line, "file": path, "from": at, "seconds": seconds})
        at += seconds + line.get("pause", 0.35)

    return timeline, at + 1.2


def build_chat_props(script, battle, timeline, total, run_name):
    """ChatShort(video/src/chat/ChatShort.tsx) props: 말풍선은 그 말을 시작할 때 나타나 말하는 동안 써지고,
    반응은 말이 끝날 때, 아래 자막은 진행자 대사만 (말풍선과 같은 글을 두 번 보이지 않게)."""
    public_dir = os.path.join(shorts.VIDEO_PROJECT_DIR, "public", run_name)
    os.makedirs(public_dir, exist_ok=True)
    frame = lambda seconds: int(round(seconds * FPS))
    # 첫 화면부터 채팅방이 비어 있지 않게, 두 AI에게 보낸 문제 문장 그대로를 시작 직후에 보낸다
    messages = [{"who": "me", "text": battle["prompt"], "from": 6}]
    reactions, captions, verdict = [], [], None
    sfx = [{"src": "sfx/impact.wav", "from": 0, "volume": 0.4}, {"src": "sfx/pop.wav", "from": 6, "volume": 0.4}]

    for index, item in enumerate(timeline):
        line, start, length = item["line"], frame(item["from"]), frame(item["seconds"])
        name = f"line{index:02d}.mp3"
        shutil.copyfile(item["file"], os.path.join(public_dir, name))
        sfx.append({"src": f"{run_name}/{name}", "from": start, "volume": 1.0})

        if line.get("bubble"):
            bubble = line["bubble"]
            ai = bubble["who"] != "me"
            messages.append({**bubble, "from": start, **({"typeFrames": max(int(length * 0.75) - 10, 6)} if ai else {})})
            sfx.append({"src": "sfx/pop.wav", "from": start, "volume": 0.3})

        if line.get("reaction"):
            reaction = line["reaction"]
            reactions.append({"text": reaction["text"], "from": start + length, **({"color": reaction["color"]} if reaction.get("color") else {})})

            if reaction.get("sfx"):
                sfx.append({"src": f"sfx/{reaction['sfx']}.wav", "from": start + length, "volume": 0.55})

        if line.get("caption"):
            captions.append({"text": line["text"], "from": start, "to": start + length + 6, "emphasis": bool(line.get("verdict"))})

        if line.get("verdict"):
            verdict = {"text": script["sticker"], "from": start}
            sfx.append({"src": "sfx/whoosh1.wav", "from": max(start - 3, 0), "volume": 0.35})

    return {
        "tag": f"{shorts.CHANNEL_NAME.upper()} · {script['series']}",
        "title": [part.strip() for part in battle["cover"].split("\n") if part.strip()][:2],
        "room": "AI 단톡방",
        "messages": messages,
        "reactions": reactions,
        "captions": captions,
        "verdict": verdict,
        "sfx": sfx,
        "durationInFrames": frame(total),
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

    for line in script["lines"]:
        bubble = line.get("bubble")

        if bubble:
            lines.append(f"{'나' if bubble['who'] == 'me' else bubble['who']}: {bubble['text']}")

    lines += ["", f"두 AI(Claude {shorts.CANDIDATE_MODEL}, {shorts.GEMINI_SCRIPT_MODEL})에게 같은 말을 그대로 보내고, 받은 답을 고치지 않고 보여 줍니다.",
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

    timeline, total = synthesize(script, work_dir)
    run_name = f"run-battle-{battle['id']}"
    props = build_chat_props(script, battle, timeline, total, run_name)
    video = render_chat(props, work_dir, os.path.join(work_dir, "short.mp4"), run_name)
    description = build_description(script, battle)
    report = shorts.probe_video(video)
    problems = shorts.find_video_problems(report, [("제목", script["title"]), ("설명란", description)])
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

    # 채팅형 쇼츠는 잡지 썸네일과 화면이 달라서 썸네일을 따로 넣지 않는다 (YouTube가 영상 장면에서 고른다)
    video_id, privacy = shorts.youtube_upload_file(video, metadata)
    when = f"예약 공개 {publish_at:%m/%d %H:%M} KST" if publish_at else privacy
    print(f"업로드 완료 ({when}): https://youtu.be/{video_id}")
    shorts.notify_slack(f"[{shorts.CHANNEL_NAME}] AI 대결 쇼츠 ({when})\n*{script['title']}*\nhttps://youtu.be/{video_id}")
    history.append({
        "date": shorts.today_kst(),
        "link": f"battle:{battle['id']}",
        "title": script["title"],
        "video_id": video_id,
        "voice": "Leda/Kore/Zephyr",
        "series": script["series"],
        **({"publish_at": publish_at.isoformat()} if publish_at else {}),
    })
    shorts.save_json(shorts.SHORTS_HISTORY_FILE, history)


if __name__ == "__main__":
    main()
