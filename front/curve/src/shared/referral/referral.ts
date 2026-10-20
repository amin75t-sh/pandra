/**
 * Referral helpers: `?ref=` capture, the 30-day stored code, and display copy.
 * Pure helpers are importable under Node (scripts/api-mapping-check.ts).
 */
import { toFa } from '../../utils/faDigits.ts'
import {
  saveReferralCode,
  getReferralCode,
  clearReferralCodeStorage,
} from '../../utils/storage.ts'
import type { ReferralStatus } from '../api/referralApi'

const REF_RE = /^[A-Z0-9]{4,12}$/
const FRESH_MS = 30 * 24 * 60 * 60 * 1000

/** `?ref=ali7k2` -> `ALI7K2`; anything malformed -> null. */
export function parseReferralParam(search: string): string | null {
  const raw = new URLSearchParams(search).get('ref')
  if (raw == null) return null
  const code = raw.trim().toUpperCase()
  return REF_RE.test(code) ? code : null
}

export const isReferralFresh = (savedAt: number, now: number): boolean =>
  now - savedAt < FRESH_MS

/** Remember a code from the landing URL (the last valid link wins). */
export function captureReferral(search: string, now: number = Date.now()): void {
  const code = parseReferralParam(search)
  if (code) saveReferralCode(JSON.stringify({ code, at: now }))
}

/** The stored code if still fresh; a stale or corrupt value is cleared. */
export function pendingReferralCode(now: number = Date.now()): string | null {
  const raw = getReferralCode()
  if (raw == null) return null
  try {
    const v = JSON.parse(raw) as { code?: unknown; at?: unknown }
    if (
      typeof v.code === 'string' && REF_RE.test(v.code) &&
      typeof v.at === 'number' && isReferralFresh(v.at, now)
    ) {
      return v.code
    }
  } catch {
    /* corrupt — fall through to clear */
  }
  clearReferralCodeStorage()
  return null
}

export const clearReferralCode = (): void => clearReferralCodeStorage()

/** Shows the bamboo actually earned (0 past the monthly cap -> no amount). */
export function referralStatusLabel(status: ReferralStatus, bamboo: number): string {
  if (status === 'pending') return 'هنوز سطح ۱'
  const base = status === 'subscribed' ? 'اشتراک خرید' : 'سطح ۲'
  return bamboo > 0 ? `${base} · +${toFa(bamboo)}` : base
}

export const referralShareText = (link: string): string =>
  `من با پاندرابات درس می‌خونم. با این لینک ثبت‌نام کن، ۳۰ بامبو هدیه می‌گیری: ${link}`
