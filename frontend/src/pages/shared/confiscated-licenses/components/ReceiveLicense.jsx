import { useEffect, useState } from 'react'
import { Search, CheckCircle2 } from 'lucide-react'
import Button from '../../../../components/ui/Button'
import { Card } from '../../../../components/ui/Card'
import { useToast } from '../../../../context/useToast'
import useCustodyAction from '../hooks/useCustodyAction'
import { searchViolations, reviewViolation, receiveLicense } from '../services/custodyApi'
import { parseCustodyError } from '../utils/custodyErrors'
import { statusLabel } from '../utils/custodyConfig'
import { manilaTime } from '../utils/manilaTime'

const steps = ['Search Record', 'Verify Information', 'Receiving Details', 'Review and Confirm']
const empty = { storage_reference: '', receiving_remarks: '', physical_confirmation: false, missing_license_number: '' }

function Summary({ record: r, details }) {
  const rows = [
    ['Violator', r.owner_name], ['License number', r.license_number || 'Missing on ticket'],
    ['OVR number', r.ticket_number], ['Plate number', r.plate_number],
    ['Violations', r.violations.join(', ')], ['Apprehended (Manila)', manilaTime(r.date_issued)],
    ['Apprehending enforcer', r.enforcer], ['Payment status', r.payment_status],
    ['Custody', r.excluded ? 'Excluded' : r.reported && !r.received_at && (!r.status || r.status === 'confiscated')
      ? 'Reported confiscation' : r.status ? statusLabel(r.status) : 'No custody record'],
    ['Physical receipt', r.received_at ? manilaTime(r.received_at) : 'Not recorded'],
  ]
  if (details) {
    if (!r.license_number) rows.push(['Number from physical license', details.missing_license_number])
    rows.push(['Storage reference', details.storage_reference], ['Remarks', details.receiving_remarks],
      ['Physical license in hand', 'Confirmed'], ['Receiving personnel', r.receiver],
      ['Receiving time', 'Recorded by the server on confirmation (Manila)'])
  }
  return <dl className="cl-review">{rows.map(([label, value]) =>
    <div key={label}><dt>{label}</dt><dd>{value || '—'}</dd></div>)}</dl>
}

