import { useEffect, useState } from 'react'
import { Card, CardHeader } from '../../../../components/ui/Card'
import Button from '../../../../components/ui/Button'
import { ErrorState, LoadingRows } from '../../../../components/ui/States'
import { fetchCustodyHistory, fetchCustodySummary } from '../services/custodyApi'
import { eventLabel, statusLabel, describeEventDetails } from '../utils/custodyConfig'
import { manilaTime } from '../utils/manilaTime'
import { parseCustodyError } from '../utils/custodyErrors'

const metrics = [
  ['receipts', 'Total physical receipts', 'All confirmed receipts, including released licenses'],
  ['current', 'In physical custody', 'Confirmed receipts still held, including ready licenses'],
  ['ready', 'Ready for Release', 'Part of the current physical count'],
  ['released', 'Released Licenses', 'Confirmed receipts subsequently released'],
  ['reported', 'Reported only', 'Open confiscation reports without confirmed physical receipt; may overlap legacy.'],
  ['legacy', 'Legacy or unverified', 'Receipt missing or verification pending. May overlap physical counts.'],
]

const emptyFilters = { search: '', operation: '', personnel: '', date_from: '', date_to: '' }
const operations = [['receive', 'Physical receipt'], ['mark_ready', 'Ready for release'], ['release', 'Physical release'], ['verify_document_type', 'Legacy verification'], ['correct', 'Correction']]

export default function CustodyActivity({ overview, onOpen, onMetric }) {
  const [draft, setDraft] = useState(emptyFilters)
  const [filters, setFilters] = useState(emptyFilters)
  const [page, setPage] = useState(1)
  const [reload, setReload] = useState(0)
  const [state, setState] = useState(null)
  useEffect(() => {
    const controller = new AbortController()
    const signal = controller.signal
    Promise.all([fetchCustodyHistory(signal, overview ? { page: 1, page_size: 10 } : { ...filters, page, page_size: 20 }), overview && fetchCustodySummary({}, signal)])
      .then(([history, summary]) => {
        if (!signal.aborted) setState({ events: history.data.events, count: history.data.count ?? history.data.events.length, totals: summary?.data?.overview ? { ...summary.data.overview, reported: summary.data.reported ?? 'Not recorded' } : null })
      }).catch(err => { if (!signal.aborted) setState({ error: parseCustodyError(err).message }) })
    return () => controller.abort()
  }, [overview, reload, filters, page])
  const change = e => setDraft(prev => ({ ...prev, [e.target.name]: e.target.value }))
  const apply = e => { e.preventDefault(); setState(null); setPage(1); setFilters({ ...draft }) }
  const clear = () => { setDraft(emptyFilters); setState(null); setPage(1); setFilters({ ...emptyFilters }) }
  const move = n => { setState(null); setPage(n) }
  return <>
    {!overview && <Card>
      <form className="cl-form-grid cl-history-filters" onSubmit={apply}>
        <label>Search custody history<input className="field-input" name="search" maxLength={150} value={draft.search} onChange={change} placeholder="License, OVR, name or LC-reference" /></label>
        <label>Transaction type<select className="field-input" name="operation" value={draft.operation} onChange={change}><option value="">All types</option>{operations.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
        <label>Personnel<input className="field-input" name="personnel" value={draft.personnel} maxLength={150} onChange={change} /></label>
        <label>From date<input className="field-input" type="date" name="date_from" value={draft.date_from} onChange={change} max={draft.date_to || undefined} /></label>
        <label>To date<input className="field-input" type="date" name="date_to" value={draft.date_to} onChange={change} min={draft.date_from || undefined} /></label>
        <div className="cl-controls"><Button type="submit">Apply filters</Button><Button variant="secondary" type="button" onClick={clear}>Clear filters</Button></div>
      </form>
    </Card>}
    {!state ? <LoadingRows rows={5} /> : state.error || (overview && !state.totals) ? <ErrorState title="Unable to load custody activity"
      message={state.error} onRetry={() => { setState(null); setReload(n => n + 1) }} /> : <>
    {overview && <div className="cl-metrics">{metrics.map(([key, label, note]) =>
      <Card key={key}><h3>{label}</h3><strong>{state.totals[key]}</strong><p className="cl-muted">{note}</p><Button variant="secondary" size="sm" onClick={() => onMetric(key)}>View {label}</Button></Card>)}</div>}
    <Card>
      <CardHeader title={overview ? 'Recent transactions' : 'Global custody transactions'}
        subtitle={overview ? 'Latest 10 actions across active and archived records · Manila time' : `${state.count} matching transactions · Manila time`} />
      {!state.events.length && <p>No custody transactions recorded.</p>}
      {state.events.slice(0, overview ? 10 : 20).map(e => <div className="cl-transaction" key={e.id}>
        <Button variant="secondary" size="sm" onClick={() => onOpen(e.key)}>LC-{e.custody_id}</Button>
        <strong>{eventLabel(e.event_type)}</strong>
        <span>{e.actor_name || 'Not recorded'}</span>
        <time dateTime={e.created_at}>{manilaTime(e.created_at)}</time>
        {!overview && <div className="cl-history-context">
          <p className="cl-muted">Current linked record: {e.current_owner_name || 'Not recorded'} · OVR {e.current_ticket_number || 'Not recorded'} · License {e.current_license_number || 'Not recorded'}</p>
          <p>{statusLabel(e.from_status)} → {statusLabel(e.to_status)}</p>
          {describeEventDetails(e).map(([label, value]) => <div key={label}><strong>{label}:</strong> {value}</div>)}
        </div>}
      </div>)}
      {!overview && <div className="cl-controls">
        <Button variant="secondary" disabled={page <= 1} onClick={() => move(page - 1)}>Previous</Button>
        <span>Page {page} of {Math.max(1, Math.ceil(state.count / 20))}</span>
        <Button variant="secondary" disabled={page * 20 >= state.count} onClick={() => move(page + 1)}>Next</Button>
      </div>}
    </Card>
    </>}
  </>
}
