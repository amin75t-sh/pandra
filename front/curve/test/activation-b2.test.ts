import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const read = (p: string) => readFileSync(new URL(p, import.meta.url), 'utf8')
const notice = read('../src/pages/Home/components/FreeCreditNotice.tsx')
const home = read('../src/pages/Home/HomePage.tsx')
const tutor = read('../src/pages/Tutor/TutorPage.tsx')
const analytics = read('../src/shared/api/analyticsApi.ts')
const settingsList = read('../src/pages/Profile/components/SettingsList.tsx')

test('home renders the welcome gift notice from real ledger facts', () => {
  assert.match(home, /<FreeCreditNotice \/>/)
  assert.match(notice, /بامبو گرفتی/)
  assert.match(notice, /از ماه بعد، هر ماه/)
  assert.match(notice, /اولین سؤالم رو بپرسم/)
  assert.match(notice, /credit\.welcome\.granted/)
  assert.match(notice, /credit\.monthly\.granted/)
  assert.match(notice, /بامبو به موجودیت اضافه شد/)
  assert.match(notice, /trackEvent\('welcome_gift_seen'\)/)
  // Seen flags make the message one-time; visits/notifications never grant.
  assert.match(notice, /ta\.welcomeGiftSeen\./)
  assert.match(notice, /ta\.monthlyTopUpSeen\./)
  assert.ok(!notice.includes('ensure_free') && !notice.includes('/billing/checkout'))
})

test('welcome copy uses the live balance and price, not a fixed question count', () => {
  assert.match(notice, /موجودی فعلی/)
  assert.match(notice, /هزینهٔ هر سؤال/)
  assert.match(notice, /useBillingMe/)
  // No promise like «۳۰ سؤال».
  assert.ok(!/۳۰\s*سؤال|30\s*سؤال/.test(notice))
})

test('tutor empty chat inserts a subject-matched editable sample without sending', () => {
  assert.match(tutor, /قرابت معنایی رو با یک مثال برام توضیح بده/)
  assert.match(tutor, /function sampleQuestionFor/)
  assert.match(tutor, /insertOnly: true/)
  assert.match(tutor, /if \(qa\.insertOnly\)[\s\S]{0,120}updateDraft\(qa\.prompt\)/)
})

test('tutor shows follow-up chips with got-answer and records the events', () => {
  assert.match(tutor, /جوابم رو گرفتم/)
  assert.match(tutor, /یه مثال دیگه بزن/)
  assert.match(tutor, /این بخش رو ساده‌تر بگو/)
  assert.match(tutor, /trackEvent\('got_answer'/)
  assert.match(tutor, /trackEvent\('tutor_entered'\)/)
  assert.match(tutor, /answer_display_started/)
  assert.match(tutor, /answer_display_completed/)
  assert.match(tutor, /send_error/)
  assert.ok(analytics.includes("'welcome_gift_seen'"))
})

test('composer shows the cost of this action and the current balance before sending', () => {
  assert.match(tutor, /هزینهٔ این/)
  assert.match(tutor, /مانده:/)
  assert.match(tutor, /بامبوی کافی نداری/)
  assert.match(tutor, /useBambooPrice\('tutor\.message'\)/)
  assert.match(tutor, /useBambooPrice\('tutor\.image_read'\)/)
  assert.match(tutor, /useBambooBalance\(\)/)
})


test('SMS marketing consent is an independent settings toggle', () => {
  assert.match(settingsList, /پیامک پیشنهادها و یادآوری‌ها/)
  assert.match(settingsList, /رضایت پیامکی جداست/)
  assert.match(settingsList, /getSmsConsent/)
  assert.match(settingsList, /setSmsConsent/)
  assert.match(analytics, /\/api\/app\/marketing\/sms-consent/)
})

test('post-answer feedback survey is offered after got-answer', () => {
  assert.match(tutor, /بعد از جواب اولت چی شد؟/)
  assert.match(tutor, /متن سخت خونده می‌شد/)
  assert.match(tutor, /جواب کمک نکرد/)
  assert.match(tutor, /بامبو کافی نبود/)
  assert.match(tutor, /خطا دیدم/)
  assert.match(tutor, /submitAnswerFeedback/)
})

test('server-side gift-seen flag prevents re-showing on another device', () => {
  assert.match(notice, /credit\.welcome\.seen/)
})
