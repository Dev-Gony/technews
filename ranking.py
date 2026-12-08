"""데이터 랭킹 쇼츠 (12/08 방향 전환: "알아두면 좋은 IT 정보" + 데이터 레이스 차트).

공개 통계(StatCounter Global Stats, CC BY-SA 3.0)를 연도별로 받아 막대 레이스 차트로 그리고,
그 숫자 안에서만 내레이션을 쓴다. 대본에 데이터에 없는 숫자가 들어가면 다시 쓰게 하고, 그래도 있으면 멈춘다.

흐름: 데이터 받기 → 사실 목록 계산(코드) → Claude 대본 → 숫자 검사 → Gemini TTS 한 번 → Whisper 시점 →
Remotion RaceShort 렌더 → 배경음. 지금은 시안 단계라 업로드 기능은 없다.
"""

import argparse
import csv
import io
import os
import re
import shutil
import urllib.parse
import urllib.request
from datetime import datetime

import shorts

RANKINGS_FILE = os.path.join("config", "rankings.json")
STATCOUNTER_URL = "https://gs.statcounter.com/chart.php"
SOURCE_LABEL = "출처: StatCounter Global Stats · CC BY-SA 3.0"
FPS = 30
LEAD_IN = 0.3  # 음성 시작 전 여백(초)
TAIL = 1.6  # 마지막 말 뒤 여백(초)
ARRIVE = 0.8  # 문단 시작 뒤 그 해에 도착하기까지(초)
MAX_ITEMS = 8  # 화면에 한 번이라도 나오는 항목 수 상한 (색 구분이 되는 만큼)
VOICE = "Leda"
TTS_STYLE = ("유튜브 정보 쇼츠 내레이터처럼 읽어 줘. 차분하지만 빠르게, 숫자는 또렷하게, "
             "문장 끝을 늘이지 말고 다음 문장으로 바로 넘어가. 대사:\n")
COLORS = ["#4C8DFF", "#3DDC84", "#FFB020", "#FF5C7A", "#B38CFF", "#2ED3C6", "#FF8A3D", "#C7CBD6"]


# ---------- 데이터 ----------

def statcounter_url(topic):
    """StatCounter 차트 CSV 주소 (연 단위)."""
    query = {
        "device": topic["device"].replace("+", " & ").title(),
        "device_hidden": topic["device"],
        "statType_hidden": topic["stat"],
        "region_hidden": topic["region"],
        "granularity": "yearly",
        "statType": topic["stat_name"],
        "region": topic["region_name"],
        "fromInt": topic["from"],
        "toInt": topic["to"],
        "fromYear": topic["from"],
        "toYear": topic["to"],
        "csv": 1,
    }
    return STATCOUNTER_URL + "?" + urllib.parse.urlencode(query)


def parse_csv(text, exclude=()):
    """StatCounter CSV → {"years": [2009, ...], "items": {이름: [값, ...]}} (값은 %)."""
    rows = list(csv.reader(io.StringIO(text.strip())))

    if len(rows) < 3 or rows[0][0] != "Date":
        raise ValueError(f"StatCounter 응답이 예상과 다릅니다: {text[:120]!r}")

    header = rows[0]
    years = [int(row[0]) for row in rows[1:]]
    items = {}

    for column, name in enumerate(header[1:], start=1):
        if name in exclude:
            continue
        items[name] = [float(row[column] or 0) for row in rows[1:]]

    return {"years": years, "items": items}


def fetch_series(topic):
    request = urllib.request.Request(statcounter_url(topic), headers={"User-Agent": "Mozilla/5.0"})

    with urllib.request.urlopen(request, timeout=60) as response:
        text = response.read().decode("utf-8")

    return parse_csv(text, topic.get("exclude", ()))


def ranks_at(series, index):
    """index번째 해의 (이름, 값) 큰 순서."""
    return sorted(((name, values[index]) for name, values in series["items"].items()), key=lambda pair: -pair[1])


def shown_items(series, top):
    """한 해라도 상위 top 안에 든 항목 (원래 열 순서). 많으면 최고 순위·최고 값 순으로 자른다."""
    best = {}

    for index in range(len(series["years"])):
        for rank, (name, value) in enumerate(ranks_at(series, index)[:top]):
            if value <= 0:
                continue
            previous = best.get(name)
            best[name] = (min(previous[0], rank), max(previous[1], value)) if previous else (rank, value)

    chosen = sorted(best, key=lambda name: (best[name][0], -best[name][1]))[:MAX_ITEMS]
    return [name for name in series["items"] if name in chosen]


