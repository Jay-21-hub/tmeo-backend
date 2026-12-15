// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, renderHook, screen, waitFor } from '@testing-library/react'
import api from '../../../../services/api'
import { ToastProvider } from '../../../../context/ToastContext'
import AssessmentForm from '../AssessmentForm'
import { AssessmentStep4 } from './AssessmentFormSteps'
import useAcknowledgment from './useAcknowledgment'
import { openAssessment, recoverAssessment, remember, settlementDraft, rememberConfirmation, confirmationPointer, paymentWorkflow, reviewEnabled } from './assessmentSession'

vi.mock('../../../../services/api', () => ({ default: { get: vi.fn(), post: vi.fn(), patch: vi.fn() } }))
const doc = {
  violation_id: 7, revision: 1, reference: '40dca693-08ae-46b4-9014-6de2ef6bf592', status: 'current',
  amount_received: '500.00', generated_at: '2026-01-01T18:04:05Z', or_number: 'TEST-1',
  motorist_name: 'Test Motorist', plate_number: 'TEST', ovr_number: 'OVR-1', print_confirmed: false,
}
const ticket = {
  id: 7, status: 'processing', locked_by_id: 9, updated_at: doc.generated_at, penalty_amount: '500.00',
  violator_name: doc.motorist_name, ovr_number: doc.ovr_number, plate_number: doc.plate_number,
  source: 'enforcer_ovr', resumeReview: true, items: [], date_issued: doc.generated_at,
}
const confirmed = { ...doc, print_requested: true, print_confirmed: true }
const checks = () => screen.getAllByRole('checkbox')
const click = async text => fireEvent.click(await screen.findByText(text))
const mount = slip => render(<ToastProvider><AssessmentForm acknowledgmentEnabled actorId={9}
  violationData={{ ...ticket, slip }} /></ToastProvider>)

beforeEach(() => {
  vi.resetAllMocks()
  sessionStorage.clear()
  HTMLDialogElement.prototype.showModal = function () { this.open = true }
  HTMLDialogElement.prototype.close = function () { this.open = false }
  api.get.mockImplementation(async path => ({ data: path.includes('acknowledgments') ? confirmed : [] }))
})
afterEach(cleanup)

it('keeps legacy confirmation available without the acknowledgment section', () => {
  const confirm = vi.fn()
  render(<AssessmentStep4 selectedTypes={[]} form={{ or_number: '' }} formatCurrency={String} onConfirmPayment={confirm} />)
  fireEvent.click(screen.getByText(/Confirm Payment/))
  expect(confirm).toHaveBeenCalledOnce()
  expect(screen.queryByText('Payment Acknowledgment')).toBeNull()
})

it('rejects failed claims, stale owners and already paid records', async () => {
  api.patch.mockRejectedValueOnce(new Error('conflict'))
  await expect(openAssessment(9, { id: 7 }, true)).rejects.toThrow()
  for (const data of [{ ...ticket, locked_by_id: 12 }, { ...ticket, status: 'paid' }]) {
    api.patch.mockResolvedValueOnce({ data })
    await expect(openAssessment(9, { id: 7 }, true)).rejects.toThrow()
  }
  expect(api.get).not.toHaveBeenCalled()
})

it('recovers only the owned ticket and current printed slip, never attestations', async () => {
  remember(9, { key: 'synthetic-key' })
  api.get.mockResolvedValueOnce({ data: { id: 7 } }).mockResolvedValueOnce({ data: ticket })
  const restored = await recoverAssessment(9)
  expect(restored.slip).toEqual(confirmed)
  expect(await recoverAssessment(10)).toBeNull()
  mount(restored.slip)
  await screen.findByText('Printing confirmed')
  expect(checks().every(c => !c.checked && !c.matches(':disabled'))).toBe(true)
  expect(screen.getByText('TEST-1')).toBeTruthy()
  expect(JSON.stringify(sessionStorage)).not.toContain('TEST-1')
})

