import { Audio } from "@remotion/media";
import { z } from "zod";
import {
  AbsoluteFill,
  Easing,
  interpolate,
  Sequence,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
  type CalculateMetadataFunction,
} from "remotion";
import { fontFamily } from "../theme";

// "AI 솔직히 개멍청" 채팅형 쇼츠 (battle.py). 11/28·12/02 레퍼런스(타임리스 GPT 대결, 코딩애플, 저세상개발자, 테크몽):
// 검은 바탕 + 위에 큰 두 줄 질문 제목 고정 + 가운데 실제 채팅 화면 + 괄호 반응 자막·효과음 + 아래 작은 자막 상자.
// 채팅 내용은 두 AI가 실제로 한 답 그대로다 (battle.py가 넘긴다).

const BG = "#0B0B0F";
const PANEL = "#17181D";
const ME = "#FEE500";
const COLORS: Record<string, string> = { Claude: "#D97757", Gemini: "#4C8DFF" };

const messageSchema = z.object({
  who: z.string(), // "me" | "Claude" | "Gemini"
  text: z.string(),
  from: z.number().int(), // 말풍선이 나타나는 프레임
  typeFrames: z.number().int().optional(), // 타자 치듯 써지는 길이 (AI 답)
  meta: z.string().optional(), // 이름 옆 작은 글씨 (모델·걸린 시간)
  stamp: z.enum(["right", "wrong"]).optional(), // 정답 채점 도장
});

const reactionSchema = z.object({ text: z.string(), from: z.number().int(), color: z.string().optional() });
const chunkSchema = z.object({ text: z.string(), from: z.number().int(), to: z.number().int(), emphasis: z.boolean() });
const sfxSchema = z.object({ src: z.string(), from: z.number().int(), volume: z.number() });

export const chatShortSchema = z.object({
  tag: z.string(), // 맨 위 작은 글씨 (ITGONY · AI 개멍청 테스트)
  title: z.array(z.string()).max(2), // 큰 제목 두 줄 (둘째 줄 강조색)
  room: z.string(), // 채팅방 이름
  messages: z.array(messageSchema),
  reactions: z.array(reactionSchema),
  captions: z.array(chunkSchema),
  verdict: z.object({ text: z.string(), from: z.number().int() }).nullable(),
  audio: z.string().optional(),
  sfx: z.array(sfxSchema),
  durationInFrames: z.number().int().positive(),
});

export type ChatShortProps = z.infer<typeof chatShortSchema>;

export const calculateChatMetadata: CalculateMetadataFunction<ChatShortProps> = ({ props }) => ({
  durationInFrames: props.durationInFrames,
});

const Title: React.FC<{ tag: string; title: string[] }> = ({ tag, title }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const slam = spring({ frame, fps, config: { damping: 13, stiffness: 190 } });

  return (
    <div style={{ position: "absolute", top: 96, left: 50, right: 50, textAlign: "center", fontFamily }}>
      <div style={{ fontSize: 30, fontWeight: 800, letterSpacing: 4, color: "#8C8F99" }}>{tag}</div>
      <div style={{ marginTop: 22, scale: String(interpolate(slam, [0, 1], [1.25, 1])), opacity: interpolate(slam, [0, 0.4], [0, 1], { extrapolateRight: "clamp" }) }}>
        {title.map((line, index) => (
          <div
            key={index}
            style={{
              fontSize: 96,
              fontWeight: 900,
              lineHeight: 1.12,
              letterSpacing: -2,
              color: index === 1 ? "#FFE14D" : "#FFFFFF",
              wordBreak: "keep-all",
              textShadow: "0 6px 0 rgba(0,0,0,0.5)",
            }}
          >
            {line}
          </div>
        ))}
      </div>
    </div>
  );
};

const Avatar: React.FC<{ who: string }> = ({ who }) => (
  <div
    style={{
      width: 76,
      height: 76,
      borderRadius: 26,
      flexShrink: 0,
      background: COLORS[who] ?? "#555",
      display: "flex",
      alignItems: "center",
      justifyContent: "center",
      fontFamily,
      fontWeight: 900,
      fontSize: 40,
      color: "#FFFFFF",
    }}
  >
    {who.slice(0, 1)}
  </div>
);

