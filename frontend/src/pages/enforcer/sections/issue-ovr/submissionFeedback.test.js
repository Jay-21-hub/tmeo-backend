import { describe, expect, it } from 'vitest'
import { isUncertainSubmission, submissionFailureMessage } from './submissionFeedback'

describe('Issue OVR submission feedback', () => {
  it('distinguishes expired session and permission denial without server details', () => {
    expect(submissionFailureMessage({ response: { status: 401, data: { detail: 'secret token data' } } })).toContain('session has expired')
    expect(submissionFailureMessage({ response: { status: 403, data: { detail: 'private detail' } } })).toContain('not permitted')
    expect(submissionFailureMessage({ response: { status: 401, data: { detail: 'secret token data' } } })).not.toContain('secret')
  })

  it('distinguishes server rejection from uncertain network/server outcomes', () => {
    expect(submissionFailureMessage({ response: { status: 400 } })).toContain('could not accept')
    expect(submissionFailureMessage(new Error('timeout'))).toContain('may have reached the server')
    expect(submissionFailureMessage({ response: { status: 503 } })).toContain('protected against duplicates')
    expect(isUncertainSubmission(new Error('timeout'))).toBe(true)
    expect(isUncertainSubmission({ response: { status: 503 } })).toBe(true)
    expect(isUncertainSubmission({ response: { status: 409 } })).toBe(false)
  })
})
