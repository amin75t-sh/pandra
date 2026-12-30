// pnpm run test:chat-entry starts local Vite. External network is blocked, all APIs are fixtures.
const { chromium } = require('playwright-core')
const assert = require('node:assert/strict')
const path = require('node:path')
const fs = require('node:fs')
const output = process.env.SMOKE_OUTPUT || '/tmp/chat-first'
const port = Number(process.env.SMOKE_PORT || 5191)
const origin = 'http://127.0.0.1:' + port
const filepath = path.resolve(__dirname, '../src/assets/mascot/panda-reading.webp')
fs.mkdirSync(output, { recursive: true })
async function run() {
  const browser = await chromium.launch({ channel: 'chrome', headless: true })
  const p = await browser.newPage({
    viewport: { width: 390, height: 844 },
    isMobile: true,
    hasTouch: true,
    reducedMotion: 'no-preference',
    serviceWorkers: 'block',
  })
  const errors = []
  p.on('response', (resp) => {
    if (resp.status() === 404) console.log('404', resp.url())
  })
  await p.exposeFunction('countWalls', () => walls++)
  await p.addInitScript(() => window.addEventListener('api:payment-required', () => window.countWalls()))
  p.on('pageerror', (e) => errors.push(e.message))
  p.on('console', (m) => {
    if (m.type() === 'error' && !m.text().startsWith('Failed to load resource:'))
      errors.push(m.text().slice(0, 320))
  })
  p.setDefaultTimeout(4500)
  const shot = async (name) => {
    await p.waitForTimeout(360)
    await p.screenshot({ path: path.join(output, name + '.png') })
    assert(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  }
  const click = (name) => p.getByRole('button', { name, exact: true }).first().click()
  const composer = p.getByRole('textbox', { name: 'پیام', exact: true })
  const thread = p.getByRole('log', { name: 'پیام‌های گفتگو' })
  const checkChatMotion = async (direction) => {
    await p.waitForFunction((direction) => {
      const animations = document.getAnimations()
      const slide = animations.find((a) => a.animationName === 'chat-nav-slide')
      return slide?.effect.getTiming().direction === direction &&
        animations.some((a) => a.effect.pseudoElement === '::view-transition-group(chat-input)')
    }, direction)
    await p.waitForFunction(() => !document.getAnimations().some((a) => a.animationName === 'chat-nav-slide'))
  }
  let releaseTurn
  let heldTurn
  const holdNextTurn = () => {
    heldTurn = new Promise((resolve) => { releaseTurn = resolve })
  }
  const checkSending = async (text) => {
    await thread.getByText('در حال فکر کردن…').waitFor()
    assert.equal(new URL(p.url()).pathname, '/app/tutor')
    assert.equal(await composer.inputValue(), '')
    assert.equal(await p.getByText('کجای درست گیر کردی؟').count(), 0)
    if (text) await thread.getByText(text, { exact: true }).waitFor()
    else await thread.getByAltText('عکس ارسالی').waitFor()
    assert(await thread.evaluate((el) => el.scrollHeight - el.scrollTop - el.clientHeight < 4))
    releaseTurn()
    heldTurn = undefined
  }
  const user = { id: 'u', is_complete: false, phone: '', display_name: null, grade: null }
  const session = {
    id: 'c',
    subject: 'ریاضی',
    subject_revision: 1,
    title: 'حل معادلهٔ درجه اول',
    message_count: 0,
    updated_at: new Date().toISOString(),
  }
  const messages = [],
    turns = [],
    events = [],
    requests = []
  let uploads = 0,
    lost,
    mismatch = false,
    ambiguous = false,
    expire = false,
    rejected = false,
    wall = false,
    walls = 0
  const card = {
    id: 'q1',
    number: '۱',
    title: 'حل معادله',
    status: 'solved',
    steps: [
      {
        id: 's1',
        body: 'اول باید عدد ثابت رو از دو طرف معادله کم کنیم. پس از هر دو طرف ۴ واحد کم می‌کنیم.\n\n$$2x + 4 - 4 = 10 - 4$$',
        source_indices: [1],
      },
      { id: 's2', body: 'حالا هر دو طرف رو بر ۲ تقسیم می‌کنیم.\n\n$$x = 6 / 2$$', source_indices: [1] },
    ],
    final: 'پس جواب معادله برابر با $x = 3$ است.',
    suggestions: [{ type: 'ask', label: 'یه مثال مشابه بزن', prompt: 'یه مثال مشابه بزن' }],
  }
  await p.route('**/*', async (route) => {
    const r = route.request(),
      u = new URL(r.url()),
      a = u.pathname
    if (a === '/asr/manifest.json') return route.fulfill({ json: { files: [] } })
    if (!a.startsWith('/api/') && a != '/health')
      return u.origin === origin ? route.continue() : route.abort()
    requests.push(a)
    let json = {}
    if (a.endsWith('/visits')) json = { visit_id: 'v', token: 'visit' }
    if (a.endsWith('/events')) events.push(r.postDataJSON())
    if (a.endsWith('/request-otp')) json = { sent: true }
    if (a.endsWith('/verify-otp') && r.postDataJSON().code === '00000')
      return route.fulfill({ status: 422, json: { error: { message: 'کد نادرست است' } } })
    if (a.endsWith('/verify-otp')) json = { token: 'mock', user, is_new_user: true }
    if (a.endsWith('/auth/me')) {
      if (r.method() === 'PATCH') Object.assign(user, r.postDataJSON(), { is_complete: true })
      json = user
    }
    if (a.endsWith('/capabilities'))
      json = {
        primary_grades: ['5'],
        primary_active: true,
        primary_learning: true,
        grades: 'اول دوم سوم چهارم پنجم ششم هفتم هشتم نهم دهم یازدهم دوازدهم'.split(' ').map((label, i) => ({
          grade: i + 1,
          label,
          state: [4, 9, 10, 11].includes(i) ? 'available' : 'interest',
          requires_field: i >= 9,
        })),
      }
    if (a.endsWith('/roadmaps')) json = []
    if (a.endsWith('/grade-interest')) json = { registered: true }
    if (a.endsWith('/plans')) json = { plans: [], packs: [] }
    if (a.endsWith('/billing/me'))
      json = { credits: { balance: 10 }, features: { 'tutor.message': { credit_price: 1 } } }
    if (a.endsWith('/subjects'))
      json = {
        subjects: ['ریاضی', 'شیمی'].map((subject) => ({ subject, available: true, for_learner: true })),
      }
    if (a.endsWith('/sessions')) json = { sessions: session.message_count ? [session] : [] }
    if (a.endsWith('/messages')) json = { messages }
    if (a.endsWith('/uploads'))
      json = { attachment_id: 'sample' + ++uploads, url: '/api/app/tutor/attachments/1' }
    if (a.includes('/attachments/')) return route.fulfill({ path: filepath, contentType: 'image/webp' })
    if (a.endsWith('/subject')) {
      session.subject = r.postDataJSON().subject
      session.subject_revision++
      json = session
    }
    if (a.includes('/turns/')) json = lost
    if (a.endsWith('/turns')) {
      const body = r.postDataJSON()
      turns.push(body)
      if (heldTurn) await heldTurn
      const n = turns.length
      if (wall) {
        wall = false
        return route.fulfill({
          status: 402,
          json: {
            error: { message: 'بامبو کافی نیست', details: { feature: 'tutor.message', scope: 'credits' } },
          },
        })
      }
      if (expire) {
        expire = false
        return route.fulfill({ status: 401, json: {} })
      }
      if (rejected) {
        rejected = false
        return route.fulfill({ status: 422, json: { error: { message: 'عکس واضح‌تر بفرست' } } })
      }
      if (ambiguous && !body.manual_subject)
        return route.fulfill({ json: { status: 'needs_subject', choices: ['ریاضی', 'شیمی'] } })
      if (mismatch && session.subject === 'ریاضی')
        return route.fulfill({ json: { status: 'mismatch', current: 'ریاضی', choices: ['شیمی'] } })
      const pair = {
        session_id: 'c',
        subject_at_send: session.subject,
        subject_revision: session.subject_revision,
      }
      const question = {
        ...pair,
        id: 'u' + n,
        author: 'user',
        text: body.text,
        attachment_url: body.attachment_id ? '/api/app/tutor/attachments/1' : null,
      }
      const ai = {
        ...pair,
        id: 'a' + n,
        author: 'ai',
        text: 'پاسخ',
        teaching: {
          version: 1,
          reading: body.attachment_id ? 'معادلهٔ ۲x + ۴ = ۱۰ را حل کنید.' : undefined,
          cards: [card, { ...card, id: 'q2', number: '۲', title: 'بررسی جواب' }],
        },
        evidence: { sources: [{ chapter: 'فصل اول', book: 'ریاضی', page_start: 12, content: 'معادله' }] },
      }
      if (body.text === 'سلام پاندا') {
        ai.text = 'سلام! 🐼 امروز چی رو با هم یاد بگیریم؟'
        ai.answer_meta = { question_type: 'greeting', grounding_status: 'unrelated' }
        delete ai.teaching
        delete ai.evidence
      }
      messages.push(question, ai)
      session.message_count += 2
      json = { status: 'done', session, user: question, ai }
      if (body.text === 'اتصال') {
        lost = json
        return route.abort()
      }
    }
    return route.fulfill({ json })
  })
  try {
    await p.goto(origin)
    await p.getByText('کجای درست گیر کردی؟').waitFor()
    await p.evaluate(() => document.fonts.ready)
    await shot('guest')
    await p.setViewportSize({ width: 360, height: 740 })
    await shot('guest-small')
    await p.setViewportSize({ width: 390, height: 844 })
    await click('ورودی صوتی')
    await p.getByText('شماره موبایل').waitFor()
    await click('بستن')
    await click('آزمون')
    await p.getByText('شماره موبایل').waitFor()
    await click('بستن')
    await p.getByLabel('گالری', { exact: true }).setInputFiles(filepath)
    await click('ارسال')
    await shot('phone')
    assert.equal(uploads, 0)
    assert(!requests.some((a) => a.includes('/tutor/') || a.includes('/billing/')))
    await click('بستن')
    await click('ارسال')
    await p.locator('input[type=tel]').fill('09121234567')
    await click('دریافت کد تأیید')
    await p.getByText('کد تأیید رو وارد کن').waitFor()
    await shot('otp')
    await p.keyboard.type('00000')
    await p.getByText('کد نادرست است').waitFor()
    await p.locator('input[autocomplete=one-time-code]').first().focus()
    await p.keyboard.type('12345')
    await p.getByPlaceholder('اسمت').fill('سارا')
    await p.getByRole('button', { name: /^اول/ }).first().click()
    await click('خبرم کن')
    await p
      .getByText(/ثبت شد/)
      .first()
      .waitFor()
    assert.equal(uploads, 0)
    await click('برگشت به پایه‌ها')
    await p.getByText('دهم', { exact: true }).click()
    await p.locator('select').selectOption({ label: 'علوم تجربی' })
    await shot('profile')
    holdNextTurn()
    await click('ادامه')
    await checkSending()
    await p.waitForURL(/tutor\?session=/)
    assert.equal(uploads, 1)
    assert.equal(turns.length, 1)
    assert(!turns[0].session_id)
    await p.getByText('قدم بعدی').waitFor()
    await shot('answer')
    const seen = () => events.filter((e) => e.event_type === 'first_step_seen').length
    assert.equal(seen(), 1)
    await click('قدم بعدی')
    await click('نمایش همهٔ جواب‌ها')
    assert.equal(turns.length, 1)
    assert.equal(await p.getByText('جواب نهایی').count(), 2)
    await p.getByText('این مرحله رو بیشتر توضیح بده').nth(1).click()
    await p.waitForTimeout(360)
    assert.deepEqual(turns.at(-1).focus, { message_id: 'a1', question_id: 'q1', step_id: 's2' })
    assert.equal(turns.at(-1).session_id, 'c')
    await click('اصلاح متن')
    await p.getByLabel('اصلاح متن عکس').fill('x + 2 = 10')
    await click('ارسال اصلاح')
    await p.waitForTimeout(380)
    assert.equal(turns.at(-1).correction_of, 'a1')
    assert(!turns.at(-1).attachment_id)
    assert.equal(uploads, 1)
    const tell = async (text) => {
      await p.getByRole('textbox', { name: 'پیام', exact: true }).fill(text)
      await click('ارسال')
    }
    mismatch = true
    holdNextTurn()
    await tell('جدول تناوبی')
    await checkSending('جدول تناوبی')
    await p.getByText('درس رو عوض کنیم؟').waitFor()
    await shot('mismatch')
    await click('برگشت به سؤال')
    assert.equal(await p.getByRole('textbox', { name: 'پیام', exact: true }).inputValue(), 'جدول تناوبی')
    await click('ارسال')
    await click('شیمی')
    await p.waitForTimeout(440)
    assert.equal(turns.at(-1).request_id, turns.at(-2).request_id)
    assert.equal(turns.at(-1).expected_revision, 2)
    assert.equal(turns.at(-1).session_id, 'c')
    const before = turns.length
    await tell('اتصال')
    await p.waitForTimeout(460)
    assert.equal(turns.length, before + 1)
    assert(requests.includes('/api/app/tutor/turns/' + turns.at(-1).request_id))
    const previous = seen()
    await p.reload()
    await p.getByText('قدم بعدی').last().waitFor()
    await p.waitForTimeout(360)
    assert.equal(seen(), previous)
    await thread.evaluate((el) => { el.scrollTop = 0 })
    holdNextTurn()
    await tell('سلام پاندا')
    await checkSending('سلام پاندا')
    await thread.getByText(/امروز چی رو با هم یاد بگیریم/).waitFor()
    const greeting = thread.getByRole('article', { name: 'پاندرابات' }).last()
    assert.equal(await greeting.getByRole('button').count(), 0)
    assert.equal(await thread.getByText('سلام پاندا', { exact: true }).count(), 1)
    await shot('greeting')
    await click('گفتگوی جدید')
    await p.getByText('سلام سارا!').last().waitFor()
    await shot('member')
    assert.equal(turns.length, before + 2)
    await p.getByRole('button', { name: session.title }).click()
    await checkChatMotion('normal')
    assert.equal(await p.getByRole('navigation').count(), 0)
    await click('بازگشت')
    await checkChatMotion('reverse')
    await p.getByRole('navigation').waitFor()
    await p.setViewportSize({ width: 360, height: 740 })
    await shot('member-small')
    const mic = p.getByRole('button', { name: 'ورودی صوتی' })
    assert.notEqual(await mic.evaluate((el) => getComputedStyle(el).backgroundColor), 'rgba(0, 0, 0, 0)')
    ambiguous = true
    holdNextTurn()
    await p.getByLabel('سؤال', { exact: true }).fill('درسم')
    await click('ارسال')
    await thread.waitFor()
    await shot('sending')
    await checkSending('درسم')
    await p.getByText('این سؤال برای کدوم درسه؟').waitFor()
    await click('شیمی')
    await p.waitForURL(/tutor\?session=/)
    assert.equal(turns.at(-1).manual_subject, 'شیمی')
    assert.equal(turns.at(-1).request_id, turns.at(-2).request_id)
    assert(!turns.at(-1).session_id)
    await shot('answer-small')
    assert(!JSON.stringify(events).includes('سارا'))
    assert(!JSON.stringify(events).includes('جدول تناوبی'))
    wall = true
    await tell('پیام اعتباری')
    await p.waitForTimeout(420)
    assert.equal(walls, 1)
    await click('بستن')
    assert.equal(await p.getByRole('textbox', { name: 'پیام', exact: true }).inputValue(), 'پیام اعتباری')
    await click('گفتگوی جدید')
    await p.getByLabel('گالری', { exact: true }).setInputFiles(filepath)
    rejected = true
    await click('ارسال')
    await p.getByText('عکس واضح‌تر بفرست').waitFor()
    await click('حذف عکس')
    assert.equal(await p.locator('img[alt="عکس انتخاب‌شده"]').count(), 0)
    ambiguous = false
    expire = true
    await p.getByLabel('سؤال', { exact: true }).fill('پیش‌نویس شخصی')
    await click('ارسال')
    await p.locator('input[type=tel]').waitFor()
    const count = turns.length
    user.id = 'another'
    user.display_name = 'مریم'
    await p.locator('input[type=tel]').fill('09121234568')
    await click('دریافت کد تأیید')
    await p.getByText('کد تأیید رو وارد کن').waitFor()
    await p.keyboard.type('12345')
    await p.getByText('سلام مریم!').filter({ visible: true }).first().waitFor()
    assert.equal(await p.getByLabel('سؤال', { exact: true }).inputValue(), '')
    assert.equal(turns.length, count)
    assert.deepEqual(errors, [])
    await p.getByRole('link', { name: 'آزمون', exact: true }).click()
    await p.getByText('آزمون‌ها').waitFor()
    await p.getByText('امتحان نهایی', { exact: true }).waitFor()
    await p.waitForFunction(() => getComputedStyle(document.querySelector('.ta-toast')).opacity === '0')
    await shot('exams')
    await p.getByRole('link', { name: 'پاندرابات', exact: true }).click()
    await p.getByText('سلام مریم!').filter({ visible: true }).first().waitFor()
    await p.evaluate(() => localStorage.removeItem('auth.token'))
    await p.goto(origin + '/app/exams?target=stage')
    await p.locator('input[type=tel]').fill('09121234568')
    await click('دریافت کد تأیید')
    await p.getByText('کد تأیید رو وارد کن').waitFor()
    await p.keyboard.type('12345')
    await p.waitForURL(origin + '/app/exams?target=stage')
    assert.equal(turns.length, count)
    await p.goto(origin + '/app/home?b=none')
    await p.getByText('سلام مریم!').filter({ visible: true }).first().waitFor()
    assert.equal(await p.getByRole('navigation').count(), 0)
    assert.deepEqual(errors, [])
    console.log(
      'PASS: guest, OTP, grades, photo, cards, revisions, retries, history, 402, 401, account change',
    )
  } catch (e) {
    console.log(p.url(), await p.locator('body').innerText(), errors)
    await shot('failure')
    throw e
  } finally {
    releaseTurn?.()
    await p.close()
    await browser.close()
  }
}
async function main() {
  process.env.VITE_API_BASE = origin
  process.env.VITE_FINAL_EXAM_ENABLED = 'true'
  const { createServer } = await import('vite')
  const server = await createServer({
    server: { host: '127.0.0.1', port, strictPort: true, open: false },
  })
  try {
    await server.listen()
    await run()
  } finally {
    await server.close()
  }
}
main().catch((e) => {
  console.error(e)
  process.exitCode = 1
})
