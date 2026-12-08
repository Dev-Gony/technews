import { Composition, Still } from "remotion";
import { Thumbnail, thumbnailSchema } from "./Thumbnail";
import { Banner, Profile, Watermark } from "./brand/Brand";
import { Cards, calculateCardsMetadata } from "./cards/Cards";
import { cardsSchema } from "./cards/schema";
import { shortSchema } from "./schema";
import { calculateShortMetadata, Short } from "./Short";
import { SAMPLE_EXPLAIN, SAMPLE_NEWS } from "./editorial/samples";
import { Weekly, weeklySchema } from "./weekly/Weekly";
import { calculateChatMetadata, ChatShort, chatShortSchema } from "./chat/ChatShort";
import { calculateRaceMetadata, RaceShort, raceShortSchema } from "./race/RaceShort";

// 실제 렌더링은 shorts.py / cards.py가 --props로 내용을 넘겨준다.
// defaultProps는 Studio 미리보기용 샘플이다. (효과음은 shorts.py 실행 시 public/sfx에 생성됨)
export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="Short"
        component={Short}
        schema={shortSchema}
        calculateMetadata={calculateShortMetadata}
        durationInFrames={150}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={{
          channel: "itgony",
          cover: "학습 없이\n성능 상승?",
          source: "출처: GeekNews · news.hada.io",
          audio: "sample/silence.mp3",
          durationInFrames: 150,
          sfx: [],
          cuts: [
            {
              from: 0,
              durationInFrames: 45,
              visual: { type: "hook", value: "학습 0번" },
              chunks: [
                { text: "학습", from: 0, durationInFrames: 20, emphasis: false },
                { text: "0번.", from: 20, durationInFrames: 25, emphasis: true },
              ],
            },
            {
              from: 45,
              durationInFrames: 55,
              visual: { type: "number", value: "0.016%", label: "수정한 가중치" },
              chunks: [
                { text: "딱 0.016%만", from: 0, durationInFrames: 25, emphasis: true },
                { text: "고쳤대요", from: 25, durationInFrames: 30, emphasis: false },
              ],
            },
            {
              from: 100,
              durationInFrames: 50,
              visual: { type: "code", code: "~/.ssh/authorized_keys\n+ 공격자 키 추가됨" },
              chunks: [
                { text: "근데", from: 0, durationInFrames: 20, emphasis: false },
                { text: "점수가 올랐어요", from: 20, durationInFrames: 30, emphasis: true },
              ],
            },
          ],
        }}
      />
      {/* news(크림 잡지) / explain(다크 코드) 스타일 미리보기용 샘플 */}
      {[
        { id: "ShortNews", props: SAMPLE_NEWS },
        { id: "ShortExplain", props: SAMPLE_EXPLAIN },
      ].map(({ id, props }) => (
        <Composition
          key={id}
          id={id}
          component={Short}
          schema={shortSchema}
          calculateMetadata={calculateShortMetadata}
          durationInFrames={props.durationInFrames}
          fps={30}
          width={1080}
          height={1920}
          defaultProps={props}
        />
      ))}
      {/* 인스타그램 카드뉴스 (1080x1350, 프레임 하나 = 카드 한 장) */}
      <Composition
        id="Cards"
        component={Cards}
        schema={cardsSchema}
        calculateMetadata={calculateCardsMetadata}
        durationInFrames={7}
        fps={1}
        width={1080}
        height={1350}
        defaultProps={{
          masthead: "GONY DAILY",
          date: "2026.11.04",
          section: "AI · 비용",
          handle: "@itgony",
          source: "출처: GeekNews",
          slides: [
            {
              type: "cover",
              label: "AI · 비용",
              title: "AI 비용 **90%** 줄인\nRevolut의 선택",
              body: "외부 API를 끊고 GLM을 직접 돌렸다.\n핀테크가 자체 호스팅으로 간 이유.",
            },
            {
              type: "story",
              label: "무슨 일이 있었나",
              title: "빌려 쓰던 AI를\n직접 돌리기로",
              items: [
                "외부 AI API 대신 오픈 모델 GLM을 자체 서버에 올렸다",
                "엔비디아 B200 56대로 사내 전체 AI 작업을 처리",
                "비용 부담이 사라지자 모든 업무에 AI를 붙였다",
              ],
            },
            {
              type: "number",
              label: "핵심 숫자",
              value: "1/10",
              title: "토큰당 비용",
              body: "외부 API 대비 토큰당 비용이 10분의 1로 줄었다.",
            },
            {
              type: "flow",
              label: "어떻게 했나",
              title: "자체 호스팅으로 가는 길",
              items: ["외부 API 사용량·비용 측정", "오픈 모델 GLM 선택", "B200 56대에 직접 배포", "전 업무에 AI 적용"],
            },
            {
              type: "checklist",
              label: "바로 써먹는 법",
              title: "우리 팀도 따져보자",
              items: [
                "이번 달 AI API 청구서에서 토큰 단가와 사용량 뽑기",
                "자체 호스팅 시 GPU·운영 인력 비용까지 넣어 손익 계산",
                "비용 때문에 AI를 못 붙인 업무 목록 만들기",
              ],
            },
            {
              type: "caution",
              label: "주의",
              title: "싸 보여도 공짜는 아니다",
              body: "자체 호스팅은 GPU 구매·전기·운영 인력이 따로 든다. 사용량이 적으면 오히려 비싸다.",
            },
            {
              type: "outro",
              label: "여러분 생각은?",
              title: "우리 팀은\n직접 돌릴까,\n빌려 쓸까?",
              body: "저장해두고 다음 비용 회의 때 꺼내 보세요.",
            },
          ],
        }}
      />
      {/* 쇼츠 썸네일: shorts.py가 --props로 제목과 대표 그래픽을 넘긴다 */}
      <Composition
        id="Thumbnail"
        component={Thumbnail}
        schema={thumbnailSchema}
        durationInFrames={120}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={{
          channel: "itgony",
          theme: "ink" as const,
          cover: `API 대신 GLM
비용 90%↓`,
          visual: {
            type: "metaphor" as const,
            rooms: [
              { place: "내 주방", actual: "자체 호스팅 GLM", icon: "server" },
              { place: "배달", actual: "외부 API", icon: "truck" },
            ],
          },
        }}
      />
      {/* 채널 꾸미기 이미지: npx remotion still src/index.ts <id> out.png */}
      {/* 주간 모음 영상 바탕(1920x1080)과 썸네일(1280x720). weekly.py가 --props로 내용을 넘긴다 */}
      {[
        { id: "WeeklyPanel", width: 1920, height: 1080, mode: "panel" as const },
        { id: "WeeklyThumb", width: 1280, height: 720, mode: "thumb" as const },
      ].map(({ id, width, height, mode }) => (
        <Still
          key={id}
          id={id}
          component={Weekly}
          schema={weeklySchema}
          width={width}
          height={height}
          defaultProps={{
            mode,
            heading: "이번 주 IT 소식 TOP 5",
            range: "11/17 ~ 11/23",
            current: 3,
            cover: "이번 주\nAI 소식 TOP 5",
            items: [
              { rank: 5, title: "7GB짜리 AI가 수능 399점 받은 이유", series: "이게 된다고?" },
              { rank: 4, title: "프롬프트 한 줄로 앱을 만들었다고?", series: "써먹는 AI" },
              { rank: 3, title: "Anthropic 상장 하루 만에 증시가 휘청인 이유", series: "IT 드라마" },
              { rank: 2, title: "AI가 고객 돈을 잘못 보냈다", series: "AI 사고일지" },
              { rank: 1, title: "구글 검색이 바뀐다", series: "내 일상 IT" },
            ],
          }}
        />
      ))}
      {/* AI 대결 채팅형 쇼츠 (battle.py). defaultProps는 Studio 미리보기용 */}
      <Composition
        id="ChatShort"
        component={ChatShort}
        schema={chatShortSchema}
        calculateMetadata={calculateChatMetadata}
        durationInFrames={240}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={{
          tag: "ITGONY · AI 개멍청 테스트",
          title: ["세상에서 가장", "뜨거운 바다는?"],
          room: "AI 단톡방",
          messages: [
            { who: "me", text: "세상에서 가장 뜨거운 바다는? 정답만 짧게 답해 줘.", from: 40 },
            { who: "Claude", text: "용암이 흐르는 바다", from: 80, typeFrames: 20, meta: "Sonnet · 1.8초", stamp: "wrong" as const },
            { who: "Gemini", text: "열바다", from: 140, typeFrames: 10, meta: "gemini-3.1-flash-lite · 0.7초", stamp: "right" as const },
          ],
          reactions: [
            { text: "(??????)", from: 116, color: "#FF4D4D" },
            { text: "(오… 맞힘)", from: 166, color: "#3DDC84" },
          ],
          captions: [{ text: "AI 두 개한테", from: 0, to: 40, emphasis: false }],
          verdict: { text: "Gemini 승!\n정답: 열바다", from: 200 },
          sfx: [],
          durationInFrames: 240,
        }}
      />
      {/* 데이터 레이스 차트 쇼츠 (ranking.py). defaultProps는 Studio 미리보기용 샘플 */}
      <Composition
        id="RaceShort"
        component={RaceShort}
        schema={raceShortSchema}
        calculateMetadata={calculateRaceMetadata}
        durationInFrames={180}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={{
          tag: "ITGONY · 데이터로 보는 IT",
          title: ["샘플 데이터", "순위 변화"],
          source: "샘플",
          unit: "%",
          top: 3,
          periods: ["2020.01", "2020.02", "2020.03"],
          items: [
            { name: "A", label: "A", color: "#4C8DFF", values: [60, 40, 20] },
            { name: "B", label: "B", color: "#3DDC84", values: [30, 45, 60] },
            { name: "C", label: "C", color: "#FFB020", values: [10, 15, 20] },
          ],
          keyframes: [{ frame: 20, t: 0 }, { frame: 150, t: 2 }],
          holds: [],
          focus: [],
          captions: [{ text: "샘플 자막", from: 0, to: 60 }],
          sfx: [],
          durationInFrames: 180,
        }}
      />
      <Still id="ProfilePaper" component={Profile} width={800} height={800} defaultProps={{ variant: "paper" as const }} />
      <Still id="ProfileInk" component={Profile} width={800} height={800} defaultProps={{ variant: "ink" as const }} />
      <Still id="Banner" component={Banner} width={2560} height={1440} />
      <Still id="Watermark" component={Watermark} width={150} height={150} />
    </>
  );
};
