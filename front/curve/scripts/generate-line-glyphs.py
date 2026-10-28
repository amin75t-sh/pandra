"""Draw the app's line glyphs with Codex and keep only safe SVG.

Codex (cx/*) answers through the prod 9Router; open a tunnel first:
    ssh -f -N -L 20129:127.0.0.1:20128 root@185.130.50.240
then, from front/curve:
    python3 scripts/generate-line-glyphs.py subjects   # or: ui
    python3 scripts/generate-line-glyphs.py emit       # writes src/shared/icons/lineGlyphs.ts
Each run writes scripts/glyphs/<set>.json; review it (render a preview) before emitting.
"""
import json, os, re, sys, urllib.request
import xml.etree.ElementTree as ET

KEY = [l.split('=', 1)[1].strip() for l in open(os.path.join(os.path.dirname(__file__), '../../../ai/.env')) if l.startswith('CHAT_API_KEY=')][0]
URL = 'http://127.0.0.1:20129/v1/chat/completions'
MODEL = os.environ.get('MODEL', 'cx/gpt-6.1-sol')

STYLE = """You are a senior icon designer. Draw a cohesive, premium line-icon set for a Persian high-school study app (friendly, clean, like Phosphor/Lucide quality but with more character).
Hard rules for EVERY icon:
- 24x24 grid, content inside 2..22, optically centered and balanced; consistent visual weight across the set.
- Strokes only: stroke="currentColor" is inherited, so DO NOT set stroke/fill colors; use fill="none" on shapes. You may mark at most one small accent shape with fill="currentColor" (e.g. a dot), nothing larger.
- stroke-width is inherited (1.75); do not set it. Round caps/joins are inherited.
- Allowed elements only: path, circle, ellipse, rect, line, polyline, polygon. No text, no transforms, no groups, no ids, no styles.
- 2–6 elements per icon, simple and instantly recognisable at 20px; no tiny details.
- Must be clearly DIFFERENT from each other (a learner scanning a list of subjects should tell them apart).
Return ONLY a JSON object mapping each name to the inner SVG markup string (no <svg> wrapper)."""

SUBJECTS = {
  'math': 'mathematics (ریاضی) — e.g. plus/minus/times/equals grid or function curve on axes',
  'calculus': 'calculus (حسابان) — integral sign or derivative curve with tangent',
  'geometry': 'geometry (هندسه) — compass drawing an arc, or triangle with circle',
  'discrete_math': 'discrete math (ریاضیات گسسته) — graph of connected nodes',
  'statistics_probability': 'statistics & probability (آمار و احتمال) — die with dots or bar chart',
  'math_statistics': 'math & statistics for humanities (ریاضی و آمار) — bar chart with trend line',
  'physics': 'physics (فیزیک) — atom with orbits, or magnet; must differ from chemistry',
  'chemistry': 'chemistry (شیمی) — erlenmeyer flask with bubbles',
  'biology': 'biology (زیست‌شناسی) — leaf with veins or DNA double helix',
  'geology': 'geology (زمین‌شناسی) — mountain with layered rock strata',
  'lab': 'lab skills (آزمایشگاه) — microscope',
  'farsi': 'Persian literature (فارسی) — open book with a feather quill',
  'literary_sciences': 'literary techniques (علوم و فنون ادبی) — quill pen nib writing a flourish',
  'writing': 'composition / writing (نگارش) — pencil on lined paper',
  'arabic': 'Arabic language (عربی) — crescent-free; use a speech bubble with calligraphic squiggle',
  'english': 'English language (زبان انگلیسی) — speech bubble with letters-like strokes "A b" drawn as lines (no text element)',
  'religion': 'religion & life (دین و زندگی) — mosque dome with minaret',
  'history': 'history (تاریخ) — classical column or hourglass',
  'humanities_history': 'history for humanities (تاریخ انسانی) — scroll',
  'geography': 'geography (جغرافیا) — globe with meridians',
  'economics': 'economics (اقتصاد) — coin stack with rising arrow',
  'sociology': 'sociology (جامعه‌شناسی) — three people',
  'psychology': 'psychology (روان‌شناسی) — head profile with a small brain/spark',
  'philosophy': 'philosophy (فلسفه) — thinking lightbulb with question mark curve',
  'logic': 'logic (منطق) — branching decision / syllogism nodes',
  'social_identity': 'citizenship / social identity (هویت اجتماعی) — id card with person',
  'cultural_analysis': 'cultural analysis (تفکر و سواد رسانه‌ای/فرهنگ) — theatre masks or palette',
  'media_literacy': 'media literacy (سواد رسانه‌ای) — play screen / monitor with signal',
  'art': 'art (هنر) — paint palette with brush',
  'health': 'health (سلامت و بهداشت) — heart with pulse line',
  'family_life': 'family life (مدیریت خانواده) — house with heart',
  'defense': 'defense readiness (آمادگی دفاعی) — shield with star',
  'entrepreneurship': 'entrepreneurship (کارآفرینی) — rocket',
  'human_environment': 'human & environment (انسان و محیط زیست) — sprout in hand or tree with earth',
  'subject_default': 'generic school subject — closed book with bookmark',
}

