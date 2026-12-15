import api from './api'

const root = id => `/api/violations/${encodeURIComponent(id)}/acknowledgments/`
const documentUrl = (id, reference) => root(id) + encodeURIComponent(reference) + '/'
const data = response => response.data

export function isPrintable(doc) {
  return !!(['current', 'consumed'].includes(doc?.status) && !doc.invalidated_at && doc.violation_id && doc.reference && doc.revision &&
    doc.motorist_name?.trim() && doc.or_number?.trim() && Number.isFinite(Date.parse(doc.generated_at)) &&
    Number.isFinite(Number(doc.amount_received)) && Number(doc.amount_received) > 0)
}

// Keep this payload (including request_id) for network retries of one submission.
export const generationRequest = fields => ({ ...fields, request_id: crypto.randomUUID() })
export const generateAcknowledgment = (id, payload) => api.post(root(id), payload).then(data)
export const currentAcknowledgment = id => api.get(root(id)).then(data)
export const getAcknowledgment = (id, reference) => api.get(documentUrl(id, reference)).then(data)
export const invalidateAcknowledgment = doc =>
  api.post(documentUrl(doc.violation_id, doc.reference) + 'invalidate/', { revision: doc.revision }).then(data)
export const printEvent = (doc, attempt_id, event) =>
  api.post(documentUrl(doc.violation_id, doc.reference) + 'print-events/', {
    revision: doc.revision, attempt_id, event,
  }).then(data)