it('returns to Review, checks printing on the server and enables settlement only after both checks', async () => {
  mount(doc)
  expect(checks().every(c => c.matches(':disabled'))).toBe(true)
  api.get.mockResolvedValueOnce({ data: doc })
  await click('Preview')
  await click('Close')
  await screen.findByText('Printing confirmed')
  expect(screen.getByText(doc.reference)).toBeTruthy()
  expect(screen.getByText(doc.or_number)).toBeTruthy()
  for (const c of checks()) await act(async () => fireEvent.click(c))
  expect(screen.getByText(/Both checks complete/)).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Verify and Confirm Payment' }).disabled).toBe(false)
  expect(api.post).not.toHaveBeenCalled()
})

it('invalidates a slip on receipt edit and clears the earlier checks', async () => {
  mount(confirmed)
  for (const c of checks()) await act(async () => fireEvent.click(c))
  api.post.mockResolvedValueOnce({ data: { ...doc, status: 'invalidated' } })
  fireEvent.click(screen.getByLabelText('Edit Payment Details'))
  fireEvent.change(document.getElementById('or_number'), { target: { value: 'NEW' } })
  await click(/Next: Review/)
  await screen.findByText('Slip outdated')
  expect(api.post.mock.calls[0][0]).toContain('/invalidate/')
  expect(checks().every(c => !c.checked && c.matches(':disabled'))).toBe(true)
  expect(screen.queryByText(doc.reference)).toBeNull()
})

it('prepares the existing ticket and generates a slip only once', async () => {
  mount(null)
  fireEvent.click(screen.getByLabelText('Edit Payment Details'))
  fireEvent.change(document.getElementById('or_number'), { target: { value: 'TEST-1' } })
  await click(/Next: Review/)
  api.post.mockResolvedValueOnce({ data: ticket }).mockResolvedValueOnce({ data: doc })
  const button = screen.getByText('Generate Acknowledgment Slip')
  fireEvent.click(button)
  fireEvent.click(button)
  await screen.findByText('Close')
  expect(api.post).toHaveBeenCalledTimes(2)
  expect(api.post.mock.calls[0][1].violation_id).toBe(7)
  expect(api.post.mock.calls[1][1].expected_updated_at).toBe(ticket.updated_at)
})

it('reuses walk-in preparation and generation keys after lost responses', async () => {
  const { result } = renderHook(() => useAcknowledgment(null, 9, true))
  const run = () => act(() => result.current.generate({ plate_number: 'TEST' }, doc.or_number, '', 500))
  api.post.mockRejectedValueOnce(new Error('lost')).mockResolvedValueOnce({ data: ticket })
    .mockRejectedValueOnce(new Error('lost')).mockResolvedValueOnce({ data: doc })
  await run()
  await run()
  await run()
  expect(api.post.mock.calls[0]).toEqual(api.post.mock.calls[1])
  expect(api.post.mock.calls[2]).toEqual(api.post.mock.calls[3])
  expect(result.current.prepared.id).toBe(7)
  expect(result.current.doc.reference).toBe(doc.reference)
  expect(JSON.stringify(sessionStorage)).not.toContain(doc.or_number)
})

it('prepares only complete signed confirmation envelopes', () => {
  expect(settlementDraft(doc, true, true, 'key')).toBeNull()
  expect(settlementDraft(confirmed, true, false, 'key')).toBeNull()
  expect(settlementDraft(confirmed, true, true, 'key').acknowledgment).toEqual({
    request_id: 'key', revision: 1, reference: doc.reference, treasury_verified: true, signed_slip_verified: true,
  })
})

it('blocks a different revision on refocus', async () => {
  mount(confirmed)
  api.get.mockResolvedValueOnce({ data: { ...confirmed, revision: 2 } })
  fireEvent.focus(window)
  await waitFor(() => expect(screen.getByRole('alert')).toBeTruthy())
  expect(screen.queryByText(doc.reference)).toBeNull()
})


const paid = { ...ticket, status: 'paid', locked_by_id: null, ticket_number: 'TKT-000007',
  assessment: { date_paid: '2026-01-02', amount_paid: '500.00', or_number: doc.or_number } }

