"""데이터 랭킹 쇼츠 (12/08 방향 전환: "알아두면 좋은 IT 정보" + 데이터 레이스 차트).

공개 통계(StatCounter Global Stats, CC BY-SA 3.0)를 월별로 받아, 2009년 1월부터 마지막으로 끝난 달까지
막대 레이스 차트가 쉬지 않고 흘러가게 그린다 (12/08 사용자 의견: 연도별로 한 칸씩은 지루하다).
내레이션은 그 숫자 안에서만 쓴다. 대본에 데이터에 없는 숫자가 들어가면 다시 쓰게 하고, 그래도 있으면 멈춘다.

흐름: 데이터 받기 → 사실 목록 계산(코드) → Claude 대본 → 숫자 검사 → Gemini TTS 한 번 → Whisper 시점 →
Remotion RaceShort 렌더 → 배경음. 지금은 시안 단계라 업로드 기능은 없다.
"""

import argparse
import csv
import io
import os
import re
import shutil
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta

import shorts

RANKINGS_FILE = os.path.join("config", "rankings.json")
STATCOUNTER_URL = "https://gs.statcounter.com/chart.php"
SOURCE_LABEL = "출처: StatCounter Global Stats · CC BY-SA 3.0"
FPS = 30
LEAD_IN = 0.3  # 음성 시작 전 여백(초)
TAIL = 0.6  # 마지막 말 뒤 여백(초)
END_CARD = 2.8  # 맨 끝 ITGONY 엔딩 카드(초)
ARRIVE = 0.6  # 문단 시작 뒤 그 달에 도착하기까지(초)
CLOSE_GAP = 3.0  # 1·2위 차이가 이만큼(%p) 이하면 접전 (캐스터가 "따라붙습니다!"를 외칠 수 있는 달)
HOLD = 1.0  # 그 달에서 잠깐 멈추는 시간(초). 나머지는 계속 흘러간다
VOICE = "Leda"
# 12/08 사용자 의견: 아나운서 목소리는 좋다, 경마 중계 캐스터처럼 "따라잡나요!! 가나요!!" 하면 재밌겠다.
TTS_STYLE = ("경마 중계 캐스터처럼 읽어 줘. 아나운서처럼 또렷한 발음은 유지하되, 레이스를 생중계하듯 흥분해서 빠르게, "
             "추격·역전 장면에선 목소리를 확 높여 외치듯, 숫자는 또박또박. 문장 사이를 끌지 말고 바로 이어 가. 대사:\n")
COLORS = ["#4C8DFF", "#3DDC84", "#FFB020", "#FF5C7A", "#B38CFF", "#2ED3C6", "#FF8A3D", "#C7CBD6",
          "#F06BD0", "#9BD94C", "#5AC8FA", "#E8C547", "#A1887F", "#7986CB"]


# ---------- 기간 ----------

