import { useEffect, useState } from 'react'
import Modal from '../../components/ui/Modal'
import Button from '../../components/ui/Button'
import api from '../../services/api'
import './ViolationDispute.css'

const labels = { open: 'Under review', upheld: 'Upheld', declined: 'Declined' }
const when = value => new Date(value).toLocaleString('en-PH', { timeZone: 'Asia/Manila' })

export function DisputeAction({ ticket, onOpen }) {
  const state = ticket.dispute_status
  return (
    <button type="button" className={`vio-link vio-${state || 'new'}`}
      aria-label={`${labels[state] || 'Record complaint'} for violation ${ticket.id}`}
      onClick={event => { event.stopPropagation(); onOpen(ticket.id) }}>
      {labels[state] || 'Record complaint'}
    </button>
  )
}

export default function ViolationDispute({ id, admin = false, onClose, onSaved }) {
  const root = `/api/violations/${id}/disputes/`
  const [data, setData] = useState(null)
  const [attempt, setAttempt] = useState(0)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [reason, setReason] = useState('')
  const [remarks, setRemarks] = useState('')
  const [decision, setDecision] = useState('')
  const latest = data?.history[0]
  const open = latest?.status === 'open'
  const canSubmit = !open && latest?.decision !== 'declined'
  const ticket = data?.ticket

  useEffect(() => {
    let current = true
    api.get(root).then(response => {
      if (current) setData(response.data)
    }).catch(() => {
      if (current) setError('Could not load the ticket and its review history.')
    })
    return () => { current = false }
  }, [root, attempt])

  async function save() {
    if (!reason.trim() || busy || (!canSubmit && !(admin && open && decision))) return
    setBusy(true)
    setError('')
    try {
      if (decision) {
        await api.post(`${root}${latest.id}/resolve/`, { decision, resolution_reason: reason.trim() })
      } else {
        await api.post(root, { complaint_reason: reason.trim(), remarks: remarks.trim() })
      }
    } catch (e) {
      const info = e.response?.data
      setError(info?.detail || info?.complaint_reason?.[0] || info?.resolution_reason?.[0] ||
        'Could not confirm the change. Reopen this ticket to check its current state.')
      setBusy(false)
      return
    }
    onSaved(decision || 'open')
  }

  const decline = decision === 'declined'
  return (
    <Modal open title="Violation dispute" width={620} onClose={onClose} dismissible={!busy}
      footer={<>
        <Button variant="secondary" disabled={busy} onClick={decision ? () => setDecision('') : onClose}>
          {decision ? 'Back' : 'Close'}
        </Button>
        {data && canSubmit && <Button disabled={!reason.trim()} loading={busy} onClick={save}>Record complaint</Button>}
        {admin && open && !decision && <>
          <Button disabled={!reason.trim()} onClick={() => setDecision('upheld')}>Uphold Violation</Button>
          <Button variant="danger" disabled={!reason.trim() || !!data.decline_restriction}
            onClick={() => setDecision('declined')}>Decline Violation</Button>
        </>}
        {decision && <Button variant={decline ? 'danger' : 'primary'} loading={busy} onClick={save}>
          {decline ? 'Confirm decline' : 'Confirm uphold'}
        </Button>}
      </>}>
      <div className="vio-review">
        {error && <div role="alert">{error} {!data && <Button variant="ghost" onClick={() => {
          setError(''); setAttempt(n => n + 1)
        }}>Retry</Button>}</div>}
        {!data && !error && <p role="status">Loading complaint history…</p>}
        {ticket && <>
          <section>
            <strong>#{ticket.id} · {ticket.ovr_number || 'No OVR number'} · {ticket.name}</strong>
            <p>{ticket.items.join(', ') || 'No item details'} · {ticket.plate_number || 'No plate'}</p>
            <p>{when(ticket.date_issued)} · {ticket.location} · {ticket.enforcer || 'No issuing enforcer'}</p>
            <p>Payment status: {ticket.status} · Original fine: ₱{ticket.penalty ?? '—'}</p>
            <div className="vio-evidence">
              {data.evidence.map(photo => <a key={photo.id} href={photo.url} target="_blank" rel="noopener noreferrer">
                <img src={photo.url} alt={`Evidence ${photo.id} captured ${when(photo.captured_at)}`} />
              </a>)}
              {!data.evidence.length && 'No evidence photos attached.'}
            </div>
          </section>
          {data.history.map(item => <article key={item.id}>
            <strong>{labels[item.decision || item.status]} · {item.submitted_by_name}</strong>
            <small>Recorded {when(item.submitted_at)}</small>
            <p>{item.complaint_reason}</p>
            {item.remarks && <p>Supporting remarks: {item.remarks}</p>}
            {item.decision && <>
              <small>Reviewed by {item.reviewed_by_name} · {when(item.resolved_at)}</small>
              <p>{item.resolution_reason}</p>
            </>}
          </article>)}
          {latest?.decision !== 'declined' && data.decline_restriction && <p className="vio-notice">{data.decline_restriction}</p>}
          {ticket.status !== 'paid' && latest?.decision !== 'declined' && !decision &&
            <p className="vio-notice">An open complaint pauses assessment and payment. A current acknowledgment slip will be invalidated.</p>}
          {canSubmit && <>
            <label>Complaint reason<textarea required maxLength={2000} rows={3} value={reason}
              onChange={e => setReason(e.target.value)} disabled={busy} /></label>
            <label>Supporting remarks (optional)<textarea maxLength={2000} rows={2} value={remarks}
              onChange={e => setRemarks(e.target.value)} disabled={busy} /></label>
          </>}
          {open && admin && !decision && <label>Decision reason<textarea required maxLength={2000}
            rows={3} value={reason} onChange={e => setReason(e.target.value)} /></label>}
          {decision && <section role="alert">
            <strong>{decline ? 'Decline this violation and exclude its fine from collection?' :
              ticket.status === 'paid' ? 'Uphold this violation and retain the completed payment?' :
                'Uphold this violation and resume assessment?'}</strong>
            <p>{reason}</p>
          </section>}
        </>}
      </div>
    </Modal>
  )
}