UI = {
  'exam': 'final exam paper — sheet with a checkmark and lines, clearly "an exam"',
  'timer': 'stopwatch with a top button',
  'pause': 'pause (two rounded bars, outlined)',
  'play': 'resume / continue (rounded triangle)',
  'restart': 'start again (circular arrow)',
  'flag': 'flag for later (bookmark-style flag on a pole)',
  'list': 'question list (numbered rows: small circles + lines)',
  'lock': 'padlock',
  'gift': 'free gift box (free exam)',
  'layers': 'chapters (stacked layers)',
  'compass': 'other tracks / explore (compass)',
  'paper': 'write answers on paper (paper with pencil)',
  'bulb': 'step-by-step explanation (light bulb)',
  'target': 'mistakes to learn (target with arrow)',
  'trophy': 'score / result (trophy)',
  'chat': 'ask the tutor (rounded chat bubble with three dots)',
  'camera': 'send a photo (camera)',
  'send': 'send message (paper plane pointing LEFT, since the app is RTL)',
  'report': 'report a mistake (triangle warning)',
  'close': 'close (X)',
  'back': 'back in RTL (chevron pointing RIGHT)',
  'chevron': 'expand (chevron pointing down)',
  'check': 'done (checkmark)',
  'book': 'textbook reference (open book)',
}

def ask(spec: dict) -> dict:
    listing = '\n'.join(f'- {k}: {v}' for k, v in spec.items())
    body = {'model': MODEL, 'temperature': 0.4, 'messages': [
        {'role': 'system', 'content': STYLE},
        {'role': 'user', 'content': f'Icons to draw ({len(spec)}):\n{listing}\n\nReturn the JSON object now.'}]}
    req = urllib.request.Request(URL, json.dumps(body).encode(), {'Content-Type': 'application/json', 'Authorization': f'Bearer {KEY}'})
    out = json.load(urllib.request.urlopen(req, timeout=600))['choices'][0]['message']['content']
    m = re.search(r'\{.*\}', out, re.S)
    return json.loads(m.group(0))

ALLOWED = {'path', 'circle', 'ellipse', 'rect', 'line', 'polyline', 'polygon'}
ATTRS = {'d', 'cx', 'cy', 'r', 'rx', 'ry', 'x', 'y', 'width', 'height', 'x1', 'y1', 'x2', 'y2', 'points', 'fill'}

def clean(markup: str) -> str:
    root = ET.fromstring(f'<svg xmlns="http://www.w3.org/2000/svg">{markup}</svg>')
    parts = []
    for el in root:
        tag = el.tag.split('}')[-1]
        if tag not in ALLOWED or len(el):
            raise ValueError(f'bad element {tag}')
        attrs = {}
        for k, v in el.attrib.items():
            if k not in ATTRS:
                continue                       # drop stroke/style/etc: inherited
            if k == 'fill' and v not in ('none', 'currentColor'):
                continue
            if not re.fullmatch(r'[-0-9.,eE \tMmLlHhVvCcSsQqTtAaZz#a-zA-Z]*', v):
                raise ValueError('bad attr')
            attrs[k] = v
        if not attrs:
            raise ValueError('empty')
        parts.append((tag, attrs))
    if not 1 <= len(parts) <= 8:
        raise ValueError('count')
    return ''.join(f'<{t} ' + ' '.join(f'{k}="{v}"' for k, v in a.items()) + '/>' for t, a in parts)

OUT = os.path.join(os.path.dirname(__file__), 'glyphs')


def emit() -> None:
    def parts(markup):
        return [[m.group(1), dict(re.findall(r'(\w+)="([^"]*)"', m.group(2)))]
                for m in re.finditer(r'<(\w+) ([^>]*?)/>', markup)]
    def block(d):
        return '\n'.join(f"  {k}: {json.dumps(parts(v), ensure_ascii=False)}," for k, v in d.items())
    s = json.load(open(f'{OUT}/subjects.json')); u = json.load(open(f'{OUT}/ui.json'))
    head = open(os.path.join(os.path.dirname(__file__), '../src/shared/icons/lineGlyphs.ts')).read().split('export const SUBJECT_GLYPHS')[0]
    body = (f"export const SUBJECT_GLYPHS = {{\n{block(s)}\n}} satisfies Record<string, GlyphPart[]>\n\n"
            f"export const UI_GLYPHS = {{\n{block(u)}\n}} satisfies Record<string, GlyphPart[]>\n\n"
            "export type SubjectGlyph = keyof typeof SUBJECT_GLYPHS\nexport type UiGlyph = keyof typeof UI_GLYPHS\n")
    open(os.path.join(os.path.dirname(__file__), '../src/shared/icons/lineGlyphs.ts'), 'w').write(head + body)


which = sys.argv[1]
if which == 'emit':
    emit(); sys.exit(0)
os.makedirs(OUT, exist_ok=True)
spec = SUBJECTS if which == 'subjects' else UI
raw = ask(spec)
good, bad = {}, {}
for name in spec:
    try:
        good[name] = clean(raw[name])
    except Exception as e:   # noqa: BLE001
        bad[name] = str(e)
json.dump(good, open(f'{OUT}/{which}.json', 'w'), ensure_ascii=False, indent=1)
print(which, 'ok', len(good), 'bad', bad)