def last_complete_month(today):
    """오늘 기준 마지막으로 끝난 달 "YYYY-MM" (이번 달은 아직 집계 중이라 뺀다)."""
    return (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")


def period_label(period):
    """화면 표시: "2016-05" → "2016.05"."""
    return period.replace("-", ".")


def period_spoken(period):
    """읽는 말: "2016-05" → "2016년 5월"."""
    year, month = period.split("-")
    return f"{year}년 {int(month)}월"


# ---------- 데이터 ----------

def statcounter_url(topic, to_period):
    """StatCounter 차트 CSV 주소 (월 단위)."""
    query = {
        "device": topic["device"].replace("+", " & ").title(),
        "device_hidden": topic["device"],
        "statType_hidden": topic["stat"],
        "region_hidden": topic["region"],
        "granularity": "monthly",
        "statType": topic["stat_name"],
        "region": topic["region_name"],
        "fromInt": topic["from"].replace("-", ""),
        "toInt": to_period.replace("-", ""),
        "fromMonthYear": topic["from"],
        "toMonthYear": to_period,
        "csv": 1,
    }
    return STATCOUNTER_URL + "?" + urllib.parse.urlencode(query)


def parse_csv(text, exclude=(), until=None):
    """StatCounter CSV → {"periods": ["2009-01", ...], "items": {이름: [값, ...]}} (값은 %).
    until("YYYY-MM")보다 뒤 달은 버린다 (집계 중인 이번 달)."""
    rows = list(csv.reader(io.StringIO(text.strip())))

    if len(rows) < 3 or rows[0][0] != "Date":
        raise ValueError(f"StatCounter 응답이 예상과 다릅니다: {text[:120]!r}")

    header = rows[0]
    rows = [row for row in rows[1:] if until is None or row[0] <= until]
    items = {}

    for column, name in enumerate(header[1:], start=1):
        if name in exclude:
            continue
        items[name] = [float(row[column] or 0) for row in rows]

    return {"periods": [row[0] for row in rows], "items": items}


def fetch_series(topic, today=None):
    until = topic.get("to") or last_complete_month(today or date.today())
    request = urllib.request.Request(statcounter_url(topic, until), headers={"User-Agent": "Mozilla/5.0"})

    with urllib.request.urlopen(request, timeout=60) as response:
        text = response.read().decode("utf-8")

    return parse_csv(text, topic.get("exclude", ()), until)


def ranks_at(series, index):
    """index번째 달의 (이름, 값) 큰 순서."""
    return sorted(((name, values[index]) for name, values in series["items"].items()), key=lambda pair: -pair[1])


def shown_items(series, top):
    """한 달이라도 상위 top 안에 든 항목 전부 (원래 열 순서).
    개수를 자르면 안 된다: 12/08 시안에서 8개로 잘랐더니 2026년 11월 실제 4위 엣지(7.7%)가 빠지고 0.7%가 4위처럼 보였다."""
    chosen = {name for index in range(len(series["periods"])) for name, value in ranks_at(series, index)[:top] if value > 0}
    return [name for name in series["items"] if name in chosen]


# ---------- 사실 목록 (코드가 계산, 대본은 이 안에서만) ----------

def pct(value):
    """1% 미만은 소수 한 자리 (0.22%를 "0%"라고 말하지 않게)."""
    return f"{value:.1f}%" if 0 < value < 1 else f"{round(value)}%"


def build_facts(series, topic):
    """대본에 쓸 수 있는 사실 문장들과, 대본에 나와도 되는 숫자 집합.
    월별 전부를 넘기면 너무 길어서: 매년 1월과 마지막 달 순위, 1위가 바뀐 달, 처음 상위권에 든 달, 항목별 처음·최고·마지막."""
    names = topic.get("names", {})
    label = lambda name: names.get(name, name)  # noqa: E731
    periods = series["periods"]
    top = topic["top"]
    facts, numbers = [], set()
    last = len(periods) - 1

    for index, period in enumerate(periods):
        if period.endswith("-01") or index == last:
            ranking = [(name, value) for name, value in ranks_at(series, index)[:top] if value > 0]
            facts.append(f"{period_spoken(period)}: " + ", ".join(f"{rank}위 {label(name)} {pct(value)}" for rank, (name, value) in enumerate(ranking, start=1)))

    entered = set(name for name, _ in ranks_at(series, 0)[:top])

    for index in range(1, len(periods)):
        before, after = ranks_at(series, index - 1)[0], ranks_at(series, index)[0]

        if before[0] != after[0]:
            values = series["items"]
            facts.append(f"{period_spoken(periods[index])}: 1위가 {label(before[0])}에서 {label(after[0])}로 바뀜 "
                         f"({label(after[0])} {pct(after[1])}, {label(before[0])} {pct(values[before[0]][index])})")

        for name, value in ranks_at(series, index)[:top]:
            if name not in entered and value > 0:
                entered.add(name)
                facts.append(f"{period_spoken(periods[index])}: {label(name)} 처음 상위 {top} 안에 들어옴 ({pct(value)})")

    close = False
    for index, period in enumerate(periods):
        (first, first_value), (second, second_value) = ranks_at(series, index)[:2]
        now_close = first_value - second_value <= CLOSE_GAP
        if now_close and not close and index > 0:
            facts.append(f"{period_spoken(period)}: 1·2위 접전 시작 ({label(first)} {pct(first_value)}, {label(second)} {pct(second_value)})")
        close = now_close

    for name in shown_items(series, top):
        values = series["items"][name]
        peak = max(range(len(values)), key=lambda i: values[i])
        facts.append(f"{label(name)}: {period_spoken(periods[0])} {pct(values[0])} → 최고 {period_spoken(periods[peak])} {pct(values[peak])}"
                     f" → {period_spoken(periods[-1])} {pct(values[-1])}")

    for values in series["items"].values():
        for value in values:
            numbers.update({str(round(value)), f"{value:.1f}".rstrip("0").rstrip(".")})

    years = sorted({int(period[:4]) for period in periods})
    numbers.update(str(year) for year in years)
    numbers.update(str(month) for month in range(1, 13))
    numbers.update(str(rank) for rank in range(1, top + 1))
    span = years[-1] - years[0]
    numbers.update({str(span), str(span + 1)})
    facts.append(f"기간: {period_spoken(periods[0])}~{period_spoken(periods[-1])} (월별 {len(periods)}개, {span}년 남짓)")

    return facts, numbers


def stray_numbers(script, allowed):
    """대본 안 숫자 중 사실 목록에 없는 것."""
    text = " ".join([script["hook"], *(segment["text"] for segment in script["segments"]), script["outro"]])
    found = re.findall(r"\d+(?:\.\d+)?", text.replace(",", ""))
    return sorted({number for number in found if number not in allowed})


# ---------- 대본 ----------

SCRIPT_SYSTEM = """너는 한국어 IT 정보 쇼츠 작가다. 막대 레이스 차트(달마다 순위가 쉬지 않고 움직이는 그래프) 위에 깔 내레이션을 쓴다.
말투는 경마 중계 캐스터·해설위원이다: "자, 출발합니다!", "아, 따라붙습니다!", "역전! 역전입니다!", "1위 자리를 지켜 냅니다!" 처럼
생중계하듯 흥분한 짧은 외침을 섞는다. 단, 외침도 사실 목록과 맞아야 한다 (역전은 1위가 바뀐 달, 추격·접전은 접전으로 적힌 달).

규칙:
- 숫자와 사실은 반드시 아래 '사실 목록'에 있는 것만 쓴다. 차이·배수·합계처럼 새로 계산한 숫자, 목록에 없는 이유·배경·회사 사정은 절대 쓰지 않는다.
  (예: "IE가 무너진 이유는 액티브X 때문" 같은 해석은 목록에 없으니 쓰면 안 된다.)
- 숫자는 아라비아 숫자와 %로 쓴다 (예: 93%, 2016년 5월).
- hook: 첫 3초. 가장 놀라운 숫자 하나가 든 캐스터의 오프닝 외침 한 문장 (25자 안팎).
- segments: 차트가 그 달에 도착할 때 읽는 말. 4~6개, period는 "YYYY-MM"(사실 목록에 나온 달), 시간 순서, 각 30~60자, ~요/~니다 말투.
  문장 안에서도 그 달을 "2016년 5월"처럼 말한다. focus는 그 문장에서 강조할 항목의 원래 이름(목록의 영어 이름 그대로).
- 순위가 "올랐다/바뀌었다/제쳤다"는 말은 사실 목록에 그 변화가 적혀 있을 때만 쓴다.
- segments의 period는 마지막 달보다 앞이어야 한다 (마지막 달은 outro가 말한다).
- outro: 결승선 통과처럼 마지막 달 1·2위를 한 문장으로 외친다 (30자 안팎). 구독 요청·질문 금지.
- title: 유튜브 제목 (40자 이내, 숫자 하나 포함, 낚시·과장 금지).
- 전체 낭독 길이 40~55초."""

SCRIPT_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "hook": {"type": "string"},
        "segments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"period": {"type": "string"}, "text": {"type": "string"}, "focus": {"type": "string"}},
                "required": ["period", "text", "focus"],
            },
        },
        "outro": {"type": "string"},
    },
    "required": ["title", "hook", "segments", "outro"],
}