const Stamp: React.FC<{ kind: "right" | "wrong"; at: number }> = ({ kind, at }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const hit = spring({ frame: frame - at, fps, config: { damping: 9, stiffness: 260 } });

  if (frame < at) {
    return null;
  }

  return (
    <div
      style={{
        position: "absolute",
        // 말풍선 오른쪽 바깥에 붙여서 답 글자를 가리지 않는다
        left: "calc(100% + 16px)",
        top: "50%",
        translate: "0px -50%",
        whiteSpace: "nowrap",
        padding: "8px 22px",
        border: `6px solid ${kind === "right" ? "#3DDC84" : "#FF4D4D"}`,
        borderRadius: 16,
        color: kind === "right" ? "#3DDC84" : "#FF4D4D",
        fontFamily,
        fontWeight: 900,
        fontSize: 46,
        background: "rgba(11,11,15,0.85)",
        rotate: "-10deg",
        scale: String(interpolate(hit, [0, 1], [2.2, 1])),
        opacity: interpolate(hit, [0, 0.3], [0, 1], { extrapolateRight: "clamp" }),
      }}
    >
      {kind === "right" ? "딩동댕" : "땡!"}
    </div>
  );
};

const Bubble: React.FC<{ message: z.infer<typeof messageSchema> }> = ({ message }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const local = frame - message.from;
  const pop = spring({ frame: local, fps, config: { damping: 15, stiffness: 220 } });
  const typeFrames = message.typeFrames ?? 0;
  // AI 답은 "입력 중…" 점 3개가 잠깐 보였다가 타자 치듯 써진다
  const thinking = message.who !== "me" && typeFrames > 0 && local < 10;
  const typed = typeFrames > 0
    ? Math.round(interpolate(local, [10, 10 + typeFrames], [0, message.text.length], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }))
    : message.text.length;
  const me = message.who === "me";
  const body = thinking ? "• • •" : message.text.slice(0, typed);
  const size = message.text.length > 40 ? 52 : message.text.length > 24 ? 60 : 70;
  // 다 써지면 말풍선이 한 번 톡 커졌다 돌아온다 (펀치라인 강조)
  const doneAt = 10 + typeFrames;
  const punch = message.who !== "me" && typeFrames > 0
    ? interpolate(local, [doneAt, doneAt + 5, doneAt + 12], [1, 1.09, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" })
    : 1;

  return (
    <div
      style={{
        display: "flex",
        flexDirection: me ? "row-reverse" : "row",
        alignItems: "flex-start",
        gap: 18,
        opacity: pop,
        translate: `0px ${interpolate(pop, [0, 1], [30, 0])}px`,
        scale: String(punch),
        transformOrigin: me ? "right center" : "left center",
      }}
    >
      {me ? null : <Avatar who={message.who} />}
      <div style={{ display: "flex", flexDirection: "column", alignItems: me ? "flex-end" : "flex-start", maxWidth: message.stamp ? 640 : 820 }}>
        {me ? null : (
          <div style={{ fontFamily, fontSize: 34, fontWeight: 800, color: "#C9CCD6", marginBottom: 8 }}>
            {message.who}
            {message.meta ? <span style={{ fontWeight: 600, color: "#7D8190", marginLeft: 12, fontSize: 24 }}>{message.meta}</span> : null}
          </div>
        )}
        <div
          style={{
            position: "relative",
            padding: "24px 34px",
            borderRadius: 30,
            borderTopLeftRadius: me ? 30 : 8,
            borderTopRightRadius: me ? 8 : 30,
            background: me ? ME : "#FFFFFF",
            color: "#111111",
            fontFamily,
            fontWeight: 800,
            fontSize: size,
            lineHeight: 1.35,
            wordBreak: "keep-all",
          }}
        >
          {body}
          {message.stamp ? <Stamp kind={message.stamp} at={message.from + 10 + typeFrames + 6} /> : null}
        </div>
      </div>
    </div>
  );
};

const Chat: React.FC<{ room: string; messages: z.infer<typeof messageSchema>[] }> = ({ room, messages }) => {
  const frame = useCurrentFrame();
  const shown = messages.filter((message) => frame >= message.from);

  return (
    <div
      style={{
        position: "absolute",
        top: 420,
        left: 30,
        right: 30,
        height: 1140,
        borderRadius: 40,
        background: PANEL,
        overflow: "hidden",
        boxShadow: "0 30px 80px rgba(0,0,0,0.6)",
      }}
    >
      <div style={{ height: 92, display: "flex", alignItems: "center", justifyContent: "center", gap: 14, borderBottom: "2px solid #23252C", fontFamily, fontWeight: 800, fontSize: 34, color: "#E7E9EF" }}>
        {room}
        <span style={{ color: "#6D7180", fontSize: 28 }}>3</span>
      </div>
      {/* 새 말풍선이 아래에 생기고 위 말풍선은 밀려 올라간다 (실제 채팅처럼) */}
      <div
        style={{
          position: "absolute",
          left: 34,
          right: 34,
          top: 92,
          bottom: 36,
          display: "flex",
          flexDirection: "column",
          justifyContent: "flex-end",
          gap: 34,
          overflow: "hidden",
          // 위로 밀려난 말풍선은 방 이름 아래에서 부드럽게 사라진다
          maskImage: "linear-gradient(to bottom, transparent 0px, black 60px)",
          WebkitMaskImage: "linear-gradient(to bottom, transparent 0px, black 60px)",
        }}
      >
        {shown.map((message, index) => (
          <Bubble key={index} message={message} />
        ))}
      </div>
    </div>
  );
};

const Reaction: React.FC<{ text: string; from: number; color?: string; index: number }> = ({ text, from, color, index }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const local = frame - from;
  const pop = spring({ frame: local, fps, config: { damping: 8, stiffness: 240 } });
  const fade = interpolate(local, [40, 52], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });

  if (local < 0 || local > 52) {
    return null;
  }

  return (
    <div
      style={{
        position: "absolute",
        top: 420 + (index % 2) * 40,
        left: index % 2 ? undefined : 70,
        right: index % 2 ? 70 : undefined,
        rotate: index % 2 ? "6deg" : "-6deg",
        fontFamily,
        fontWeight: 900,
        fontSize: 80,
        color: color ?? "#FFE14D",
        textShadow: "0 0 18px rgba(0,0,0,0.9), 0 4px 0 #000",
        scale: String(interpolate(pop, [0, 1], [0.4, 1])),
        opacity: fade,
      }}
    >
      {text}
    </div>
  );
};

