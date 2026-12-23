import { describe, expect, it } from 'vitest'
import { loginFailureMessage } from './loginFeedback'

describe('login failure messages', () => {
  it('keeps credential and account-state failures generic', () => {
    const invalid = loginFailureMessage({ response: { status: 400 } })
    expect(loginFailureMessage({ response: { status: 401 } })).toBe(invalid)
    expect(loginFailureMessage({ response: { status: 403 } })).toBe(invalid)
    expect(invalid).not.toMatch(/account exists|separated|inactive/i)
  })

  it('distinguishes throttling, connectivity, and service failures safely', () => {
    expect(loginFailureMessage({ response: { status: 429 } })).toContain('Too many sign-in attempts')
    expect(loginFailureMessage(new Error('network'))).toContain('Check your connection')
    expect(loginFailureMessage({ response: { status: 503 } })).toContain('temporarily unavailable')
  })
})
