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
