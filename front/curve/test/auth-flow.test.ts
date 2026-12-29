import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { gradeChoices } from '../src/pages/Home/homeActions.ts'

const read = (p: string) => readFileSync(new URL(p, import.meta.url), 'utf8')
const sheet = read('../src/shared/entry/AuthSheet.tsx')
const authApi = read('../src/shared/api/authApi.ts')

test('gradeChoices exposes all 12 grades with server state and requires_field only for 10-12', () => {
  const allFallback = gradeChoices({ primary_grades: [] })
  assert.equal(allFallback.length, 12)
  assert.deepEqual(
    allFallback.map((g) => g.label),
    ['اول', 'دوم', 'سوم', 'چهارم', 'پنجم', 'ششم', 'هفتم', 'هشتم', 'نهم', 'دهم', 'یازدهم', 'دوازدهم'],
  )
  assert.ok(allFallback.every((g) => g.state === 'retry'))

  const mixed = gradeChoices({
    primary_grades: ['5'],
    grades: [
      { grade: 4, label: 'چهارم', state: 'retry', requires_field: false },
      { grade: 5, label: 'پنجم', state: 'available', requires_field: false },
      { grade: 8, label: 'هشتم', state: 'interest', requires_field: false },
      { grade: 10, label: 'دهم', state: 'available', requires_field: true },
    ],
  })
  assert.equal(mixed[3].state, 'retry')
  assert.equal(mixed[4].state, 'available')
  assert.equal(mixed[4].requires_field, false)
  assert.equal(mixed[7].state, 'interest')
  assert.equal(mixed[9].state, 'available')
  assert.equal(mixed[9].requires_field, true)
})

test('AuthSheet implements phone -> otp -> profile gate, retry vs interest separation, and referral ordering', () => {
  assert.match(sheet, /const step = token \? \(user \? 'profile' : 'retry'\) : attempt \? 'otp' : 'phone'/)
  assert.match(sheet, /verifyOtp\(normalizePhone\(phone\)!, value, activeVisit\(\)\?\.token\)/)
  assert.match(sheet, /else if \(!grades \|\| grade\?\.state === 'retry'\) \{[\s\S]*retry\(\(n\) => n \+ 1\)/)
  assert.match(sheet, /else if \(grade\?\.state === 'interest'\) \{[\s\S]*await registerGradeInterest\(grade\.grade\)/)
  assert.match(sheet, /field: grade\.requires_field \? field : null/)
  assert.match(sheet, /saveProfileWithCachePolicy/)

  // Referral check & claim run before profile save and clear after completion.
  const checkIdx = sheet.indexOf('await checkReferral(invite)')
  const claimIdx = sheet.indexOf('await claimReferral(invite)')
  const saveIdx = sheet.indexOf('saveProfileWithCachePolicy(')
  const clearIdx = sheet.indexOf('clearReferralCode()', saveIdx)
  assert.ok(checkIdx > 0 && claimIdx > checkIdx && saveIdx > claimIdx && clearIdx > saveIdx)
})

test('authApi sends visit_token on verifyOtp and bearer on grade-interest', () => {
  assert.match(authApi, /export const registerGradeInterest = \(grade: number\) =>[\s\S]*'\/api\/auth\/grade-interest'/)
  assert.match(authApi, /Authorization: 'Bearer ' \+ getToken\(\)/)
  assert.match(authApi, /verifyOtp = \(phone: string, code: string, visit_token\?: string\)/)
  assert.match(authApi, /JSON\.stringify\(\{ phone, code, visit_token \}\)/)
})
