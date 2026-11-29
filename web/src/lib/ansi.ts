// ANSI colours in a log line: SGR codes (`ESC[...m`) become styled segments; every other escape sequence (cursor
// moves, OSC titles and links) is dropped. Each line starts unstyled: tools reset their colours per line.

export interface AnsiStyle {
  color?: string | undefined;
  background?: string | undefined;
  bold?: boolean | undefined;
  dim?: boolean | undefined;
  italic?: boolean | undefined;
  underline?: boolean | undefined;
}

export interface AnsiSegment {
  text: string;
  style: AnsiStyle;
}

// The 16 terminal colours, dark enough to read on the paper background (bright ones a step lighter).
const PALETTE = [
  "#2f2e2b",
  "#a33a2a",
  "#4f7a4f",
  "#8a6a12",
  "#33609a",
  "#7f4a8a",
  "#2b7a7a",
  "#6b6760",
  "#57544e",
  "#c0503d",
  "#5f9460",
  "#a8832a",
  "#4a7cc0",
  "#9a62a6",
  "#3a9494",
  "#8c877d",
];

// CSI sequences (SGR and the rest), OSC sequences ended by BEL or ST, and lone two-character escapes.
// eslint-disable-next-line no-control-regex
const ESCAPE = /\x1b\[([0-9;:?]*)([@-~])|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-_]/g;

function cube(n: number): string {
  if (n < 16) return PALETTE[n] ?? "";
  if (n >= 232) {
    const level = 8 + (n - 232) * 10;
    return `rgb(${String(level)}, ${String(level)}, ${String(level)})`;
  }
  const i = n - 16;
  const steps = [0, 95, 135, 175, 215, 255];
  const [r, g, b] = [Math.floor(i / 36), Math.floor(i / 6) % 6, i % 6].map((c) => steps[c] ?? 0);
  return `rgb(${String(r)}, ${String(g)}, ${String(b)})`;
}

/** `38;5;n` or `38;2;r;g;b` from `codes[at]` on: the colour and how many codes it took. */
function extended(codes: number[], at: number): [string | undefined, number] {
  const mode = codes[at + 1];
  if (mode === 5) return [cube(codes[at + 2] ?? 0), 2];
  if (mode === 2) {
    const [r, g, b] = [codes[at + 2], codes[at + 3], codes[at + 4]].map((c) => c ?? 0);
    return [`rgb(${String(r)}, ${String(g)}, ${String(b)})`, 4];
  }
  return [undefined, 0];
}

function basic(style: AnsiStyle, code: number): AnsiStyle {
  if (code === 0) return {};
  if (code === 1) return { ...style, bold: true };
  if (code === 2) return { ...style, dim: true };
  if (code === 3) return { ...style, italic: true };
  if (code === 4) return { ...style, underline: true };
  if (code === 22) return { ...style, bold: false, dim: false };
  if (code === 23) return { ...style, italic: false };
  if (code === 24) return { ...style, underline: false };
  if (code >= 30 && code <= 37) return { ...style, color: PALETTE[code - 30] ?? "" };
  if (code >= 90 && code <= 97) return { ...style, color: PALETTE[code - 82] ?? "" };
  if (code >= 40 && code <= 47) return { ...style, background: PALETTE[code - 40] ?? "" };
  if (code >= 100 && code <= 107) return { ...style, background: PALETTE[code - 92] ?? "" };
  if (code === 39) return { ...style, color: undefined };
  if (code === 49) return { ...style, background: undefined };
  return style;
}

function applySgr(style: AnsiStyle, params: string): AnsiStyle {
  const codes = params === "" ? [0] : params.split(/[;:]/).map((code) => Number(code) || 0);
  let next = style;
  for (let i = 0; i < codes.length; i++) {
    const code = codes[i] ?? 0;
    if (code === 38 || code === 48) {
      const [colour, used] = extended(codes, i);
      if (colour) next = code === 38 ? { ...next, color: colour } : { ...next, background: colour };
      i += used;
    } else {
      next = basic(next, code);
    }
  }
  return next;
}

/** A line's text split where its style changes, escape sequences removed. */
export function parseAnsi(line: string): AnsiSegment[] {
  if (!line.includes("\x1b")) return [{ text: line, style: {} }];
  const segments: AnsiSegment[] = [];
  let style: AnsiStyle = {};
  let last = 0;
  for (const match of line.matchAll(ESCAPE)) {
    if (match.index > last) segments.push({ text: line.slice(last, match.index), style });
    if (match[2] === "m") style = applySgr(style, match[1] ?? "");
    last = match.index + match[0].length;
  }
  if (last < line.length) segments.push({ text: line.slice(last), style });
  return segments;
}

/** The line's text alone, for search. */
export function stripAnsi(line: string): string {
  return line.includes("\x1b") ? line.replace(ESCAPE, "") : line;
}
