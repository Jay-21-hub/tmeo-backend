import { useEffect, useState } from 'react'
import PageHeader from '../../../../components/ui/PageHeader'
import Alert from '../../../../components/ui/Alert'
import api from '../../../../services/api'
import TeamScheduling from './TeamScheduling'
import './TeamScheduling.css'

export default function EnforcerSchedulingPage() {
  const [enforcers, setEnforcers] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  const fetchData = async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await api.get('/api/enforcers/')
      const list = res.data.results || []
      setEnforcers(list.filter((e) => e.is_active !== false))
    } catch {
      setError('Failed to load enforcers for scheduling.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    fetchData()
  }, [])

  return (
    <div>
      <PageHeader title="Team Scheduling" />
      <p className="text-caption" style={{ margin: '-6px 0 16px', color: 'var(--slate-500)' }}>
        Assign shifts and areas to traffic enforcers.
      </p>
      {error && (
        <div style={{ marginBottom: 16 }}>
          <Alert tone="danger">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12 }}>
              <span>{error}</span>
              <button type="button" style={{ fontSize: 13, color: 'var(--blue-600)', background: 'none', border: 'none', cursor: 'pointer', fontWeight: 600 }} onClick={fetchData}>
                Retry
              </button>
            </div>
          </Alert>
        </div>
      )}
      <TeamScheduling enforcers={enforcers} loading={loading} />
    </div>
  )
}