async function startConfirmation() {
  mount(confirmed)
  await screen.findByText('Printing confirmed')
  expect(screen.getByRole('button', { name: 'Verify and Confirm Payment' }).disabled).toBe(true)
  for (const c of checks()) fireEvent.click(c)
  await click('Verify and Confirm Payment')
  fireEvent.click(screen.getByRole('button', { name: 'Confirm Payment', exact: true }))
}

it('settles only through the existing endpoint with the current proof and server amount', async () => {
  api.post.mockResolvedValueOnce({ data: paid })
  await startConfirmation()
  await screen.findByText('Payment Successful')
  const [path, payload] = api.post.mock.calls[0]
  expect(path).toBe('/api/violations/7/confirm-payment/')
  expect(payload.amount_paid).toBe('500.00')
  expect(payload.acknowledgment).toMatchObject({ reference: doc.reference, revision: 1,
    treasury_verified: true, signed_slip_verified: true })
  expect(confirmationPointer(9).key).toBe(payload.acknowledgment.request_id)
})

it('recovers a lost payment response from its original confirmation key', async () => {
  api.post.mockRejectedValueOnce(new Error('lost response'))
  api.get.mockImplementation(async path => ({ data: path.includes('confirm-payment') ? paid : [] }))
  await startConfirmation()
  await screen.findByText('Payment Successful')
  const [, payload] = api.post.mock.calls[0]
  expect(api.get).toHaveBeenCalledWith('/api/violations/7/confirm-payment/', { params: { request_id: payload.acknowledgment.request_id } })
  expect(api.post).toHaveBeenCalledTimes(1)
})

it('restores a committed payment after refresh using only the persisted identifiers', async () => {
  rememberConfirmation(9, { id: 7, reference: doc.reference, key: 'test-key' })
  api.get.mockResolvedValueOnce({ data: paid })
  const restored = await recoverAssessment(9)
  expect(restored).toMatchObject({ status: 'paid', recoveredPayment: true, id: 7 })
  expect(api.post).not.toHaveBeenCalled()
  expect(JSON.stringify(sessionStorage)).not.toContain(doc.or_number)
})

it('rejects a mismatched server and frontend rollout configuration', async () => {
  api.get.mockResolvedValueOnce({ data: { acknowledgments_required: !reviewEnabled } })
  await expect(paymentWorkflow()).rejects.toThrow('configuration mismatch')
  api.get.mockResolvedValueOnce({ data: { acknowledgments_required: reviewEnabled } })
  await expect(paymentWorkflow()).resolves.toBe(reviewEnabled)
})


it('retains the assessment and clears verification after a definite rejected settlement', async () => {
  api.post.mockRejectedValueOnce({ response: { status: 400, data: { detail: 'Receipt changed' } } })
  api.get.mockImplementation(async path => {
    if (path.includes('confirm-payment')) throw { response: { status: 404 } }
    return { data: path.includes('acknowledgments') ? confirmed : [] }
  })
  await startConfirmation()
  await waitFor(() => expect(confirmationPointer(9)).toBeNull())
  await waitFor(() => expect(checks().every(c => !c.checked)).toBe(true))
  expect(screen.queryByText('Payment Successful')).toBeNull()
  expect(screen.getByText(doc.or_number)).toBeTruthy()
})

it('reuses the same confirmation request when an unknown response must be retried', async () => {
  api.post.mockRejectedValueOnce(new Error('timeout')).mockResolvedValueOnce({ data: paid })
  api.get.mockImplementation(async path => {
    if (path.includes('confirm-payment')) throw { response: { status: 404 } }
    return { data: path.includes('acknowledgments') ? confirmed : [] }
  })
  await startConfirmation()
  await screen.findByText('Check Payment Result')
  await waitFor(() => expect(screen.getByRole('button', { name: 'Verify and Confirm Payment' }).disabled).toBe(false))
  await click('Verify and Confirm Payment')
  fireEvent.click(screen.getByRole('button', { name: 'Confirm Payment', exact: true }))
  await screen.findByText('Payment Successful')
  expect(api.post.mock.calls[0]).toEqual(api.post.mock.calls[1])
})
