import { useEffect, useState } from 'react'
import api from '../../../../services/api'
import Badge from '../../../../components/ui/Badge'
import Button from '../../../../components/ui/Button'

const timestamp = value => value ? new Date(value).toLocaleString('en-PH', { timeZone: 'Asia/Manila' }) : '—'
const reasonLabel = value => ({initial_outside: 'Not Yet in Assigned Area', after_entry: 'Outside Assigned Area', unavailable: 'GPS Unavailable'}[value] || String(value || 'Unknown').replaceAll('_', ' '))
export default function IncidentHistory({ selectedId, refreshKey }) {
  const [status, setStatus] = useState('open')
  const [scope, setScope] = useState('all')
  const [page, setPage] = useState(1)
  const [result, setResult] = useState(null)
  const [error, setError] = useState(false)
  const enforcer = scope === 'selected' ? selectedId : null
  useEffect(() => {
    let active = true
    const params = { page, page_size: 20 }
    if (status !== 'all') params.status = status
    if (enforcer) params.enforcer = enforcer
    api.get('/api/enforcers/assigned-area-incidents/', { params }).then(({ data }) => {
      if (!Array.isArray(data?.results)) throw new Error('Invalid incident response')
      if (active) { setResult(data); setError(false) }
    }).catch(() => { if (active) { setError(true); setResult(null) } })
    return () => { active = false }
  }, [page, status, enforcer, refreshKey])
  const change = (setter, value) => { setter(value); setPage(1); setResult(null); setError(false) }
  return <section className="card gps-incident-panel" aria-label="Assigned-area incident history">
    <h2 className="text-title">Assigned-area Incidents</h2>
    <p className="text-caption">Open records are unresolved incidents, not proof of a current outside location. Elapsed time is the recorded incident lifecycle.</p>
    <div className="gps-monitor-summary">
      <label>Status <select value={status} onChange={e => change(setStatus, e.target.value)}><option value="open">Active incidents</option><option value="closed">Closed incidents</option><option value="all">All history</option></select></label>
      <label>Enforcer <select value={scope} onChange={e => change(setScope, e.target.value)}><option value="all">All enforcers</option><option value="selected">Selected enforcer</option></select></label>
      {scope === 'selected' && !selectedId && <span className="text-caption">No enforcer selected; showing all.</span>}
    </div>
    {error ? <p role="alert">Incident history unavailable. Use Refresh to retry.</p> : !result ? <p role="status">Loading incidents…</p> : !result.results.length ? <p>No matching incidents.</p> : <div className="gps-incident-scroll"><table className="gps-incident-table"><thead><tr><th>Enforcer / Area</th><th>Incident</th><th>Opened (PHT)</th><th>Closed (PHT)</th><th>Elapsed</th></tr></thead><tbody>
      {result.results.map(i => <tr key={i.id}><td>{i.enforcer_name}<div className="text-caption">{i.boundary_name} · {i.boundary_radius_m} m</div></td><td><Badge tone={i.closed_at ? 'neutral' : 'warning'}>{i.closed_at ? 'Closed' : 'Open'}</Badge><div>{reasonLabel(i.reason)}</div></td><td>{timestamp(i.opened_at)}</td><td>{timestamp(i.closed_at)}{i.close_reason && <div className="text-caption">{i.close_reason.replaceAll('_', ' ')}</div>}</td><td>{Math.floor(i.elapsed_seconds / 60)}m {i.elapsed_seconds % 60}s</td></tr>)}
    </tbody></table></div>}
    <div className="gps-monitor-summary"><Button variant="secondary" disabled={page <= 1} onClick={() => { setResult(null); setPage(p => p - 1) }}>Previous</Button><span>Page {page}</span><Button variant="secondary" disabled={!result?.next} onClick={() => { setResult(null); setPage(p => p + 1) }}>Next</Button></div>
  </section>
}