export default function ReceiveLicense({ guard: guardRef, onCancel, onComplete }) {
  const toast = useToast()
  const [step, setStep] = useState(0)
  const [query, setQuery] = useState('')
  const [results, setResults] = useState(null)
  const [record, setRecord] = useState(null)
  const [details, setDetails] = useState(empty)
  const [loading, setLoading] = useState(false)
  const [message, setMessage] = useState('')
  const { submit, submitting, error, clearError } = useCustodyAction({
    record, call: receiveLicense, fields: [],
    onSuccess: body => {
      toast.success(body.replayed ? 'Receipt already recorded.' : 'Physical receipt confirmed.')
      onComplete(body.key)
    },
  })
  const dirty = Boolean(query || record)
  useEffect(() => {
    if (!dirty) return
    const confirmLeave = () => !submitting && window.confirm('Discard this unfinished license receipt?')
    if (guardRef) guardRef.current = confirmLeave
    const warn = event => { event.preventDefault(); event.returnValue = true }
    window.addEventListener('beforeunload', warn)
    return () => {
      window.removeEventListener('beforeunload', warn)
      if (guardRef) guardRef.current = null
    }
  }, [dirty, submitting, guardRef])
  const busy = loading || submitting
  const blocked = record && (record.excluded || record.received_at || (record.status && record.status !== 'confiscated'))
  const number = details.missing_license_number.trim()
  const numberValid = record?.license_number || (number.length >= 3 && /[0-9]/.test(number) && /^[a-z0-9]+(?:[ -][a-z0-9]+)*$/i.test(number))
  const valid = numberValid && details.storage_reference.trim() && details.physical_confirmation
  const change = patch => setDetails({ ...details, ...patch })

  async function load(page, id) {
    setLoading(true)
    setMessage('')
    try {
      if (id) {
        const { data } = await reviewViolation(id)
        setRecord(data)
        if (record?.key !== data.key) setDetails(empty)
        else setDetails(previous => ({ ...previous, physical_confirmation: false,
          missing_license_number: data.license_number ? '' : previous.missing_license_number }))
        setStep(1)
      } else {
        const { data } = await searchViolations(query.trim(), page)
        setResults({ ...data, page })
      }
    } catch (err) {
      setMessage(parseCustodyError(err).message)
    } finally {
      setLoading(false)
    }
  }

  return <Card className="cl-receive" aria-busy={busy}>
    <div className="cl-controls">
      <h2>{steps[step]}</h2>
      <Button variant="ghost" disabled={busy} onClick={onCancel}>Cancel</Button>
    </div>
    <ol className="cl-progress">{steps.map((name, i) =>
      <li key={name} aria-current={step === i ? 'step' : undefined}>{i + 1}. {name}</li>)}</ol>
    {step === 0 && <>
      <form onSubmit={e => { e.preventDefault(); if (!busy && query.trim().length >= 2) load(1) }}>
        <label htmlFor="cl-search">License number, OVR number or violator name</label>
        <div className="cl-controls">
          <input id="cl-search" className="input" value={query} maxLength={150} disabled={busy}
            placeholder="Search active violations" onChange={e => { setQuery(e.target.value); setResults(null); setMessage('') }} />
          <Button icon={Search} loading={loading} disabled={query.trim().length < 2}>Search</Button>
        </div>
        <p className="cl-muted">Enter at least two characters. Times are shown in Manila time.</p>
      </form>
      {results && <>
        <p role="status">{results.results.length ? 'Select the matching violation to verify its details.' : 'No active violations found.'}</p>
        {results.results.map(r => <button className="cl-match" key={r.id} disabled={busy} onClick={() => load(null, r.id)}>
          <strong>{r.violator_name}</strong><span>{r.ovr_number || 'No OVR'}</span>
          <span>{r.number || 'Missing license number'} · {r.plate_number || 'No plate'}</span>
          <span>{manilaTime(r.date_issued)} · Select</span>
        </button>)}
        {(results.has_more || results.page > 1) && <div className="cl-controls">
          <Button variant="secondary" disabled={busy || results.page === 1} onClick={() => load(results.page - 1)}>Previous</Button>
          Page {results.page}
          <Button disabled={busy || !results.has_more} onClick={() => load(results.page + 1)}>Next</Button>
        </div>}
      </>}
    </>}
    {step === 1 && <>
      <Summary record={record} />
      {blocked && <p role="alert">This record is unavailable for receiving. Check its custody history.</p>}
    </>}
    {step === 2 && <>
      <p><strong>{record.owner_name}</strong> · {record.ticket_number || 'No OVR'} · {record.license_number || 'Missing number'}</p>
      {!record.license_number && <div>
        <label>Number on physical license
          <input className="input" maxLength={50} value={details.missing_license_number}
            onChange={e => change({ missing_license_number: e.target.value })} />
        </label>
        <p className="cl-muted">Recorded in custody history only. Enter at least three characters including a digit. Use letters, digits, spaces or hyphens.</p>
      </div>}
      <label>Storage reference
        <input className="input" maxLength={100} placeholder="Cabinet, tray or custody reference"
          value={details.storage_reference} onChange={e => change({ storage_reference: e.target.value })} />
      </label>
      <label>Remarks (optional)
        <textarea className="input" maxLength={1000} rows={3} value={details.receiving_remarks}
          onChange={e => change({ receiving_remarks: e.target.value })} />
      </label>
      <p>Receiving as <strong>{record.receiver}</strong>. The server records Manila time on confirmation.</p>
      <label className="cl-check"><input type="checkbox" checked={details.physical_confirmation}
        onChange={e => change({ physical_confirmation: e.target.checked })} />I have received this physical driver’s license.</label>
    </>}
    {step === 3 && <Summary record={record} details={details} />}
    {(message || error) && <p role="alert">{error?.stale ? 'Record changed. Go back to search and verify the current record.' : message || error.message}</p>}
    {step > 0 && <div className="cl-controls">
      <Button variant="secondary" disabled={busy} onClick={() => {
        if (step === 1 && Object.values(details).some(Boolean) && !window.confirm('Return to search? Selecting a different record will discard your receiving details.')) return
        clearError()
        setStep(step - 1)
      }}>Back</Button>
      {step === 3
        ? <Button icon={CheckCircle2} loading={submitting} disabled={!valid}
          onClick={() => submit({ ...details, review_token: record.review_token })}>Confirm Receipt</Button>
        : <Button disabled={blocked || (step === 2 && !valid)} onClick={() => setStep(step + 1)}>
          {step === 1 ? 'Continue' : 'Review and Confirm'}
        </Button>}
    </div>}
  </Card>
}