def write_script(topic, series, facts, allowed):
    """사실 목록 안에서 대본을 쓴다. 없는 숫자가 나오면 한 번 다시 쓰게 하고, 그래도 있으면 멈춘다."""
    names = ", ".join(f"{name}={topic['names'].get(name, name)}" for name in shown_items(series, topic["top"]))
    prompt = (f"주제: {topic['subject']}\n화면에 나오는 항목(영어 이름=읽는 이름): {names}\n\n사실 목록:\n- " + "\n- ".join(facts))
    periods = set(series["periods"])
    stray = []

    for _ in range(2):
        script = shorts.claude_json(SCRIPT_SYSTEM, prompt, SCRIPT_SCHEMA)
        # 마지막 달 문단은 뺀다: 마무리 문장과 겹쳐 끝에서 차트가 10초 가까이 멈췄다 (12/08 시안)
        script["segments"] = sorted((s for s in script["segments"] if s["period"] in periods and s["period"] < series["periods"][-1]),
                                    key=lambda s: s["period"])
        stray = stray_numbers(script, allowed)

        if not stray and script["segments"]:
            return script

        prompt += f"\n\n앞 대본에 사실 목록에 없는 숫자({', '.join(stray) or '맞는 달 없음'})가 있었다. 목록에 있는 숫자·달만 써서 다시 써라."

    raise RuntimeError(f"대본에 데이터에 없는 숫자가 남았습니다: {stray}")


