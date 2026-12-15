import api from '../../../../services/api'
import { currentAcknowledgment } from '../../../../services/acknowledgments'

// Opt-in is only accepted when the server independently requires the workflow.
export const reviewEnabled = import.meta.env.VITE_PAYMENT_ACKNOWLEDGMENTS_ENABLED === 'true'

const slot = actor => 'assessment:resume:' + actor
const confirmationSlot = actor => 'assessment:confirmation:' + actor
const confirmPath = id => `/api/violations/${encodeURIComponent(id)}/confirm-payment/`
export async function paymentWorkflow() {
  const { data } = await api.get('/api/violations/payment-workflow/')
  if (typeof data?.acknowledgments_required !== 'boolean') throw new Error('Unknown payment workflow')
  if (data.acknowledgments_required !== reviewEnabled) throw new Error('Payment workflow configuration mismatch')
  return data.acknowledgments_required
}
export function confirmationPointer(actor) {
  const raw = sessionStorage.getItem(confirmationSlot(actor))
  if (raw === null) return null
  try {
    const pointer = JSON.parse(raw)
    if (Number.isSafeInteger(pointer?.id) && pointer.id > 0 && typeof pointer.key === 'string' && typeof pointer.reference === 'string') return pointer
  } catch { /* Do not silently discard a possibly committed transaction. */ }
  return { invalid: true }
}
export const rememberConfirmation = (actor, pointer) => sessionStorage.setItem(confirmationSlot(actor), JSON.stringify(pointer))
export const forgetConfirmation = actor => sessionStorage.removeItem(confirmationSlot(actor))
export async function readConfirmation(id, key) {
  try {
    const { data } = await api.get(confirmPath(id), { params: { request_id: key } })
    if (data?.status !== 'paid' || data.id !== id) throw new Error('Invalid settlement response')
    return data
  } catch (error) {
    if (error.response?.status === 404) return null
    throw error
  }
}
export async function submitConfirmation(id, draft) {
  const { data } = await api.post(confirmPath(id), draft)
  if (data?.status !== 'paid' || data.id !== id) throw new Error('Invalid settlement response')
  return data
}
const preparation = key => '/api/violations/assessment-preparation/' + encodeURIComponent(key) + '/'
export const prepare = (key, payload) => api.post(preparation(key), payload).then(r => r.data)
export const remember = (actor, pointer) => sessionStorage.setItem(slot(actor), JSON.stringify(pointer))
export const forget = actor => sessionStorage.removeItem(slot(actor))

export function requireOwned(v, actor) {
  if (!v?.id || v.status !== 'processing' || v.locked_by_id !== actor || !v.updated_at) {
    throw new Error('Assessment ownership changed')
  }
  return v
}

export async function readCurrent(id) {
  try {
    return await currentAcknowledgment(id)
  } catch (error) {
    if (error.response?.status !== 404 || error.response.data?.detail !== 'Acknowledgment not found.') throw error
    return null
  }
}

export async function openAssessment(actor, item, enabled, restore = false) {
  const path = '/api/violations/' + item.id + '/'
  const response = restore || (item.status === 'processing' && item.locked_by_id === actor)
    ? await api.get(path) : await api.patch(path, { status: 'processing' })
  const ticket = requireOwned(response.data, actor)
  if (!enabled) return ticket
  const slip = await readCurrent(ticket.id)
  // Only a persisted document proves the earlier steps were completed.
  return { ...ticket, slip, resumeReview: !!slip }
}

export async function recoverAssessment(actor) {
  const confirmation = confirmationPointer(actor)
  if (confirmation) {
    if (confirmation.invalid) throw new Error('Invalid outstanding payment pointer; check the existing record.')
    const paid = await readConfirmation(confirmation.id, confirmation.key)
    if (paid) return { ...paid, recoveredPayment: true, resumeReview: true }
    // Do not create a new walk-in when the outcome of an earlier request is unknown.
    const ticket = await openAssessment(actor, { id: confirmation.id }, true, true)
    if (ticket.slip?.reference !== confirmation.reference) throw new Error('The outstanding acknowledgment changed; verify the payment record.')
    return ticket
  }
  const pointer = JSON.parse(sessionStorage.getItem(slot(actor)) || 'null')
  if (!pointer) return null
  const id = pointer.id || (await api.get(preparation(pointer.key))).data.id
  return openAssessment(actor, { id }, true, true)
}

// Construct the exact server-confirmed snapshot envelope.
export function settlementDraft(doc, treasury, signed, requestId) {
  if (!doc?.print_confirmed || doc.status !== 'current' || treasury !== true || signed !== true || !requestId) return null
  return {
    or_number: doc.or_number, received_by_personnel: doc.received_by_personnel ?? null,
    amount_paid: doc.amount_received,
    acknowledgment: {
      reference: doc.reference, revision: doc.revision, request_id: requestId,
      treasury_verified: treasury, signed_slip_verified: signed,
    },
  }
}
