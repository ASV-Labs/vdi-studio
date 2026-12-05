import React from 'react';
import {AbsoluteFill, Audio, Img, OffthreadVideo, Sequence, interpolate, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import {loadFont} from '@remotion/fonts';
import tl from './timeline.json';

// All timing comes from src/timeline.json, which scripts/build.py makes from edit-spec.json.
// Edit the spec for cuts, words, screens and cards. Edit this file for look and layout.
// Two layouts from one timeline: vertical (9x16, 4x5) and horizontal (16x9, 1x1).
const FONT = 'Barlow Semi Condensed';
loadFont({family: FONT, url: staticFile('imported/fonts/barlow-semi-condensed-latin-700-normal.woff2'), weight: '700'});
const MONO = 'JetBrains Mono';
loadFont({family: MONO, url: staticFile('imported/fonts/JetBrainsMono-Medium.ttf'), weight: '500'});

const style = tl.caption_style as {max_words?: number; font_px: number; center_x: number; top_y: number; split_top_y: number; accent: string};
const BG = (tl.brand as {bg?: string}).bg ?? '#0b0d14';
const ACCENT = style.accent ?? '#FF6B3D';
type Layout = {screen_left: number; screen_width: number; screen_top: number; split_top: number; terminal_font_px?: number; split_zoom?: number; split_crop_y?: number};
const LV: Layout = {screen_left: 60, screen_width: 860, screen_top: 170, split_top: 1000, terminal_font_px: 40, split_zoom: 1.5, split_crop_y: 0.12,
  ...(tl.layout as Partial<Layout>)};

// Where things go, for the frame being rendered. Vertical numbers are tuned on 1080x1920 (test 03, VDI-clean);
// horizontal keeps every word inside the house safe zone (top 8 %, bottom 20 %, left 4 %, right 12 %).
const useGeo = () => {
  const {width: W, height: H, fps} = useVideoConfig();
  const vertical = H > W;
  if (vertical) {
    const k = W / 1080;
    return {W, H, fps, vertical, split: {x: 0, y: LV.split_top * k, w: W, h: H - LV.split_top * k},
      screen: {left: LV.screen_left * k, top: LV.screen_top * k, width: LV.screen_width * k, bottom: (LV.split_top - 40) * k},
      cap: {size: style.font_px * k, width: 860 * k}};
  }
  const col = Math.round(W * 0.6);
  return {W, H, fps, vertical, split: {x: col, y: 0, w: W - col, h: H},
    screen: {left: W * 0.045, top: H * 0.09, width: col - W * 0.075, bottom: H * 0.66},
    cap: {size: style.font_px * 0.82 * (H / 1080), width: Math.min(W * 0.8, 1400)}};
};
const f = (s: number, fps: number) => Math.round(s * fps);

// The speaker. Full frame: fill and centre on the face. Split: the same take in the split box, tighter on the face.
const Face: React.FC<{srcIn: number; split?: boolean; bright?: number[]; frames?: number}> = ({srcIn, split, bright, frames = 1}) => {
  const g = useGeo();
  const fr = useCurrentFrame();
  // Exposure ramp from build.py: both sides of every jump cut meet at the same face brightness.
  const b = bright ? interpolate(fr, [0, Math.max(1, frames - 1)], bright, {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'}) : 1;
  const {w: tw, h: th, face_center_x: fx} = tl.take;
  const box = split ? g.split : {x: 0, y: 0, w: g.W, h: g.H};
  const zoom = split ? (g.vertical ? LV.split_zoom! : 1.15) : 1;
  const s = Math.max(box.w / tw, box.h / th) * zoom;
  const w = tw * s, h = th * s;
  const left = Math.min(0, Math.max(box.w - w, box.w / 2 - fx * w));
  // split_crop_y: how much of the overflow is cut from the top (0 = keep the top). Low keeps headroom above the
  // face, where the split caption sits; S-CAPTION-FACE in the gate fails the render if a caption lands on the face.
  const top = h > box.h ? -(h - box.h) * (split && g.vertical ? LV.split_crop_y! : 0.3) : 0;
  return (
    <div style={{position: 'absolute', left: box.x, top: box.y, width: box.w, height: box.h, overflow: 'hidden'}}>
      <OffthreadVideo src={staticFile(tl.take.file)} muted trimBefore={f(srcIn, g.fps)}
        style={{position: 'absolute', width: w, height: h, left, top, maxWidth: 'none', filter: b !== 1 ? `brightness(${b.toFixed(4)})` : undefined}} />
    </div>
  );
};

type Screen = {id?: string; kind: string; file?: string; w?: number; h?: number; focus?: number[]; from?: number; lines?: string[]; type_on?: boolean};

// Image or video screens: punch in on the focus box (in the file's pixels) and fit it to the screen area,
// so nothing is drawn smaller than it needs to be on a phone.
const MediaScreen: React.FC<{s: Screen}> = ({s}) => {
  const g = useGeo();
  const [fx, fy, fw, fh] = s.focus ?? [0, 0, s.w!, s.h!];
  const room = g.screen.bottom - g.screen.top;
  const k = Math.min(g.screen.width / fw, room / fh);
  const bw = fw * k, bh = fh * k;
  const left = g.screen.left + (g.screen.width - bw) / 2, top = g.screen.top + (room - bh) / 2;
  const media: React.CSSProperties = {position: 'absolute', left: -fx * k, top: -fy * k, width: s.w! * k, height: s.h! * k, maxWidth: 'none'};
  return (
    <div style={{position: 'absolute', left, top, width: bw, height: bh, overflow: 'hidden', borderRadius: 18, boxShadow: '0 0 0 2px rgba(255,255,255,0.08)'}}>
      {s.kind === 'video'
        ? <OffthreadVideo src={staticFile(s.file!)} muted trimBefore={f(s.from ?? 0, g.fps)} style={media} />
        : <Img src={staticFile(s.file!)} style={media} />}
    </div>
  );
};

// Terminal screens are typeset, not screenshotted: every character stays readable (40 px mono measures ~30 px).
const Terminal: React.FC<{s: Screen; dur: number}> = ({s, dur}) => {
  const fr = useCurrentFrame();
  const g = useGeo();
  const size = LV.terminal_font_px! * (g.vertical ? g.W / 1080 : g.H / 1080), lh = 1.42;
  const lines = s.lines!;
  const total = lines.join('\n').length;
  const first = lines[0].length + 1; // the prompt line is already there; the rest types on
  // Typing ends early enough that the finished text holds >= 1.8 s (the release gate reads it for >= 1.6 s), and the
  // cursor goes when it ends: OCR reads a trailing cursor as part of the line.
  const typeEnd = Math.max(10, Math.min(4 + 70, dur - Math.ceil(1.8 * g.fps)));
  const shown = s.type_on ? Math.floor(interpolate(fr, [Math.min(4, typeEnd - 6), typeEnd], [first, total], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'})) : total;
  let left = shown;
  const h = lines.length * size * lh + 64;
  const top = g.screen.top + (g.screen.bottom - g.screen.top - h) / 2;
  return (
    <div style={{position: 'absolute', left: g.screen.left, top, width: g.screen.width, height: h, borderRadius: 18, background: '#1b2030',
      boxShadow: '0 0 0 2px rgba(255,255,255,0.08)', padding: '32px 30px', boxSizing: 'border-box', fontFamily: MONO, fontWeight: 500,
      fontSize: size, lineHeight: lh, color: '#d6d9e2', whiteSpace: 'pre', overflow: 'hidden'}}>
      {lines.map((ln, i) => {
        const vis = ln.slice(0, Math.max(0, left)); left -= ln.length + 1;
        const color = ln.startsWith('FAIL') ? '#ff7a59' : ln.startsWith('PASS') ? '#7ee0a1' : i === 0 ? '#9fb4ff' : '#d6d9e2';
        return <div key={i} style={{color}}>{vis}{s.type_on && shown < total && left < 0 && left > -ln.length - 2 ? '▍' : ''}</div>;
      })}
    </div>
  );
};

// Hard cut in and out: a fade reads as a run of flash frames to VDI's shot-length check.
const ScreenPanel: React.FC<{s: Screen; dur: number}> = ({s, dur}) => {
  const g = useGeo();
  const panel = g.vertical ? {left: 0, top: 0, width: g.W, height: g.split.y} : {left: 0, top: 0, width: g.split.x, height: g.H};
  return (
    <div style={{position: 'absolute', ...panel, backgroundColor: BG}}>
      {s.kind === 'terminal' ? <Terminal s={s} dur={dur} /> : <MediaScreen s={s} />}
    </div>
  );
};

type Cap = {start: number; end: number; words: {text: string; t: number}[]};
const Caption: React.FC<{c: Cap; split: boolean}> = ({c, split}) => {
  const fr = useCurrentFrame();
  const g = useGeo();
  const now = c.start + fr / g.fps;
  let active = 0;
  c.words.forEach((w, i) => { if (now >= w.t - 0.03) active = i; });
  const cx = g.vertical ? style.center_x * g.W : split ? g.split.x / 2 : g.W / 2;
  const width = g.vertical ? g.cap.width : split ? g.split.x * 0.9 : g.cap.width;
  // Full frame: never above the chin. build.py measures where the face ends in the take (face_bottom, 90th percentile
  // of the detector's boxes); captions go below it, but never into the bottom 20 % (platform UI). If they can't fit,
  // the gate's S-CAPTION-FACE says so and the fix is framing (or a split layout), not a smaller margin.
  const capH = g.cap.size * 1.15;
  const fb = (tl.take as {face_bottom?: number | null}).face_bottom;
  const sc = Math.max(g.W / tl.take.w, g.H / tl.take.h), th = tl.take.h * sc;  // same fill as <Face> full frame
  const fbPx = fb ? fb * th - (th > g.H ? (th - g.H) * 0.3 : 0) : 0;
  const below = (base: number) => fb ? Math.min(Math.max(base, fbPx + 0.03 * g.H), g.H * 0.8 - capH) : base;
  const top = g.vertical ? (split ? style.split_top_y * g.H : below(style.top_y * g.H)) : split ? g.H * 0.7 : below(g.H * 0.7);
  return (
    <div style={{position: 'absolute', top, left: cx - width / 2, width, textAlign: 'center', fontFamily: FONT, fontWeight: 700,
      fontSize: g.cap.size, lineHeight: 1.08, color: 'white', textShadow: '0 4px 10px rgba(0,0,0,0.85), 0 0 3px rgba(0,0,0,0.9)'}}>
      {c.words.map((w, i) => (
        <span key={i} style={{color: i === active ? ACCENT : 'white'}}>{w.text}{i < c.words.length - 1 ? ' ' : ''}</span>
      ))}
    </div>
  );
};

const NameCard: React.FC = () => {
  const fr = useCurrentFrame();
  const g = useGeo();
  const k = g.vertical ? g.W / 1080 : g.H / 1080;
  const o = interpolate(fr, [0, 8], [0, 1], {extrapolateRight: 'clamp'});
  const card = tl.name_card!;
  return (
    <div style={{position: 'absolute', left: g.vertical ? 70 * k : g.W * 0.05, top: g.vertical ? 200 * k : g.H * 0.1, opacity: o,
      transform: `translateX(${(1 - o) * -30}px)`, borderLeft: `${6 * k}px solid ${ACCENT}`, padding: `${10 * k}px ${22 * k}px`,
      background: 'rgba(11,13,20,0.78)', borderRadius: 6, fontFamily: FONT}}>
      <div style={{fontSize: 54 * k, fontWeight: 700, color: 'white'}}>{card.name}</div>
      <div style={{fontSize: 38 * k, fontWeight: 700, color: '#c9ccd6'}}>{card.role}</div>
    </div>
  );
};

const EndCard: React.FC = () => {
  const fr = useCurrentFrame();
  const g = useGeo();
  const k = g.vertical ? g.W / 1080 : g.H / 1080;
  const o = interpolate(fr, [0, 8], [0, 1], {extrapolateRight: 'clamp'});
  const card = tl.end_card!;
  const pos = g.vertical ? {left: 70 * k, right: 160 * k, top: 200 * k} : {left: g.W * 0.2, right: g.W * 0.2, top: g.H * 0.1};
  return (
    <div style={{position: 'absolute', ...pos, opacity: o, textAlign: 'center', fontFamily: FONT, background: 'rgba(11,13,20,0.82)',
      borderRadius: 16, padding: `${24 * k}px ${20 * k}px`}}>
      <div style={{fontSize: 72 * k, fontWeight: 700, color: 'white'}}>{card.line1}</div>
      {card.line2 && <div style={{fontSize: 44 * k, fontWeight: 700, color: ACCENT}}>{card.line2}</div>}
    </div>
  );
};

const beat = (id: string) => tl.beats.find((b) => b.id === id)!;

export const Main: React.FC<{format: string}> = () => {
  const {fps} = useVideoConfig();
  const F = (s: number) => f(s, fps);
  const nb = tl.name_card ? beat(tl.name_card.beat) : null;
  const eb = tl.end_card ? beat(tl.end_card.beat) : null;
  return (
    <AbsoluteFill style={{backgroundColor: BG, overflow: 'hidden'}}>
      {tl.segments.map((s, i) => (
        <Sequence key={`seg${i}`} from={F(s.out)} durationInFrames={F(s.out + s.dur) - F(s.out)}>
          <Face srcIn={s.src_in} split={!!tl.beats[s.beat].screen} bright={(s as {bright?: number[]}).bright} frames={F(s.out + s.dur) - F(s.out)} />
        </Sequence>
      ))}
      {tl.beats.filter((b) => b.screen).map((b) => (
        <Sequence key={b.id} from={F(b.start)} durationInFrames={F(b.end) - F(b.start)}>
          <ScreenPanel s={b.screen as Screen} dur={F(b.end) - F(b.start)} />
        </Sequence>
      ))}
      {nb && (
        <Sequence from={F(nb.start) + 6} durationInFrames={Math.max(1, F(nb.end) - F(nb.start) - 6)}>
          <NameCard />
        </Sequence>
      )}
      {eb && (
        <Sequence from={F(eb.start)}>
          <EndCard />
        </Sequence>
      )}
      {tl.captions.map((c, i) => (
        <Sequence key={`cap${i}`} from={F(c.start)} durationInFrames={Math.max(1, F(c.end) - F(c.start))}>
          <Caption c={c} split={!!tl.beats.find((b) => c.start + 0.06 >= b.start && c.start + 0.06 < b.end)?.screen} />
        </Sequence>
      ))}
      <Audio src={staticFile('generated/voice.wav')} />
    </AbsoluteFill>
  );
};