def spoken(text, topic):
    """읽을 문장: 영어 항목 이름을 한국어 읽는 이름으로 (화면 자막도 같은 문장을 쓴다)."""
    for name, reading in sorted(topic.get("names", {}).items(), key=lambda pair: -len(pair[0])):
        text = re.sub(rf"(?<![A-Za-z]){re.escape(name)}(?![A-Za-z])", reading, text)
    return text


# ---------- 음성·시간표 ----------

def split_words(words, lines):
    """맞춰 둔 어절 시점 목록을 줄마다 나눈다."""
    per_line, index = [], 0

    for line in lines:
        count = len(line.split())
        per_line.append(words[index:index + count])
        index += count

    return per_line


def speech_check(text, heard):
    """받아쓴 말이 대본과 얼마나 맞는지: (대본 글자 중 들린 비율, 들린 글자 수 / 대본 글자 수)."""
    import difflib

    script = shorts._letters(text)
    spoken_letters = [char for word in heard for char in shorts._letters(word["text"])]
    matcher = difflib.SequenceMatcher(None, script, spoken_letters, autojunk=False)
    matched = sum(block.size for block in matcher.get_matching_blocks())
    return matched / max(len(script), 1), len(spoken_letters) / max(len(script), 1)


TTS_TRIES = 3
MIN_MATCH = 0.8  # 대본 글자 중 이만큼은 들려야 한다
MAX_EXTRA = 1.25  # 들린 글자가 대본보다 이만큼 넘게 많으면 TTS가 덧붙이거나 반복한 것


def narrate(lines, work_dir):
    """대사 전체를 TTS 한 번으로 읽고, 받아쓰기 시점을 어절에 맞춘다. → (mp3 경로, 줄마다 [어절 시점]).
    12/08 시안: 40초 분량 대본이 73초 음성으로 나와 자막·차트가 25초 넘게 멈췄다 → 받아쓴 말이 대본과 다르면 다시 읽힌다."""
    text = " ".join(lines)
    path = os.path.join(work_dir, "voice.mp3")

    for attempt in range(1, TTS_TRIES + 1):
        try:
            shorts.gemini_tts("\n".join(lines), path, VOICE, style=TTS_STYLE)
        except (KeyError, IndexError, OSError) as error:
            # 12/08: 음성 없이 빈 응답(KeyError 'content')이 온 적 있다 → 다시 읽기
            print(f"TTS {attempt}회 실패: {error!r}")
            time.sleep(10)
            continue

        heard = shorts.transcribe_words(path)
        match, extra = speech_check(text, heard)
        print(f"TTS {attempt}회: {shorts.audio_duration(path):.1f}초, 대본 일치 {match:.0%}, 글자 수 {extra:.0%}")

        if match >= MIN_MATCH and extra <= MAX_EXTRA:
            words = shorts.align_to_script(text, heard, shorts.audio_duration(path) * 1000)
            return path, split_words(words, lines)

        print("받아쓴 말: " + " ".join(word["text"] for word in heard)[:600])

    raise RuntimeError("TTS가 대본대로 읽지 않았습니다 (덧붙이거나 빠뜨림). 영상을 만들지 않습니다.")


def caption_chunks(words, limit=16):
    """어절을 화면 자막 조각(최대 limit자)으로 묶는다. 시점은 ms → 초."""
    chunks, current = [], []

    for word in words:
        if current and len(" ".join(w["text"] for w in current + [word])) > limit:
            chunks.append(current)
            current = []
        current.append(word)

    if current:
        chunks.append(current)

    return [{"text": " ".join(w["text"] for w in chunk), "start": chunk[0]["startMs"] / 1000, "end": chunk[-1]["endMs"] / 1000}
            for chunk in chunks]


