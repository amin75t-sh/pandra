import { toFa } from './faDigits.ts'

/**
 * Backend timestamps are naive UTC (no trailing `Z`), which `new Date()` would
 * otherwise read as local time and shift by the timezone offset. Append the
 * marker when it's missing so "۲ دقیقه پیش" doesn't read as "۳ ساعت پیش".
 */
export function parseUtc(iso: string): Date {
  const hasZone = /(?:Z|[+-]\d{2}:?\d{2})$/.test(iso)
  return new Date(hasZone ? iso : `${iso}Z`)
}

/** `"12:40"` in Persian digits, in Tehran time. */
export function timeFa(iso: string): string {
  return new Intl.DateTimeFormat('fa-IR', {
    hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Tehran', hour12: false,
  }).format(parseUtc(iso))
}

/**
 * Human-readable age of a timestamp: «اکنون», «۱۰ دقیقه پیش», «امروز، ۱۲:۴۰»,
 * «دیروز، ۱۹:۳۰», then the Persian date for anything older.
 */
export function relativeFa(iso: string, now: Date = new Date()): string {
  const then = parseUtc(iso)
  const diffMs = now.getTime() - then.getTime()
  const diffMinutes = Math.floor(diffMs / 60_000)

  if (diffMinutes < 1) return 'اکنون'
  if (diffMinutes < 60) return `${toFa(diffMinutes)} دقیقه پیش`

  // Compare calendar days in Tehran, not raw elapsed hours — 23:30 → 00:30 is
  // "دیروز", not "۱ ساعت پیش".
  const dayKey = (d: Date) =>
    new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Tehran' }).format(d)
  const today = dayKey(now)
  const yesterday = dayKey(new Date(now.getTime() - 86_400_000))
  const thenDay = dayKey(then)

  if (thenDay === today) return `امروز، ${timeFa(iso)}`
  if (thenDay === yesterday) return `دیروز، ${timeFa(iso)}`

  return new Intl.DateTimeFormat('fa-IR-u-ca-persian', {
    day: 'numeric', month: 'long', timeZone: 'Asia/Tehran',
  }).format(then)
}

/** Today's date as Persian text: «پنج‌شنبه، ۵ مرداد». Uses the built-in
 * Persian (Jalali) calendar via Intl — no dependency. */
export function todayFa(d: Date = new Date()): string {
  const weekday = new Intl.DateTimeFormat('fa-IR', {
    weekday: 'long', timeZone: 'Asia/Tehran',
  }).format(d)
  const dayMonth = new Intl.DateTimeFormat('fa-IR-u-ca-persian', {
    day: 'numeric', month: 'long', timeZone: 'Asia/Tehran',
  }).format(d)
  return `${weekday}، ${dayMonth}`
}
