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

// 데이터 레이스 차트 쇼츠 (ranking.py). 12/08 레퍼런스: @data-viz(막대 차트), 이스포츠 레코드(기록 순위 레이스),
// Solostack(시리즈마다 고정된 화면). 숫자는 전부 공개 통계 그대로이고, 내레이션이 해당 연도를 말할 때 차트가 그 해에 도착한다.

const BG = "#0D1117";
const GRID = "rgba(255,255,255,0.06)";
const MUTED = "#8B93A4";
const ACCENT = "#3DDC84";
const CHART_TOP = 450;
const CHART_HEIGHT = 820;
const LEFT = 70;
const BAR_MAX = 800;

const itemSchema = z.object({
  name: z.string(),
  label: z.string(), // 화면에 쓰는 이름 (한국어)
  color: z.string(),
  values: z.array(z.number()), // periods와 같은 길이
});

export const raceShortSchema = z.object({
  tag: z.string(),
  title: z.array(z.string()).max(2),
  source: z.string(),
  unit: z.string(),
  top: z.number().int().positive(),
  periods: z.array(z.string()), // 화면에 쓰는 달 ("2009.01")
  items: z.array(itemSchema),
  keyframes: z.array(z.object({ frame: z.number().int(), t: z.number() })), // 프레임 → 달 위치(0 = 첫 달)
  holds: z.array(z.object({ from: z.number().int(), to: z.number().int() })), // 내레이션이 그 달을 말하며 잠깐 멈추는 구간
  focus: z.array(
    z.object({
      name: z.string(),
      from: z.number().int(),
      to: z.number().int(),
    }),
  ),
  captions: z.array(
    z.object({
      text: z.string(),
      from: z.number().int(),
      to: z.number().int(),
    }),
  ),
  audio: z.string().optional(),
  sfx: z.array(
    z.object({ src: z.string(), from: z.number().int(), volume: z.number() }),
  ),
  durationInFrames: z.number().int().positive(),
});

export type RaceShortProps = z.infer<typeof raceShortSchema>;

export const calculateRaceMetadata: CalculateMetadataFunction<
  RaceShortProps
> = ({ props }) => ({
  durationInFrames: props.durationInFrames,
});

const ease = Easing.inOut(Easing.cubic);

// 지금 프레임의 달 위치 t. 키프레임 사이는 부드럽게 가속·감속한다.
const timeAt = (
  frame: number,
  keyframes: RaceShortProps["keyframes"],
): number => {
  if (keyframes.length === 0 || frame <= keyframes[0].frame)
    return keyframes[0]?.t ?? 0;

  for (let i = 1; i < keyframes.length; i++) {
    const a = keyframes[i - 1];
    const b = keyframes[i];
    if (frame <= b.frame) {
      return interpolate(frame, [a.frame, b.frame], [a.t, b.t], {
        easing: ease,
      });
    }
  }
  return keyframes[keyframes.length - 1].t;
};

// 한 달의 순위 (0 = 1위)
const ranksAtYear = (
  items: RaceShortProps["items"],
  index: number,
): Record<string, number> => {
  const order = [...items].sort((a, b) => b.values[index] - a.values[index]);
  return Object.fromEntries(order.map((item, rank) => [item.name, rank]));
};

const Title: React.FC<{ tag: string; title: string[] }> = ({ tag, title }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const slam = spring({ frame, fps, config: { damping: 14, stiffness: 180 } });

  return (
    <div
      style={{
        position: "absolute",
        top: 100,
        left: 60,
        right: 60,
        fontFamily,
      }}
    >
      <div
        style={{
          fontSize: 30,
          fontWeight: 800,
          letterSpacing: 3,
          color: MUTED,
        }}
      >
        {tag}
      </div>
      <div
        style={{
          marginTop: 18,
          opacity: interpolate(slam, [0, 0.5], [0, 1], {
            extrapolateRight: "clamp",
          }),
          translate: `0 ${interpolate(slam, [0, 1], [30, 0])}px`,
        }}
      >
        {title.map((line, index) => (
          <div
            key={index}
            style={{
              fontSize: 84,
              fontWeight: 900,
              lineHeight: 1.15,
              color: index === 1 ? ACCENT : "#FFFFFF",
              letterSpacing: -2,
            }}
          >
            {line}
          </div>
        ))}
      </div>
    </div>
  );
};