def race_keyframes(count, anchors, end_frame):
    """차트 진행(달 위치 t, 0 = 첫 달)의 시간표. anchors: [(프레임, 달 index)] — 그 프레임에 그 달에 있다.
    end_frame에 마지막 달에 도착한다. 프레임은 늘어나고 t는 줄지 않는다."""
    points = sorted([(int(frame), float(index)) for frame, index in anchors] + [(int(end_frame), float(count - 1))])
    keyframes = []

    for frame, t in points:
        if keyframes:
            frame = max(frame, keyframes[-1]["frame"] + 1)
            t = max(t, keyframes[-1]["t"])
        keyframes.append({"frame": frame, "t": t})

    return keyframes


def build_props(topic, series, script, voice_src, per_line, total_seconds):
    """RaceShort(video/src/race/RaceShort.tsx) props."""
    periods = series["periods"]
    frame = lambda seconds: round((seconds + LEAD_IN) * FPS)  # noqa: E731
    segments = script["segments"]
    hook_words, segment_words, outro_words = per_line[0], per_line[1:-1], per_line[-1]

    # 훅이 끝나면 첫 달에서 출발해 쉬지 않고 흘러간다. 문단마다 시작 ARRIVE초 뒤 그 달에 도착해 HOLD초 멈췄다가 다시 흐른다.
    anchors = [(frame(hook_words[-1]["endMs"] / 1000), 0)]
    holds = []

    for segment, words in zip(segments, segment_words):
        start, end = words[0]["startMs"] / 1000, words[-1]["endMs"] / 1000
        arrive = min(start + ARRIVE, end)
        index = periods.index(segment["period"])
        anchors += [(frame(arrive), index), (frame(min(arrive + HOLD, end)), index)]
        holds.append({"from": frame(arrive), "to": frame(min(arrive + HOLD, end))})

    keyframes = race_keyframes(len(periods), anchors, frame(outro_words[0]["startMs"] / 1000))
    focus = [{"name": segment["focus"], "from": frame(min(words[0]["startMs"] / 1000 + ARRIVE, words[-1]["endMs"] / 1000)),
              "to": frame(words[-1]["endMs"] / 1000)}
             for segment, words in zip(segments, segment_words) if segment["focus"] in series["items"]]
    captions = [{"text": chunk["text"], "from": frame(chunk["start"]), "to": frame(chunk["end"]) + 4}
                for words in per_line for chunk in caption_chunks(words)]
    names = shown_items(series, topic["top"])

    return {
        "tag": "데이터로 보는 IT",
        "title": topic["title"],
        "source": SOURCE_LABEL,
        "unit": "%",
        "top": topic["top"],
        "periods": [period_label(period) for period in periods],
        "items": [{"name": name, "label": topic["names"].get(name, name), "color": COLORS[index % len(COLORS)],
                   "values": [round(value, 2) for value in series["items"][name]]} for index, name in enumerate(names)],
        "keyframes": keyframes,
        "holds": holds,
        "focus": focus,
        "captions": captions,
        "audio": voice_src,
        "sfx": [{"src": "sfx/impact.wav", "from": 0, "volume": 0.35},
                {"src": "sfx/whoosh1.wav", "from": round((total_seconds + LEAD_IN + TAIL) * FPS) - 4, "volume": 0.4}],
        "endCard": round((total_seconds + LEAD_IN + TAIL) * FPS),
        "durationInFrames": round((total_seconds + LEAD_IN + TAIL + END_CARD) * FPS),
    }


def build_description(topic, series, script):
    periods = series["periods"]
    return "\n".join([
        script["hook"],
        "",
        f"{topic['subject']}, {period_spoken(periods[0])}~{period_spoken(periods[-1])} 월별.",
        "숫자는 모두 StatCounter Global Stats 공개 데이터 그대로입니다 (StatCounter 추적 코드가 설치된 사이트 기준).",
        f"데이터: {topic.get('page') or statcounter_url(topic, periods[-1])}",
        "라이선스: CC BY-SA 3.0 (https://creativecommons.org/licenses/by-sa/3.0/)",
        "",
        "#IT #데이터 #shorts",
    ])


# ---------- 실행 ----------

def pick_topic(topics, topic_id):
    return next((topic for topic in topics if topic["id"] == topic_id), None) if topic_id else topics[0]