# ---------- 사실 목록 (코드가 계산, 대본은 이 안에서만) ----------

def pct(value):
    """1% 미만은 소수 한 자리 (0.22%를 "0%"라고 말하지 않게)."""
    return f"{value:.1f}%" if 0 < value < 1 else f"{round(value)}%"


def build_facts(series, topic):
    """대본에 쓸 수 있는 사실 문장들과, 대본에 나와도 되는 숫자 집합."""
    names = topic.get("names", {})
    label = lambda name: names.get(name, name)  # noqa: E731
    years = series["years"]
    top = topic["top"]
    facts, numbers = [], set()

    for index, year in enumerate(years):
        ranking = [(name, value) for name, value in ranks_at(series, index)[:top] if value > 0]
        facts.append(f"{year}년: " + ", ".join(f"{rank}위 {label(name)} {pct(value)}" for rank, (name, value) in enumerate(ranking, start=1)))

    for index in range(1, len(years)):
        before, after = ranks_at(series, index - 1)[0][0], ranks_at(series, index)[0][0]

        if before != after:
            facts.append(f"{years[index]}년에 1위가 {label(before)}에서 {label(after)}로 바뀜")

        previous_order = [name for name, _ in ranks_at(series, index - 1)[:top]]

        for name, _ in ranks_at(series, index)[:top]:
            if name not in previous_order:
                facts.append(f"{years[index]}년에 {label(name)}가 처음 상위 {top} 안에 들어옴")

    for name in shown_items(series, top):
        values = series["items"][name]
        peak = max(range(len(values)), key=lambda i: values[i])
        facts.append(f"{label(name)}: {years[0]}년 {pct(values[0])} → 최고 {years[peak]}년 {pct(values[peak])} → {years[-1]}년 {pct(values[-1])}")

    for values in series["items"].values():
        for value in values:
            numbers.update({str(round(value)), f"{value:.1f}".rstrip("0").rstrip(".")})

    numbers.update(str(year) for year in years)
    numbers.update(str(rank) for rank in range(1, top + 1))
    span = years[-1] - years[0]
    numbers.update({str(span), str(span + 1)})
    facts.append(f"기간: {years[0]}년~{years[-1]}년 ({span + 1}개 연도, {span}년 동안)")

    return facts, numbers


def stray_numbers(script, allowed):
    """대본 안 숫자 중 사실 목록에 없는 것."""
    text = " ".join([script["hook"], *(segment["text"] for segment in script["segments"]), script["outro"]])
    found = re.findall(r"\d+(?:\.\d+)?", text.replace(",", ""))
    return sorted({number for number in found if number not in allowed})


# ---------- 대본 ----------

