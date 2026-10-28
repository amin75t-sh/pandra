/**
 * Line glyphs drawn for the app by Codex (cx/gpt-6.1-sol, 2026-10-28) on one
 * 24×24 grid: strokes only, colour and width inherited, so every glyph takes
 * the text colour and sits at the same visual weight. Data, not markup — see
 * LineIcon for the renderer. Regenerate with scripts/generate-line-glyphs.py, never by hand.
 */
export type GlyphPart = [tag: 'path' | 'circle' | 'ellipse' | 'rect' | 'line' | 'polyline' | 'polygon', attrs: Record<string, string>]

/** One glyph per subject, keyed by ai/config/subjects.py `subject_en`. */
export const SUBJECT_GLYPHS = {
  math: [["path", {"fill": "none", "d": "M4 7h6M7 4v6M15 7h6"}], ["path", {"fill": "none", "d": "m4.5 14.5 5 5m0-5-5 5M15 15h6M15 19h6"}]],
  calculus: [["path", {"fill": "none", "d": "M10 3.5C7 2 6.5 5 6.2 8L5.2 16C4.9 19 4.5 22 2.5 20.5"}], ["path", {"fill": "none", "d": "M12 18V14C16 14 16.5 8.5 21 8.5V18Z"}]],
  geometry: [["circle", {"fill": "none", "cx": "12", "cy": "12", "r": "9"}], ["path", {"fill": "none", "d": "m12 4 8 14H4Z"}]],
  discrete_math: [["path", {"fill": "none", "d": "m6 6 12 1M5 8l4 10M18 9l-6 9M7 6l11 12"}], ["circle", {"fill": "none", "cx": "5", "cy": "5", "r": "2"}], ["circle", {"fill": "none", "cx": "19", "cy": "7", "r": "2"}], ["circle", {"fill": "none", "cx": "10", "cy": "20", "r": "2"}], ["circle", {"fill": "none", "cx": "20", "cy": "20", "r": "2"}]],
  statistics_probability: [["rect", {"fill": "none", "x": "3", "y": "3", "width": "18", "height": "18", "rx": "4"}], ["circle", {"fill": "none", "cx": "7.5", "cy": "7.5", "r": "1"}], ["circle", {"fill": "none", "cx": "16.5", "cy": "7.5", "r": "1"}], ["circle", {"fill": "none", "cx": "12", "cy": "12", "r": "1"}], ["circle", {"fill": "none", "cx": "7.5", "cy": "16.5", "r": "1"}], ["circle", {"fill": "none", "cx": "16.5", "cy": "16.5", "r": "1"}]],
  math_statistics: [["path", {"fill": "none", "d": "M3 21h18M5 21v-6h3v6M11 21V11h3v10M17 21V8h3v13"}], ["path", {"fill": "none", "d": "m4 11 5-4 5 1 6-5m-5 0h5v5"}]],
  physics: [["path", {"fill": "none", "d": "M5 4v9a7 7 0 0 0 14 0V4h-5v9a2 2 0 0 1-4 0V4Z"}], ["path", {"fill": "none", "d": "M5 8h5M14 8h5"}]],
  chemistry: [["path", {"fill": "none", "d": "M8 3h8M9 3v6l-5.5 9.5A2 2 0 0 0 5.2 21h13.6a2 2 0 0 0 1.7-2.5L15 9V3"}], ["path", {"fill": "none", "d": "M6.5 14h11"}], ["circle", {"fill": "none", "cx": "10", "cy": "17.5", "r": "1"}], ["circle", {"fill": "currentColor", "cx": "13", "cy": "11", "r": "0.75"}]],
  biology: [["path", {"fill": "none", "d": "M5 19C-1 8 9 3 21 3c0 12-5 21-16 16Z"}], ["path", {"fill": "none", "d": "M3 21 17 7M8 16v-6M8 16h6M13 11V7M13 11h4"}]],
  geology: [["path", {"fill": "none", "d": "m3 20 7-16 5 9 3-5 4 12Z"}], ["path", {"fill": "none", "d": "m7 11 3 2 3-3M5 16l5 2 6-2 4 1"}]],
  lab: [["path", {"fill": "none", "d": "m12 3 5 3-4 7-5-3ZM14.5 4.5 16 2M9 12l-1 2"}], ["path", {"fill": "none", "d": "M16 9a6 6 0 0 1-1 12M5 21h15M5 16h8"}]],
  farsi: [["path", {"fill": "none", "d": "M12 9C9 7 6 7 3 8v12c3-1 6-1 9 1 3-2 6-2 9-1v-7M12 9v12"}], ["path", {"fill": "none", "d": "M13 13c-1-5 2-9 8-10 0 6-3 9-8 10Zm-2 2 7-8"}], ["path", {"fill": "none", "d": "M6 12h3M6 16h3"}]],
  literary_sciences: [["path", {"fill": "none", "d": "M6 14H12V16L14 18V21H4V18L6 16Z"}], ["path", {"fill": "none", "d": "M10 15C10 8 14 3 21.5 2.5C21 10 17 14 10 15Z"}], ["path", {"fill": "none", "d": "M9 17L18 6"}]],
  writing: [["path", {"fill": "none", "d": "M12 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-7"}], ["path", {"fill": "none", "d": "m10 14 1-4 8-8 3 3-8 8ZM17 4l3 3"}], ["path", {"fill": "none", "d": "M6 17h8M6 7h3M6 11h2"}]],
  arabic: [["path", {"fill": "none", "d": "M12 6C9 4 5.5 4 2 5.5V19C5.5 17.5 9 17.5 12 20C15 17.5 18.5 17.5 22 19V5.5C18.5 4 15 4 12 6Z"}], ["path", {"fill": "none", "d": "M12 6V20"}], ["path", {"fill": "none", "d": "M19 8.5C16 6.5 14 9.5 18 10.5C13.5 10 14.5 14.5 19 13.5"}]],
  english: [["path", {"fill": "none", "d": "M5 4h14a3 3 0 0 1 3 3v9a3 3 0 0 1-3 3h-9l-5 3v-3a3 3 0 0 1-3-3V7a3 3 0 0 1 3-3Z"}], ["path", {"fill": "none", "d": "m5.5 15 3-7 3 7M7 12h3M15 7v8m0-3a2.5 2.5 0 1 1 0 1"}]],
  religion: [["path", {"fill": "none", "d": "M3 21h18M9 21v-9h12v9M9 12c0-4 6-5 6-8 0 3 6 4 6 8"}], ["path", {"fill": "none", "d": "M3 21V7h3v14M2 7l2.5-4L7 7M13 21v-4a2 2 0 0 1 4 0v4"}]],
  history: [["path", {"fill": "none", "d": "M5 3h14M5 21h14M6 3c0 5 1 6 6 9-5 3-6 4-6 9M18 3c0 5-1 6-6 9 5 3 6 4 6 9"}], ["path", {"fill": "none", "d": "M8 7h8M8 19l4-3 4 3"}]],
  humanities_history: [["path", {"fill": "none", "d": "M6 8H3V6a3 3 0 0 1 6 0v12a3 3 0 0 0 6 0v-2h7v2a3 3 0 0 1-3 3H12M6 3h12a3 3 0 0 1 3 3v10"}], ["path", {"fill": "none", "d": "M12 8h6M12 12h6"}]],
  geography: [["circle", {"fill": "none", "cx": "12", "cy": "12", "r": "9"}], ["ellipse", {"fill": "none", "cx": "12", "cy": "12", "rx": "4", "ry": "9"}], ["path", {"fill": "none", "d": "M3 12h18M5 6.5c4 2 10 2 14 0M5 17.5c4-2 10-2 14 0"}]],
  economics: [["ellipse", {"fill": "none", "cx": "8", "cy": "13", "rx": "5", "ry": "2"}], ["path", {"fill": "none", "d": "M3 13v6c0 2.7 10 2.7 10 0v-6M3 16c0 2.7 10 2.7 10 0"}], ["path", {"fill": "none", "d": "m12 10 8-7m-6 0h6v6M17 14v7M21 11v10"}]],
  sociology: [["circle", {"fill": "none", "cx": "12", "cy": "7", "r": "3"}], ["circle", {"fill": "none", "cx": "5", "cy": "10", "r": "2"}], ["circle", {"fill": "none", "cx": "19", "cy": "10", "r": "2"}], ["path", {"fill": "none", "d": "M7 21v-3a5 5 0 0 1 10 0v3ZM3 20H2v-3a3 3 0 0 1 4-2.8M21 20h1v-3a3 3 0 0 0-4-2.8"}]],
  psychology: [["path", {"fill": "none", "d": "M8 21v-4H5v-5H3l2-4a8 8 0 1 1 14 7l-1 2v4"}], ["path", {"fill": "none", "d": "M10 11a2 2 0 0 1-1-3 2 2 0 0 1 3-2 2 2 0 0 1 3 0 2 2 0 0 1 2 3 2 2 0 0 1-3 3M12 6v6"}]],
  philosophy: [["path", {"fill": "none", "d": "M8 17c0-3-4-4-4-8a8 8 0 0 1 16 0c0 4-4 5-4 8ZM8 21h8"}], ["path", {"fill": "none", "d": "M10 7a2 2 0 1 1 3 1.7c-1 .6-1 1-1 2.3"}], ["circle", {"fill": "currentColor", "cx": "12", "cy": "14", "r": "0.75"}]],
  logic: [["rect", {"fill": "none", "x": "9", "y": "3", "width": "6", "height": "5", "rx": "1"}], ["rect", {"fill": "none", "x": "3", "y": "16", "width": "6", "height": "5", "rx": "1"}], ["rect", {"fill": "none", "x": "15", "y": "16", "width": "6", "height": "5", "rx": "1"}], ["path", {"fill": "none", "d": "M12 8v4M6 16v-4h12v4"}]],
  social_identity: [["rect", {"fill": "none", "x": "2", "y": "4", "width": "20", "height": "16", "rx": "3"}], ["circle", {"fill": "none", "cx": "8", "cy": "10", "r": "2"}], ["path", {"fill": "none", "d": "M4.5 17a3.5 3.5 0 0 1 7 0M15 9h4M15 13h4M15 17h2"}]],
  cultural_analysis: [["path", {"fill": "none", "d": "M3 4c3 2 6 2 9 0v7c0 4-3 6-4.5 7C6 17 3 15 3 11Z"}], ["path", {"fill": "none", "d": "M12 8c3 2 6 2 9 0v7c0 4-3 6-4.5 7-1.5-1-4-3-4.5-6"}], ["path", {"fill": "none", "d": "M5.5 9h1M9 9h1M5.5 12.5q2 3 4 0"}], ["path", {"fill": "none", "d": "M14 13h1M17.5 13h1M14.5 18q2-3 4 0"}]],
  media_literacy: [["rect", {"fill": "none", "x": "3", "y": "7", "width": "18", "height": "12", "rx": "2"}], ["path", {"fill": "none", "d": "m10 10 5 3-5 3ZM12 19v3M8 22h8"}], ["path", {"fill": "none", "d": "M7 4a10 10 0 0 1 10 0M10 2a7 7 0 0 1 4 0"}]],
  art: [["path", {"fill": "none", "d": "M12 3a9 9 0 1 0 0 18h1a2 2 0 0 0 1-3.7c-1.5-.9-.8-3.3 1-3.3h3a3 3 0 0 0 3-3c0-4.4-4-8-9-8Z"}], ["circle", {"fill": "none", "cx": "7", "cy": "10", "r": "1"}], ["circle", {"fill": "none", "cx": "11", "cy": "7", "r": "1"}], ["path", {"fill": "none", "d": "m16 10 4-7M5 15h1"}]],
  health: [["path", {"fill": "none", "d": "M12 21 4.5 14A6 6 0 0 1 12 4.7 6 6 0 0 1 19.5 14Z"}], ["path", {"fill": "none", "d": "M3 12h5l2-4 4 8 2-4h5"}]],
  family_life: [["path", {"fill": "none", "d": "m3 11 9-8 9 8M5 9.3V21h14V9.3"}], ["path", {"fill": "none", "d": "m12 17-3.3-3.1a2 2 0 0 1 3.3-2.2 2 2 0 0 1 3.3 2.2Z"}]],
  defense: [["path", {"fill": "none", "d": "M12 3c3 2 6 3 9 3v6c0 5-5 8-9 10-4-2-9-5-9-10V6c3 0 6-1 9-3Z"}], ["path", {"fill": "none", "d": "m12 7 1.5 3 3.5.5-2.5 2.5.6 3.5-3.1-1.6-3.1 1.6.6-3.5L7 10.5l3.5-.5Z"}]],
  entrepreneurship: [["path", {"fill": "none", "d": "M9 15c0-7 5-12 12-12 0 7-5 12-12 12ZM9 9H5l-3 6h7M15 15v4l-6 3v-7"}], ["circle", {"fill": "none", "cx": "16", "cy": "8", "r": "2"}], ["path", {"fill": "none", "d": "M6 17c-3 0-3 4-3 4s4 0 4-3"}]],
  human_environment: [["path", {"fill": "none", "d": "M3 17h4l3 2h5a2 2 0 0 0 0-4h-4l-3-2H3M3 21h13l6-5a2 2 0 0 0-3-2l-2 1"}], ["path", {"fill": "none", "d": "M13 13V8M13 9C8 9 7 6 7 3c4 0 6 2 6 6ZM13 11c0-5 3-7 7-7 0 4-2 7-7 7Z"}]],
  subject_default: [["path", {"fill": "none", "d": "M6 3h14v18H6a3 3 0 0 1-3-3V6a3 3 0 0 1 3-3ZM3 18a3 3 0 0 1 3-3h14"}], ["path", {"fill": "none", "d": "M12 3v8l3-2 3 2V3M6 18h14"}]],
} satisfies Record<string, GlyphPart[]>