def render(props, work_dir, output_path, run_name):
    import bgm

    bgm.write_sfx(os.path.join(shorts.VIDEO_PROJECT_DIR, "public", "sfx"))
    rendered = os.path.join(work_dir, "rendered.mp4")

    try:
        shorts.render_with_remotion(props, work_dir, rendered, composition="RaceShort")
    finally:
        shutil.rmtree(os.path.join(shorts.VIDEO_PROJECT_DIR, "public", run_name), ignore_errors=True)

    return shorts.add_bgm(rendered, work_dir, output_path) if shorts.BGM_VOLUME > 0 else rendered


def upload_metadata(topic, saved):
    """이미 확인한 시안(script.json)으로 YouTube 메타데이터. 지금 바로 공개.
    설명란 데이터 링크는 CSV 주소 대신 사람이 보는 StatCounter 페이지(topic["page"])로 바꾼다."""
    lines = [f"데이터: {topic['page']}" if line.startswith("데이터: ") and topic.get("page") else line
             for line in saved["description"].split("\n")]
    return {
        "snippet": {"title": shorts.youtube_safe(saved["title"])[:100], "description": shorts.cut_bytes("\n".join(lines), 5000),
                    "tags": topic.get("tags", []), "categoryId": "28", "defaultLanguage": "ko", "defaultAudioLanguage": "ko"},
        "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True},
    }


def upload_saved(run_dir):
    """사람이 보고 고른 시안 폴더(final.mp4 + script.json)를 다시 만들지 않고 그대로 올린다.
    12/08: 사용자가 검색엔진 56초 시안을 보고 "이걸로 가자", 지금 바로 공개를 골랐다."""
    saved = shorts.load_json(os.path.join(run_dir, "script.json"), None)
    topic = pick_topic(shorts.load_json(RANKINGS_FILE, []), saved["topic"])
    video_id, privacy = shorts.youtube_upload_file(os.path.join(run_dir, "final.mp4"), upload_metadata(topic, saved))
    print(f"업로드 완료 ({privacy}): https://youtu.be/{video_id}")
    shorts.notify_slack(f"[{shorts.CHANNEL_NAME}] 데이터 랭킹 쇼츠 ({privacy})\n*{saved['title']}*\nhttps://youtu.be/{video_id}")
    return video_id


def parse_args():
    parser = argparse.ArgumentParser(description="데이터 랭킹 쇼츠")
    parser.add_argument("--id", help="config/rankings.json의 주제 id")
    parser.add_argument("--out", default="output", help="결과 폴더")
    parser.add_argument("--upload", metavar="RUN_DIR", help="이미 만든 시안 폴더를 그대로 YouTube에 올린다 (새로 만들지 않음)")
    return parser.parse_args()


def main():
    args = parse_args()

    if args.upload:
        upload_saved(args.upload)
        return

    topic = pick_topic(shorts.load_json(RANKINGS_FILE, []), args.id)

    if not topic:
        raise SystemExit(f"주제 {args.id}가 config/rankings.json에 없습니다.")

    run_name = f"race-{topic['id']}-{datetime.now().strftime('%Y%m%d%H%M%S')}"
    work_dir = os.path.abspath(os.path.join(args.out, run_name))
    os.makedirs(work_dir, exist_ok=True)

    series = fetch_series(topic)
    facts, allowed = build_facts(series, topic)
    script = write_script(topic, series, facts, allowed)
    lines = [spoken(text, topic) for text in [script["hook"], *(s["text"] for s in script["segments"]), script["outro"]]]
    print("대본:\n" + "\n".join(lines))

    voice_path, per_line = narrate(lines, work_dir)
    public_dir = os.path.join(shorts.VIDEO_PROJECT_DIR, "public", run_name)
    os.makedirs(public_dir, exist_ok=True)
    shutil.copyfile(voice_path, os.path.join(public_dir, "voice.mp3"))

    props = build_props(topic, series, script, f"{run_name}/voice.mp3", per_line, shorts.audio_duration(voice_path))
    output = render(props, work_dir, os.path.join(work_dir, "final.mp4"), run_name)

    shorts.save_json(os.path.join(work_dir, "script.json"), {"topic": topic["id"], "title": script["title"], "script": script,
                                                             "lines": lines, "facts": facts,
                                                             "description": build_description(topic, series, script)})
    print(f"완성: {output}")


if __name__ == "__main__":
    main()
