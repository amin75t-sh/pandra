import test from 'node:test'
import assert from 'node:assert/strict'

import {
  CITATION_SPACE, remarkCitations,
} from '../src/shared/markdown/remarkCitations.ts'
import { prepareTutorAnswer } from '../src/shared/markdown/tutorReadability.ts'
import { createTypewriter, partialCitationStart } from '../src/pages/Tutor/typewriter.ts'

interface MdNode {
  type: string
  value?: string
  children?: MdNode[]
  data?: Record<string, unknown>
}

function renderCitations(text: string): MdNode[] {
  const tree: MdNode = {
    type: 'root',
    children: [{ type: 'paragraph', children: [{ type: 'text', value: text }] }],
  }
  remarkCitations()(tree)
  return tree.children![0].children!
}

function citationLabels(nodes: MdNode[]): string[] {
  return nodes.filter((n) => n.type === 'citation')
    .map((n) => n.children?.[0]?.value ?? '')
}

function flatText(nodes: MdNode[]): string {
  return nodes.map((n) => (n.type === 'citation'
    ? `<sup>${n.children?.[0]?.value}</sup>`
    : n.value ?? '')).join('')
}

const SAMPLE = [
  'قرابت معنایی یعنی دو عبارت یا دو بیت، هرچند کلمه‌هاشون فرق داره، یه مفهوم مشترک رو می‌رسونن؛ یعنی از نظر معنا به هم نزدیکن**۴**. مثلاً کتاب ازت می‌خواد بگی بیت «صورت زیبای ظاهر هیچ نیست... سیرت زیبا بیار» با کدوم عبارت درس ارتباط معنایی داره**۴** — یعنی دنبال جمله‌ای می‌گردی که همون حرفِ «ظاهر مهم نیست، باطن مهمه» رو بزنه.',
  '',
  'یه نمونهٔ دیگه هم حدیث «حاسِبوا قَبْلَ أَنْ تُحاسَبوا» است که باید بگی با کدوم عبارت درس قرابت معنایی داره**۳**. پس تو این سؤال‌ها همیشه یه مفهوم مشترک پیدا می‌کنی و عبارتِ هم‌معنا رو از متن درس می‌آری.',
  '',
  'حالا بگو: بین «الصَّبْرُ مِفتاحُ الفَرَجِ» و «یعقوب، خودُ او را به صبر آموژگار بود» چه مفهوم مشترکی می‌بینی؟**۴**',
].join('\n')

// ---- remarkCitations: punctuation, spacing, multiple sources ----------------

test('a citation after a full stop puts the dot on the sentence and a thin NBSP before the chip', () => {
  const nodes = renderCitations('نزدیکن [منبع 4].')
  assert.deepEqual(citationLabels(nodes), ['۴'])
  // sentence dot kept on the sentence, no duplicate dot, NBSP before marker
  const before = nodes[0].value ?? ''
  assert.equal(before, 'نزدیکن.')
  assert.equal(nodes[1].value, CITATION_SPACE)
  assert.equal(CITATION_SPACE, '\u202F')
  assert.ok(!flatText(nodes).includes('&#x20;'))
  assert.ok(!flatText(nodes).includes('['))
})

test('a citation after a question mark keeps the question mark before the chip', () => {
  const nodes = renderCitations('چه مفهوم مشترکی می‌بینی؟[منبع 4]')
  assert.deepEqual(citationLabels(nodes), ['۴'])
  assert.equal(nodes[0].value, 'چه مفهوم مشترکی می‌بینی؟')
  assert.equal(nodes[1].value, CITATION_SPACE)
})

test('a mid-sentence citation keeps «phrase, chip, dash, explanation» order', () => {
  const nodes = renderCitations('ارتباط معنایی داره [منبع 4] — یعنی دنبال جمله‌ای می‌گردی')
  assert.deepEqual(citationLabels(nodes), ['۴'])
  assert.equal(flatText(nodes),
    `ارتباط معنایی داره${CITATION_SPACE}<sup>۴</sup> — یعنی دنبال جمله‌ای می‌گردی`)
})

