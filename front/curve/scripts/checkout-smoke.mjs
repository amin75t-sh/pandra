// Run with pnpm run test:checkout. All APIs are fixtures. No gateway is contacted.
import assert from 'node:assert/strict'
import { chromium } from 'playwright-core'
import { createServer } from 'vite'

const origin = 'http://127.0.0.1:5195'
const plans = [1, 6].flatMap((months) => ['starter', 'pro'].map((tier, i) => ({
  id: tier + months,
  key: `${tier}_${months}m`,
  title_fa: i ? 'پرو' : 'شروع',
  duration_days: months * 30,
  price_rials: (i ? 2490000 : 1990000) * months,
  period_credits: (i ? 200 : 100) * months,
  limits: {},
})))

async function check(browser) {
  const page = await browser.newPage({
    viewport: { width: 360, height: 722 }, isMobile: true, hasTouch: true, serviceWorkers: 'block',
  })
  page.setDefaultTimeout(10000)
  await page.addInitScript(() => localStorage.setItem('auth.token', 'fixture'))
  const orders = []
  await page.route('**/*', (route) => {
    const req = route.request()
    const url = new URL(req.url())
    if (url.origin !== origin) return route.abort()
    if (!url.pathname.startsWith('/api/')) return route.continue()
    let json = {}
    if (url.pathname.endsWith('/auth/me')) json = { id: 'user', is_complete: true, grade: '12' }
    if (url.pathname.endsWith('/billing/me')) {
      json = {
        credits: { balance: 42 }, plan: { key: 'free', ends_at: null },
        features: { 'tutor.message': { label_fa: 'چت', credit_price: 3 } },
      }
    }
    if (url.pathname.endsWith('/billing/plans')) {
      json = {
        plans, gateways: ['bazaar'], dynamic_discount: true,
        credit_packs: [{ id: 'bag', title_fa: 'بسته', credits: 90, price_rials: 880000 }],
      }
    }
    if (url.pathname.endsWith('/discount/validate')) {
      const { code, plan_id } = req.postDataJSON()
      json = code === 'SAVE' && plan_id === 'pro1'
        ? { valid: true, code, discount_rials: 1000000, final_price_rials: 1490000 }
        : { valid: false, code, message: 'کد نامعتبر' }
    }
    if (url.pathname.endsWith('/billing/checkout')) {
      orders.push(req.postDataJSON())
      json = { redirect_url: 'pandra://purchase?sku=fixture' }
    }
    return route.fulfill({ json })
  })

  const button = (name) => page.getByRole('button', { name, exact: true })
  const code = page.getByRole('textbox', { name: 'کد تخفیف' })
  const link = page.getByRole('link', { name: 'پرداخت با کافه‌بازار' })
  await page.goto(origin + '/app/plans')
  await button('بامبو چیه؟').waitFor()
  await page.evaluate(() => document.fonts.ready)
  // Geometry of the 360 × 722 checkout frame, in CSS pixels.
  const cards = page.getByRole('radiogroup').locator('label')
  const first = await cards.first().boundingBox()
  assert.deepEqual(first, { x: 16, y: 249, width: 328, height: 75 })
  assert.equal((await cards.nth(1).boundingBox()).y - first.y - first.height, 12)
  await button('بامبو چیه؟').click()
  await page.getByRole('dialog').getByText(/3 بامبو/).waitFor()
  assert.equal((await button('فهمیدم').boundingBox()).width, 282)
  await button('فهمیدم').click()
  await page.getByRole('radio', { name: /پرو/ }).check()
  await button('پرداخت 249,000 تومان').waitFor()
  await code.fill('BAD')
  await code.press('Enter')
  await page.getByText('کد نامعتبر').waitFor()
  await code.fill('SAVE')
  await button('اعمال').click()
  const pay = button('پرداخت 149,000 تومان')
  await pay.waitFor()
  assert.deepEqual(await pay.boundingBox(), { x: 16, y: 666, width: 328, height: 40 })
  assert.equal((await code.boundingBox()).width, 255)
  await button('حذف').click()
  assert.equal((await code.boundingBox()).width, 253)
  await button('پرداخت 249,000 تومان').waitFor()
  await code.fill('SAVE')
  await code.press('Enter')
  await button('پرداخت 149,000 تومان').click()
  await link.waitFor()
  assert.equal(await link.getAttribute('href'), 'pandra://purchase?sku=fixture')
  assert.deepEqual(orders[0], { channel: 'bazaar', plan_id: 'pro1', discount_code: 'SAVE' })

  await button('شش ماهه').click()
  await button('پرداخت 1,494,000 تومان').waitFor()
  assert.equal(await code.inputValue(), '')
  assert.equal(await link.count(), 0)
  await page.setViewportSize({ width: 320, height: 500 })
  await button('فقط بامبو').click()
  await button('پرداخت 88,000 تومان').click()
  await link.waitFor()
  assert.deepEqual(orders[1], { channel: 'bazaar', credit_pack_id: 'bag' })
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
}

const server = await createServer({
  server: { host: '127.0.0.1', port: 5195, strictPort: true, open: false },
  define: {
    'import.meta.env.VITE_API_BASE': JSON.stringify(origin),
    'import.meta.env.VITE_APP_CHANNEL': JSON.stringify('bazaar'),
  },
})
try {
  await server.listen()
  const browser = await chromium.launch({ channel: 'chrome', headless: true })
  try {
    await check(browser)
    console.log('Checkout smoke test passed')
  } finally {
    await browser.close()
  }
} finally {
  await server.close()
}
