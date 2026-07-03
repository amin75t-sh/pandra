import { toEn } from './faDigits'

/**
 * Normalize an Iranian mobile number to canonical +989xxxxxxxxx, or null if
 * invalid. Mirrors the backend's normalize_phone so client validation matches.
 */
export function normalizePhone(raw: string): string | null {
  if (!raw) return null
  const s = toEn(raw).trim()
  const intl = s.startsWith('00')
  let digits = s.replace(/\D/g, '')
  if (intl) digits = digits.slice(2)

  let national = digits
  if (digits.startsWith('98')) national = digits.slice(2)
  else if (digits.startsWith('0')) national = digits.slice(1)

  return /^9\d{9}$/.test(national) ? '+98' + national : null
}

export const isValidPhone = (raw: string): boolean => normalizePhone(raw) !== null