test('multiple sources stay in one chip and duplicate full stops disappear', () => {
  const nodes = renderCitations('جمله. [منبع 3، 4].')
  assert.deepEqual(citationLabels(nodes), ['۳،۴'])
  assert.equal(flatText(nodes), `جمله.${CITATION_SPACE}<sup>۳،۴</sup>`)
  assert.ok(!flatText(nodes).includes('..'))
})

// ---- prepareTutorAnswer: legacy bold citations + conservative paragraphs ----

test('legacy sample becomes readable without raw stars or raw markers', () => {
  const out = prepareTutorAnswer(SAMPLE, 4)
  assert.ok(!out.includes('**'), 'no raw stars left')
  assert.ok(!out.includes('&#x20;'))
  // Four citations in order 4, 4, 3, 4.
  const markers = Array.from(out.matchAll(/\[منبع\s*([0-9۰-۹]+)\]/g)).map((m) => m[1])
  assert.deepEqual(markers, ['4', '4', '3', '4'])
  // Definition, first example, second example, summary and final question
  // are separated by blank lines.
  assert.match(out, /نزدیکن\[منبع 4\]\.\n\nمثلاً/)
  assert.match(out, /\n\nیه نمونهٔ دیگه/)
  assert.match(out, /\[منبع 3\]\.\n\nپس تو/)
  assert.match(out, /\n\nحالا بگو:/)
  // Not split greedily after every full stop (the ellipsis stays inside the example).
  assert.ok(!out.includes('نیست...\n\nسیرت'))
  assert.equal(out.split('\n\n').length, 5)
})

test('rendering the prepared legacy sample puts chips after punctuation in order', () => {
  const out = prepareTutorAnswer(SAMPLE, 4)
  const parts = out.split('\n\n')
  const first = renderCitations(parts[0])
  assert.deepEqual(citationLabels(first), ['۴'])
  assert.equal(flatText(first),
    `قرابت معنایی یعنی دو عبارت یا دو بیت، هرچند کلمه‌هاشون فرق داره، یه مفهوم مشترک رو می‌رسونن؛ یعنی از نظر معنا به هم نزدیکن.${CITATION_SPACE}<sup>۴</sup>`)
  const second = renderCitations(parts[1])
  assert.deepEqual(citationLabels(second), ['۴'])
  assert.equal(flatText(second),
    `مثلاً کتاب ازت می‌خواد بگی بیت «صورت زیبای ظاهر هیچ نیست... سیرت زیبا بیار» با کدوم عبارت درس ارتباط معنایی داره${CITATION_SPACE}<sup>۴</sup> — یعنی دنبال جمله‌ای می‌گردی که همون حرفِ «ظاهر مهم نیست، باطن مهمه» رو بزنه.`)
  assert.deepEqual(citationLabels(renderCitations(parts[2])), ['۳'])
  assert.deepEqual(citationLabels(renderCitations(parts[3])), [])
  assert.deepEqual(citationLabels(renderCitations(parts[4])), ['۴'])
})

test('bold number without source evidence stays ordinary emphasis', () => {
  assert.equal(prepareTutorAnswer('جواب **۴** است', 0), 'جواب **۴** است')
  assert.equal(prepareTutorAnswer('جواب **۴** است', 4), 'جواب **۴** است')
  assert.equal(prepareTutorAnswer('گزینه **۲** درست است', 4), 'گزینه **۲** درست است')
})

test('an out-of-range bold number stays bold, a valid attached one converts', () => {
  assert.equal(prepareTutorAnswer('نکته **۷**', 4), 'نکته **۷**')
  assert.equal(prepareTutorAnswer('نکته **۴**', 4), 'نکته **۴**')
  assert.equal(prepareTutorAnswer('نکته**۴**', 4), 'نکته[منبع 4]')
})