export const UI_GLYPHS = {
  exam: [["path", {"fill": "none", "d": "M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9Z"}], ["path", {"fill": "none", "d": "M14 3v6h6"}], ["path", {"fill": "none", "d": "m8 12 2 2 4-4"}], ["path", {"fill": "none", "d": "M8 17h8"}]],
  timer: [["circle", {"fill": "none", "cx": "12", "cy": "13", "r": "8"}], ["path", {"fill": "none", "d": "M9 2h6m-3 0v3m6 2 2-2"}], ["path", {"fill": "none", "d": "M12 9v4l3 2"}]],
  pause: [["rect", {"fill": "none", "x": "6", "y": "4", "width": "4", "height": "16", "rx": "1.5"}], ["rect", {"fill": "none", "x": "14", "y": "4", "width": "4", "height": "16", "rx": "1.5"}]],
  play: [["path", {"fill": "none", "d": "M8 4.5Q6 3.4 6 5.7v12.6q0 2.3 2 1.2l12-6.7"}], ["path", {"fill": "none", "d": "M20 12.8q1.4-.8 0-1.6L8 4.5"}]],
  restart: [["path", {"fill": "none", "d": "M4 9a8 8 0 1 1 0 6"}], ["polyline", {"fill": "none", "points": "4 3 4 9 10 9"}]],
  flag: [["path", {"fill": "none", "d": "M5 21V3"}], ["path", {"fill": "none", "d": "M5 4q4-2 8 0t8 0v9q-4 2-8 0t-8 0"}]],
  list: [["circle", {"fill": "none", "cx": "5", "cy": "6", "r": "1.5"}], ["circle", {"fill": "none", "cx": "5", "cy": "12", "r": "1.5"}], ["circle", {"fill": "none", "cx": "5", "cy": "18", "r": "1.5"}], ["path", {"fill": "none", "d": "M10 6h10m-10 6h10m-10 6h10"}]],
  lock: [["rect", {"fill": "none", "x": "5", "y": "10", "width": "14", "height": "11", "rx": "2"}], ["path", {"fill": "none", "d": "M8 10V7a4 4 0 0 1 8 0v3"}], ["path", {"fill": "none", "d": "M12 14v3"}]],
  gift: [["rect", {"fill": "none", "x": "3", "y": "8", "width": "18", "height": "4", "rx": "1"}], ["path", {"fill": "none", "d": "M5 12v7a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-7M12 8v13"}], ["path", {"fill": "none", "d": "M12 8H8a2.5 2.5 0 1 1 2.4-3.2L12 8Zm0 0h4a2.5 2.5 0 1 0-2.4-3.2L12 8Z"}]],
  layers: [["polygon", {"fill": "none", "points": "12 3 22 8 12 13 2 8"}], ["polyline", {"fill": "none", "points": "2 12 12 17 22 12"}], ["polyline", {"fill": "none", "points": "2 16 12 21 22 16"}]],
  compass: [["circle", {"fill": "none", "cx": "12", "cy": "12", "r": "9"}], ["polygon", {"fill": "none", "points": "16 8 14 14 8 16 10 10"}]],
  paper: [["path", {"fill": "none", "d": "M19 8V5a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h7"}], ["path", {"fill": "none", "d": "M8 8h6m-6 4h3"}], ["path", {"fill": "none", "d": "m13 20 1-4 6-6 3 3-6 6-4 1Z"}], ["path", {"fill": "none", "d": "m18 12 3 3"}]],
  bulb: [["path", {"fill": "none", "d": "M8 17v-1.5a7 7 0 1 1 8 0V17Z"}], ["path", {"fill": "none", "d": "M9 21h6m-3-4v-5m-2-2 2 2 2-2"}]],
  target: [["path", {"fill": "none", "d": "M18.7 8.6A8 8 0 1 0 19 13"}], ["circle", {"fill": "none", "cx": "11", "cy": "13", "r": "4"}], ["path", {"fill": "none", "d": "m11 13 10-10"}], ["polyline", {"fill": "none", "points": "16 3 21 3 21 8"}]],
  trophy: [["path", {"fill": "none", "d": "M7 3h10v7a5 5 0 0 1-10 0Z"}], ["path", {"fill": "none", "d": "M7 5H3v3a4 4 0 0 0 4 4m10-7h4v3a4 4 0 0 1-4 4"}], ["path", {"fill": "none", "d": "M12 15v4"}], ["path", {"fill": "none", "d": "M8 21v-1a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v1Z"}]],
  chat: [["path", {"fill": "none", "d": "M7 4h10a4 4 0 0 1 4 4v7a4 4 0 0 1-4 4H9l-5 3v-4a4 4 0 0 1-1-3V8a4 4 0 0 1 4-4Z"}], ["path", {"fill": "none", "d": "M8 11.5h0m4 0h0m4 0h0"}]],
  camera: [["path", {"fill": "none", "d": "M8 6l1.5-3h5L16 6h3a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2Z"}], ["circle", {"fill": "none", "cx": "12", "cy": "13", "r": "4"}]],
  send: [["path", {"fill": "none", "d": "M3 11.1 20 3l-3 9 3 9-17-8.1a1 1 0 0 1 0-1.8Z"}], ["path", {"fill": "none", "d": "M3 12h14"}]],
  report: [["path", {"fill": "none", "d": "M10.3 4a2 2 0 0 1 3.4 0l8 14a2 2 0 0 1-1.7 3H4a2 2 0 0 1-1.7-3Z"}], ["path", {"fill": "none", "d": "M12 9v5"}], ["circle", {"fill": "currentColor", "cx": "12", "cy": "17.5", "r": "0.5"}]],
  close: [["line", {"fill": "none", "x1": "6", "y1": "6", "x2": "18", "y2": "18"}], ["line", {"fill": "none", "x1": "18", "y1": "6", "x2": "6", "y2": "18"}]],
  back: [["line", {"fill": "none", "x1": "9", "y1": "5", "x2": "16", "y2": "12"}], ["line", {"fill": "none", "x1": "16", "y1": "12", "x2": "9", "y2": "19"}]],
  chevron: [["line", {"fill": "none", "x1": "5", "y1": "9", "x2": "12", "y2": "16"}], ["line", {"fill": "none", "x1": "12", "y1": "16", "x2": "19", "y2": "9"}]],
  check: [["line", {"fill": "none", "x1": "4", "y1": "12", "x2": "9", "y2": "17"}], ["line", {"fill": "none", "x1": "9", "y1": "17", "x2": "20", "y2": "6"}]],
  book: [["path", {"fill": "none", "d": "M12 6Q7 2 2 5v15q5-3 10 1 5-4 10-1V5q-5-3-10 1Z"}], ["path", {"fill": "none", "d": "M12 6v15"}], ["path", {"fill": "none", "d": "M6 9q1.5-.3 3 1m6 0q1.5-1.3 3-1"}]],
} satisfies Record<string, GlyphPart[]>

export type SubjectGlyph = keyof typeof SUBJECT_GLYPHS
export type UiGlyph = keyof typeof UI_GLYPHS
