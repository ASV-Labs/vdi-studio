import React from 'react';
import {AbsoluteFill, Audio, Easing, Img, OffthreadVideo, Sequence, interpolate, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import {loadFont} from '@remotion/fonts';
import tl from './timeline.json';

// All timing and words come from src/timeline.json, which scripts/build.py makes from edit-spec.json.
// Change edit-spec.json for what is said and when. Change this file for how it looks.
const B = {bg: '#0b0d14', bg2: '#1a2140', text: '#F4F8FF', muted: '#AEB6C8', accent: '#FF6B3D', font_family: 'Barlow Semi Condensed',
  font_file: 'imported/fonts/barlow-semi-condensed-latin-700-normal.woff2', ...(tl.brand as Record<string, string>)};
loadFont({family: B.font_family, url: staticFile(B.font_file), weight: '700'});
const FONT = `"${B.font_family}", sans-serif`;
const FADE = 0.35; // seconds: text fades in and out; pictures cut hard (VDI reads long fades as flash shots)

type Scene = {id: string; kind: string; start: number; end: number; text?: string; sub?: string; anim?: string; underline?: boolean;
  size?: number; heading?: string; items?: string[]; name?: string; role?: string; src?: string; fit?: string; zoom?: number[];
  caption?: string; line1?: string; line2?: string};

// Layout: every word stays inside the platforms' shared safe box (VDI house zone: top 8 %, bottom 20 %, left 4 %, right 12 %),
// and no text is drawn under 30 px (VDI fails text under ~28 px on a phone).
const useBox = () => {
  const {width: W, height: H} = useVideoConfig();
  const u = Math.min(W, H) / 1080; // 1 at 1080p, any aspect
  const vertical = H > W;
  const box = vertical ? {left: W * 0.04, top: H * 0.08, width: W * 0.84, height: H * 0.72}
    : {left: W * 0.08, top: H * 0.1, width: W * 0.8, height: H * 0.75};
  return {W, H, u, vertical, box, px: (n: number) => Math.max(30, Math.round(n * u))};
};

const useFade = (frames: number) => {
  const f = useCurrentFrame();
  const {fps} = useVideoConfig();
  const d = Math.round(FADE * fps);
  return {f, fps, o: interpolate(f, [0, d, frames - d, frames], [0, 1, 1, 0], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'})};
};

const Background: React.FC = () => {
  const f = useCurrentFrame();
  const {fps} = useVideoConfig();
  const bg = tl.background as {kind: string; src?: string; dim?: number};
  if (bg.kind === 'image' || bg.kind === 'video') {
    const style: React.CSSProperties = {width: '100%', height: '100%', objectFit: 'cover'};
    return (
      <AbsoluteFill>
        {bg.kind === 'image' ? <Img src={staticFile(bg.src!)} style={style} /> : <OffthreadVideo src={staticFile(bg.src!)} muted style={style} />}
        <AbsoluteFill style={{backgroundColor: `rgba(0,0,0,${bg.dim ?? 0.45})`}} />
      </AbsoluteFill>
    );
  }
  // Two soft lights drifting over a vertical gradient: the frame is never static, and no half of it is flat black
  // (VDI G-BLACK fails a near-black, uniform half frame).
  const t = f / fps;
  const a = 30 + 20 * Math.sin(t * 0.35), b = 70 - 20 * Math.sin(t * 0.27);
  return (
    <AbsoluteFill style={{background: [
      `radial-gradient(70% 55% at ${a}% 22%, ${B.bg2}ee 0%, transparent 70%)`,
      `radial-gradient(60% 50% at ${b}% 88%, ${B.accent}30 0%, transparent 70%)`,
      `linear-gradient(180deg, ${B.bg} 0%, ${B.bg2} 100%)`].join(', ')}} />
  );
};

const Title: React.FC<{s: Scene; frames: number}> = ({s, frames}) => {
  const {o, f, fps} = useFade(frames);
  const {box, px} = useBox();
  const rise = s.anim === 'rise' ? interpolate(f, [0, 0.6 * fps], [24, 0], {extrapolateRight: 'clamp', easing: Easing.out(Easing.cubic)}) : 0;
  const line = interpolate(f, [0.3 * fps, 0.9 * fps], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: Easing.out(Easing.cubic)});
  return (
    <div style={{position: 'absolute', ...box, display: 'flex', flexDirection: 'column', justifyContent: 'center', alignItems: 'center',
      opacity: s.anim === 'none' ? 1 : o, transform: `translateY(${rise}px)`, textAlign: 'center', fontFamily: FONT, fontWeight: 700}}>
      <div style={{fontSize: px(s.size ?? 104), lineHeight: 1.05, color: B.text, textShadow: '0 4px 14px rgba(0,0,0,0.6)'}}>{s.text}</div>
      {s.underline && <div style={{width: `${60 * line}%`, height: px(6) / 5, minHeight: 5, marginTop: px(28), background: B.accent, borderRadius: 4}} />}
      {s.sub && <div style={{fontSize: px(52), marginTop: px(24), color: B.muted}}>{s.sub}</div>}
    </div>
  );
};

const Bullets: React.FC<{s: Scene; frames: number}> = ({s, frames}) => {
  const {o, f, fps} = useFade(frames);
  const {box, px} = useBox();
  const items = s.items ?? [];
  const step = Math.min(0.6, (frames / fps - 1.2) / Math.max(1, items.length)); // spread reveals over the scene
  return (
    <div style={{position: 'absolute', ...box, display: 'flex', flexDirection: 'column', justifyContent: 'center', opacity: o, fontFamily: FONT, fontWeight: 700}}>
      {s.heading && <div style={{fontSize: px(84), color: B.text, marginBottom: px(36), lineHeight: 1.05}}>{s.heading}</div>}
      {items.map((it, i) => {
        const t0 = (0.4 + i * step) * fps;
        const io = interpolate(f, [t0, t0 + 0.3 * fps], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
        return (
          <div key={i} style={{display: 'flex', alignItems: 'center', gap: px(24), fontSize: px(60), color: B.text, opacity: io,
            transform: `translateX(${(1 - io) * -20}px)`, marginBottom: px(20), lineHeight: 1.1}}>
            <div style={{width: px(18), height: px(18), minWidth: 14, minHeight: 14, borderRadius: 4, background: B.accent}} />
            <div>{it}</div>
          </div>
        );
      })}
    </div>
  );
};

const LowerThird: React.FC<{s: Scene; frames: number}> = ({s, frames}) => {
  const {o} = useFade(frames);
  const {box, px} = useBox();
  return (
    <div style={{position: 'absolute', left: box.left, top: box.top + box.height - px(220), opacity: o, transform: `translateX(${(1 - o) * -30}px)`,
      borderLeft: `${px(10) / 1.5}px solid ${B.accent}`, padding: `${px(14)}px ${px(30)}px`, background: 'rgba(11,13,20,0.78)', borderRadius: 8,
      fontFamily: FONT, fontWeight: 700, maxWidth: box.width}}>
      <div style={{fontSize: px(72), color: B.text, lineHeight: 1.05}}>{s.name}</div>
      <div style={{fontSize: px(44), color: B.muted, lineHeight: 1.2}}>{s.role}</div>
    </div>
  );
};

const Media: React.FC<{s: Scene; frames: number}> = ({s, frames}) => {
  const f = useCurrentFrame();
  const {box, px} = useBox();
  const [z0, z1] = s.zoom ?? [1, 1.06]; // slow push-in
  const z = interpolate(f, [0, frames], [z0, z1]);
  const contain = s.fit === 'contain';
  const style: React.CSSProperties = {width: '100%', height: '100%', objectFit: contain ? 'contain' : 'cover', transform: `scale(${z})`};
  const video = /\.(mp4|mov|webm|m4v)$/i.test(s.src!);
  const el = video ? <OffthreadVideo src={staticFile(s.src!)} muted style={style} /> : <Img src={staticFile(s.src!)} style={style} />;
  // cover: full bleed. contain: the whole picture inside the safe box, above the caption band, so the caption never sits on it.
  const area = {left: box.left, top: box.top, width: box.width, height: box.height - (s.caption ? px(160) : 0)};
  return (
    <AbsoluteFill style={{backgroundColor: contain ? 'transparent' : B.bg, overflow: 'hidden'}}>
      {contain ? <div style={{position: 'absolute', ...area}}>{el}</div> : el}
      {s.caption && (
        <div style={{position: 'absolute', left: box.left, width: box.width, top: box.top + box.height - px(130), textAlign: 'center', fontFamily: FONT,
          fontWeight: 700, fontSize: px(64), color: 'white', textShadow: '0 4px 10px rgba(0,0,0,0.85), 0 0 3px rgba(0,0,0,0.9)'}}>{s.caption}</div>
      )}
    </AbsoluteFill>
  );
};

const End: React.FC<{s: Scene; frames: number}> = ({s, frames}) => {
  const {f, fps} = useFade(frames);
  const {box, px} = useBox();
  const o = interpolate(f, [0, 0.35 * fps], [0, 1], {extrapolateRight: 'clamp'}); // holds to the last frame, no fade out
  return (
    <div style={{position: 'absolute', ...box, display: 'flex', flexDirection: 'column', justifyContent: 'center', alignItems: 'center', opacity: o,
      textAlign: 'center', fontFamily: FONT, fontWeight: 700}}>
      <div style={{fontSize: px(96), color: B.text, lineHeight: 1.05}}>{s.line1}</div>
      {s.line2 && <div style={{fontSize: px(56), color: B.accent, marginTop: px(22)}}>{s.line2}</div>}
    </div>
  );
};

const KIND: Record<string, React.FC<{s: Scene; frames: number}>> = {title: Title, bullets: Bullets, 'lower-third': LowerThird, media: Media, end: End};

export const Main: React.FC<{format: string}> = () => {
  const {fps} = useVideoConfig();
  return (
    <AbsoluteFill style={{backgroundColor: B.bg, overflow: 'hidden'}}>
      <Background />
      {(tl.scenes as Scene[]).map((s) => {
        const from = Math.round(s.start * fps), frames = Math.round(s.end * fps) - from;
        const C = KIND[s.kind];
        return (
          <Sequence key={s.id} from={from} durationInFrames={frames} layout="none">
            <C s={s} frames={frames} />
          </Sequence>
        );
      })}
      <Audio src={staticFile(tl.audio_file)} />
    </AbsoluteFill>
  );
};