test('textbook citation runs become Persian markers only with matching evidence', () => {
  const answer = 'درست بخونی. [12][۱۴]'
  assert.deepEqual(citationLabels(renderCitations(prepareTutorAnswer(answer, 14))), ['۱۲', '۱۴'])
  assert.equal(prepareTutorAnswer('متن [2].', 2), 'متن[منبع 2].')
  assert.equal(prepareTutorAnswer(answer, 12), answer)
  assert.equal(prepareTutorAnswer(answer), answer)
  for (const text of ['A[1]', 'نمونه [1] در متن', 'نمونه [1](url)', '`x[1]`', '$A[1]$', 'متن [0]']) {
    assert.equal(prepareTutorAnswer(text, 3), text)
  }
})

test('spaced bold values like chapter/page/step numbers are never citations', () => {
  for (const text of ['فصل **۴** را بخوان', 'صفحهٔ **۲**', 'مرحلهٔ **۳** را انجام بده',
    'در **۴** مورد']) {
    assert.equal(prepareTutorAnswer(text, 4), text)
  }
})

test('protected syntax is not touched: math, code, links, lists, quotes, decimals', () => {
  const source = [
    'فرمول $4$ و عدد ۳/۴ و **نکته** و **۴**',
    '',
    '```',
    'کد **۴**. مثلاً چیزی',
    '```',
    '',
    '- مورد ۴',
    '> نقل‌قول **۴**',
    '[لینک](https://example.com)',
    '1. اول',
    '2. دوم',
  ].join('\n')
  const out = prepareTutorAnswer(source, 4)
  assert.ok(out.includes('$4$'))
  assert.ok(out.includes('۳/۴'))
  assert.ok(out.includes('**نکته**'))
  assert.ok(out.includes('کد **۴**. مثلاً چیزی'), 'code block untouched')
  assert.ok(out.includes('> نقل‌قول **۴**'))
  assert.ok(out.includes('[لینک](https://example.com)'))
  assert.ok(out.includes('1. اول\n2. دوم'))
  // The spaced bold 4 is ordinary emphasis, not a legacy citation.
  assert.ok(out.includes('و **۴**'))
})

test('multi-source markers and raw entity-like text survive cleanly', () => {
  const out = prepareTutorAnswer('در متن [منبع ۳، ۴] آمده &#x20; است.', 4)
  assert.ok(!out.includes('&#x20;'))
  assert.ok(out.includes('[منبع ۳، ۴]'))
  const nodes = renderCitations(out)
  assert.deepEqual(citationLabels(nodes), ['۳،۴'])
})

// ---- typewriter: no dangling marker while streaming -------------------------

test('partial citation start detection', () => {
  assert.equal(partialCitationStart('پاسخ [من'), 5)
  assert.equal(partialCitationStart('پاسخ [منبع ۴،'), 5)
  assert.equal(partialCitationStart('پاسخ [منبع ۴]'), -1)
  assert.equal(partialCitationStart('پاسخ [لینک'), -1)
  assert.equal(partialCitationStart('پاسخ معمولی'), -1)
})

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms))

test('streaming holds an incomplete source marker until it closes', async () => {
  const out: string[] = []
  const typer = createTypewriter((chunk) => out.push(chunk))
  typer.push('پاسخ [منبع ')
  await sleep(160)
  assert.equal(out.join(''), 'پاسخ')
  assert.ok(!out.join('').includes('['))
  typer.push('۴].')
  await typer.finish()
  assert.equal(out.join(''), 'پاسخ [منبع ۴].')
})

test('finishing drops a dangling marker instead of flashing it raw', async () => {
  const out: string[] = []
  const typer = createTypewriter((chunk) => out.push(chunk))
  typer.push('متن [منبع ۴')
  await typer.finish()
  assert.equal(out.join(''), 'متن ')
  assert.ok(!out.join('').includes('['))
})