const Caption: React.FC<{ chunks: z.infer<typeof chunkSchema>[] }> = ({ chunks }) => {
  const frame = useCurrentFrame();
  const chunk = chunks.find((item) => frame >= item.from && frame < item.to);

  if (!chunk) {
    return null;
  }

  return (
    <div style={{ position: "absolute", top: 1600, left: 0, right: 0, display: "flex", justifyContent: "center" }}>
      <div
        style={{
          padding: "16px 34px",
          borderRadius: 18,
          background: "rgba(255,255,255,0.10)",
          fontFamily,
          fontWeight: 900,
          fontSize: 50,
          color: chunk.emphasis ? "#FFE14D" : "#FFFFFF",
          maxWidth: 940,
          textAlign: "center",
          wordBreak: "keep-all",
        }}
      >
        {chunk.text}
      </div>
    </div>
  );
};

const Verdict: React.FC<{ text: string; from: number }> = ({ text, from }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const hit = spring({ frame: frame - from, fps, config: { damping: 10, stiffness: 200 } });

  if (frame < from) {
    return null;
  }

  return (
    <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", background: `rgba(0,0,0,${0.55 * Math.min(hit, 1)})` }}>
      <div
        style={{
          marginTop: 120,
          padding: "30px 54px",
          borderRadius: 28,
          background: "#FFE14D",
          color: "#111111",
          fontFamily,
          fontWeight: 900,
          fontSize: 78,
          lineHeight: 1.2,
          textAlign: "center",
          whiteSpace: "pre-line",
          rotate: "-3deg",
          scale: String(interpolate(hit, [0, 1], [1.8, 1], { easing: Easing.out(Easing.cubic) })),
          opacity: interpolate(hit, [0, 0.3], [0, 1], { extrapolateRight: "clamp" }),
          boxShadow: "0 20px 0 rgba(0,0,0,0.5)",
        }}
      >
        {text}
      </div>
    </AbsoluteFill>
  );
};

export const ChatShort: React.FC<ChatShortProps> = ({ tag, title, room, messages, reactions, captions, verdict, audio, sfx }) => {
  const frame = useCurrentFrame();
  // 틀렸을 때 화면이 살짝 흔들린다
  const shakeAt = reactions.filter((reaction) => reaction.color === "#FF4D4D").map((reaction) => reaction.from);
  const shake = shakeAt.reduce((sum, at) => {
    const local = frame - at;
    return local >= 0 && local < 12 ? sum + Math.sin(local * 2.4) * (12 - local) * 2.6 : sum;
  }, 0);

  return (
    <AbsoluteFill style={{ backgroundColor: BG }}>
      {audio ? <Audio src={staticFile(audio)} /> : null}
      {sfx.map((effect, index) => (
        <Sequence key={index} from={effect.from}>
          <Audio src={staticFile(effect.src)} volume={effect.volume} />
        </Sequence>
      ))}
      <AbsoluteFill style={{ translate: `${shake}px 0px` }}>
        <Title tag={tag} title={title} />
        <Chat room={room} messages={messages} />
        {reactions.map((reaction, index) => (
          <Reaction key={index} index={index} {...reaction} />
        ))}
        <Caption chunks={captions} />
        {verdict ? <Verdict text={verdict.text} from={verdict.from} /> : null}
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
