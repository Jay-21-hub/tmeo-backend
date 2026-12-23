import { describe, expect, it } from 'vitest'
import { paymentErrorMessage } from './paymentError'

describe('payment error feedback', () => {
  it('distinguishes expired sessions and denied permission', () => {
    expect(paymentErrorMessage({ response: { status: 401 } })).toMatch(/session has expired/i)
    expect(paymentErrorMessage({ response: { status: 403 } })).toMatch(/do not have permission/i)
  })

  it('gives safe recovery guidance for rejected and uncertain results', () => {
    expect(paymentErrorMessage({ response: { status: 400, data: { detail: 'internal traceback' } } })).toMatch(/request was rejected/i)
    expect(paymentErrorMessage(new Error('socket reset'))).toMatch(/check this violation’s status in Pending Violations or Digital Tickets/i)
    expect(paymentErrorMessage(new Error('socket reset'))).toMatch(/do not submit payment again until its status is confirmed/i)
    expect(paymentErrorMessage(new Error('socket reset'))).not.toContain('socket reset')
  })
})