const Chart: React.FC<RaceShortProps> = ({
  items,
  periods,
  keyframes,
  holds,
  top,
  unit,
  focus,
}) => {
  const frame = useCurrentFrame();
  const t = timeAt(frame, keyframes);
  const i0 = Math.floor(t);
  const i1 = Math.min(i0 + 1, periods.length - 1);
  // 달마다 쉬지 않고 흐르므로 달 사이 순위 이동은 일정한 속도로 (달마다 가속·감속하면 덜컥거린다)
  const frac = t - i0;
  const ranks0 = ranksAtYear(items, i0);
  const ranks1 = ranksAtYear(items, i1);
  const valueOf = (item: RaceShortProps["items"][number]) =>
    item.values[i0] + (item.values[i1] - item.values[i0]) * (t - i0);
  const maxValue = Math.max(...items.map(valueOf), 1);
  const rowHeight = CHART_HEIGHT / top;
  const focused = focus.find((f) => frame >= f.from && frame <= f.to)?.name;
  const periodIndex = Math.round(t);
  const hold = holds.find((h) => frame >= h.from && frame <= h.to);
  const pulse = hold
    ? interpolate(frame - hold.from, [0, 5, 12], [1, 1.12, 1], { extrapolateRight: "clamp" })
    : 1;

  return (
    <div
      style={{
        position: "absolute",
        top: CHART_TOP,
        left: 0,
        right: 0,
        height: CHART_HEIGHT + 200,
      }}
    >
      {[0.25, 0.5, 0.75, 1].map((ratio) => (
        <div
          key={ratio}
          style={{
            position: "absolute",
            left: LEFT + BAR_MAX * ratio,
            top: 0,
            height: CHART_HEIGHT,
            width: 2,
            background: GRID,
          }}
        />
      ))}
      {items.map((item) => {
        const rank =
          ranks0[item.name] + (ranks1[item.name] - ranks0[item.name]) * frac;
        const value = valueOf(item);
        const visible =
          interpolate(rank, [top - 1, top - 0.2], [1, 0], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
          }) * (value > 0.05 ? 1 : 0);
        const width = Math.max((value / maxValue) * BAR_MAX, 6);
        const dim = focused && focused !== item.name ? 0.55 : 1;
        const glow = focused === item.name;

        return (
          <div
            key={item.name}
            style={{
              position: "absolute",
              left: LEFT,
              top: rank * rowHeight,
              opacity: visible * dim,
              fontFamily,
            }}
          >
            <div
              style={{
                fontSize: 38,
                fontWeight: 800,
                color: glow ? item.color : "#E6E9EF",
                marginBottom: 8,
              }}
            >
              {item.label}
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: 18 }}>
              <div
                style={{
                  width,
                  height: Math.min(rowHeight * 0.42, 64),
                  borderRadius: 10,
                  background: item.color,
                  boxShadow: glow ? `0 0 36px ${item.color}` : "none",
                }}
              />
              <div
                style={{
                  fontFamily,
                  fontSize: 42,
                  fontWeight: 800,
                  color: "#FFFFFF",
                  fontVariantNumeric: "tabular-nums",
                }}
              >
                {value.toFixed(value < 10 ? 1 : 0)}
                {unit}
              </div>
            </div>
          </div>
        );
      })}
      <div
        style={{
          position: "absolute",
          right: 60,
          top: CHART_HEIGHT - 40,
          fontFamily,
          fontSize: 130,
          fontVariantNumeric: "tabular-nums",
          fontWeight: 800,
          color: hold ? ACCENT : "rgba(255,255,255,0.22)",
          letterSpacing: -4,
          scale: String(pulse),
          transformOrigin: "right center",
        }}
      >
        {periods[periodIndex]}
      </div>
    </div>
  );
};

const Caption: React.FC<{ captions: RaceShortProps["captions"] }> = ({
  captions,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const current = captions.find(
    (caption) => frame >= caption.from && frame < caption.to,
  );

  if (!current) return null;

  const pop = spring({
    frame: frame - current.from,
    fps,
    config: { damping: 16, stiffness: 260 },
  });

  return (
    <div
      style={{
        position: "absolute",
        top: 1560,
        left: 60,
        right: 60,
        display: "flex",
        justifyContent: "center",
      }}
    >
      <div
        style={{
          fontFamily,
          fontSize: 58,
          fontWeight: 900,
          color: "#FFFFFF",
          background: "rgba(0,0,0,0.72)",
          border: "2px solid rgba(255,255,255,0.12)",
          borderRadius: 18,
          padding: "14px 30px",
          textAlign: "center",
          scale: String(interpolate(pop, [0, 1], [0.92, 1])),
        }}
      >
        {current.text}
      </div>
    </div>
  );
};

export const RaceShort: React.FC<RaceShortProps> = (props) => {
  return (
    <AbsoluteFill style={{ background: BG }}>
      <Title tag={props.tag} title={props.title} />
      <Chart {...props} />
      <Caption captions={props.captions} />
      <div
        style={{
          position: "absolute",
          bottom: 70,
          left: 60,
          right: 60,
          fontFamily,
          fontSize: 26,
          color: MUTED,
          textAlign: "center",
        }}
      >
        {props.source}
      </div>
      {props.audio ? <Audio src={staticFile(props.audio)} /> : null}
      {props.sfx.map((effect, index) => (
        <Sequence key={index} from={effect.from}>
          <Audio src={staticFile(effect.src)} volume={effect.volume} />
        </Sequence>
      ))}
    </AbsoluteFill>
  );
};