SCRIPT_SYSTEM = """너는 한국어 IT 정보 쇼츠 작가다. 막대 레이스 차트(연도별 순위가 움직이는 그래프) 위에 깔 내레이션을 쓴다.

규칙:
- 숫자와 사실은 반드시 아래 '사실 목록'에 있는 것만 쓴다. 차이·배수·합계처럼 새로 계산한 숫자, 목록에 없는 이유·배경·회사 사정은 절대 쓰지 않는다.
  (예: "IE가 무너진 이유는 액티브X 때문" 같은 해석은 목록에 없으니 쓰면 안 된다.)
- 숫자는 아라비아 숫자와 %로 쓴다 (예: 93%, 2016년).
- hook: 첫 3초. 가장 놀라운 숫자 하나로 시작하는 한 문장 (25자 안팎).
- segments: 차트가 해당 연도에 도착할 때 읽는 말. 4~6개, 연도는 오름차순, 각 30~60자, ~요/~니다 말투.
  focus는 그 문장에서 강조할 항목의 원래 이름(목록의 영어 이름 그대로).
- outro: 마지막 해 결과를 한 문장으로 정리 (30자 안팎). 구독 요청·질문 금지.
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
                "properties": {"year": {"type": "integer"}, "text": {"type": "string"}, "focus": {"type": "string"}},
                "required": ["year", "text", "focus"],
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
    years = set(series["years"])
    stray = []

    for _ in range(2):
        script = shorts.claude_json(SCRIPT_SYSTEM, prompt, SCRIPT_SCHEMA)
        script["segments"] = sorted((s for s in script["segments"] if s["year"] in years), key=lambda s: s["year"])
        stray = stray_numbers(script, allowed)

        if not stray and script["segments"]:
            return script

        prompt += f"\n\n앞 대본에 사실 목록에 없는 숫자({', '.join(stray) or '연도 없음'})가 있었다. 목록에 있는 숫자만 써서 다시 써라."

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


def narrate(lines, work_dir):
    """대사 전체를 TTS 한 번으로 읽고, 받아쓰기 시점을 어절에 맞춘다. → (mp3 경로, 줄마다 [어절 시점])."""
    path = shorts.gemini_tts("\n".join(lines), os.path.join(work_dir, "voice.mp3"), VOICE, style=TTS_STYLE)
    text = " ".join(lines)
    words = shorts.align_to_script(text, shorts.transcribe_words(path), shorts.audio_duration(path) * 1000)
    return path, split_words(words, lines)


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


def race_keyframes(years, anchors, end_frame):
    """차트 진행(연도 위치 t)의 시간표. anchors: [(프레임, 연도)] — 그 프레임에 그 해에 도착한다.
    end_frame에 마지막 해에 도착한다. 프레임은 늘어나고 t는 줄지 않는다."""
    points = sorted([(int(frame), float(years.index(year))) for frame, year in anchors] + [(int(end_frame), float(len(years) - 1))])
    keyframes = []

    for frame, t in points:
        if keyframes:
            frame = max(frame, keyframes[-1]["frame"] + 1)
            t = max(t, keyframes[-1]["t"])
        keyframes.append({"frame": frame, "t": t})

    return keyframes


def build_props(topic, series, script, voice_src, per_line, total_seconds):
    """RaceShort(video/src/race/RaceShort.tsx) props."""
    years = series["years"]
    frame = lambda seconds: round((seconds + LEAD_IN) * FPS)  # noqa: E731
    segments = script["segments"]
    hook_words, segment_words, outro_words = per_line[0], per_line[1:-1], per_line[-1]

    # 훅이 끝나면 첫 해에서 출발. 각 문단은 시작 ARRIVE초 뒤 그 해에 도착해 문단이 끝날 때까지 머문다
    # (12/08 시안: 도착하자마자 다음 해로 떠나서 "2010년 93%"를 말할 때 화면은 2011년이었다).
    anchors = [(frame(hook_words[-1]["endMs"] / 1000), years[0])]
    for segment, words in zip(segments, segment_words):
        start, end = words[0]["startMs"] / 1000, words[-1]["endMs"] / 1000
        anchors += [(frame(min(start + ARRIVE, end)), segment["year"]), (frame(end), segment["year"])]
    keyframes = race_keyframes(years, anchors, frame(outro_words[0]["startMs"] / 1000))

    focus = [{"name": segment["focus"], "from": frame(words[0]["startMs"] / 1000), "to": frame(words[-1]["endMs"] / 1000)}
             for segment, words in zip(segments, segment_words) if segment["focus"] in series["items"]]
    captions = [{"text": chunk["text"], "from": frame(chunk["start"]), "to": frame(chunk["end"]) + 4}
                for words in per_line for chunk in caption_chunks(words)]
    names = shown_items(series, topic["top"])

    return {
        "tag": "ITGONY · 데이터로 보는 IT",
        "title": topic["title"],
        "source": SOURCE_LABEL,
        "unit": "%",
        "top": topic["top"],
        "years": years,
        "items": [{"name": name, "label": topic["names"].get(name, name), "color": COLORS[index % len(COLORS)],
                   "values": [round(value, 2) for value in series["items"][name]]} for index, name in enumerate(names)],
        "keyframes": keyframes,
        "focus": focus,
        "captions": captions,
        "audio": voice_src,
        "sfx": [{"src": "sfx/impact.wav", "from": 0, "volume": 0.35}],
        "durationInFrames": round((total_seconds + LEAD_IN + TAIL) * FPS),
    }


def build_description(topic, series, script):
    years = series["years"]
    return "\n".join([
        script["hook"],
        "",
        f"{topic['subject']}, {years[0]}~{years[-1]}년 연 단위.",
        "숫자는 모두 StatCounter Global Stats 공개 데이터 그대로입니다 (StatCounter 추적 코드가 설치된 사이트 기준).",
        f"데이터: {statcounter_url(topic)}",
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


def parse_args():
    parser = argparse.ArgumentParser(description="데이터 랭킹 쇼츠 (시안: 업로드 없음)")
    parser.add_argument("--id", help="config/rankings.json의 주제 id")
    parser.add_argument("--out", default="output", help="결과 폴더")
    return parser.parse_args()


def main():
    args = parse_args()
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
