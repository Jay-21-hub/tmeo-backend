import { useCallback, useEffect, useMemo, useState } from 'react'
import { MapPinned, Plus, Search, X, Eye, Pencil, Power, PowerOff } from 'lucide-react'
import PageHeader from '../../../../components/ui/PageHeader'
import Button from '../../../../components/ui/Button'
import Alert from '../../../../components/ui/Alert'
import StatCard from '../../../../components/ui/StatCard'
import Badge from '../../../../components/ui/Badge'
import ConfirmDialog from '../../../../components/ui/ConfirmDialog'
import { EmptyState } from '../../../../components/ui/States'
import api from '../../../../services/api'
import { API } from '../../../../constants'
import { useToast } from '../../../../context/useToast'
import { useBreakpoint } from '../../../../hooks/useBreakpoint'
import OperationalAreaWizard from './OperationalAreaWizard'
import OperationalAreaViewModal from './OperationalAreaViewModal'
import './OperationalAreas.css'

function formatWhen(iso) {
  if (!iso) return '—'
  try {
    return new Date(iso).toLocaleString('en-PH', { dateStyle: 'medium', timeStyle: 'short' })
  } catch {
    return iso
  }
}

export default function OperationalAreas() {
  const toast = useToast()
  const { isMobile } = useBreakpoint()
  const [allAreas, setAllAreas] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('all')
  const [wizardOpen, setWizardOpen] = useState(false)
  const [wizardMode, setWizardMode] = useState('create')
  const [editArea, setEditArea] = useState(null)
  const [viewArea, setViewArea] = useState(null)
  const [toggleTarget, setToggleTarget] = useState(null)
  const [toggleLoading, setToggleLoading] = useState(false)

  const fetchAll = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await api.get(API.OPERATIONAL_AREAS)
      setAllAreas(Array.isArray(res.data) ? res.data : res.data.results || [])
    } catch (err) {
      const status = err.response?.status
      if (status === 401 || status === 403) {
        setError('You are not authorized to view operational areas.')
      } else {
        setError('Failed to load operational areas. Check your connection and try again.')
      }
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    fetchAll()
  }, [fetchAll])

  const counts = useMemo(() => {
    const total = allAreas.length
    const active = allAreas.filter((a) => a.is_active).length
    return { total, active, inactive: total - active }
  }, [allAreas])

  const displayed = useMemo(() => {
    const q = search.trim().toLowerCase()
    return allAreas.filter((a) => {
      if (statusFilter === 'active' && !a.is_active) return false
      if (statusFilter === 'inactive' && a.is_active) return false
      if (q && !(a.name || '').toLowerCase().includes(q)) return false
      return true
    })
  }, [allAreas, search, statusFilter])

  const openCreate = () => {
    setWizardMode('create')
    setEditArea(null)
    setWizardOpen(true)
  }

  const openEdit = (area) => {
    setWizardMode('edit')
    setEditArea(area)
    setWizardOpen(true)
  }

  const onSaved = () => {
    toast.success(wizardMode === 'edit' ? 'Operational area updated.' : 'Operational area created.')
    fetchAll()
  }

  const confirmToggle = async () => {
    if (!toggleTarget || toggleLoading) return
    const { area, action } = toggleTarget
    setToggleLoading(true)
    try {
      const url = action === 'activate'
        ? API.OPERATIONAL_AREA_ACTIVATE(area.id)
        : API.OPERATIONAL_AREA_DEACTIVATE(area.id)
      await api.post(url, {})
      toast.success(action === 'activate' ? 'Area activated.' : 'Area deactivated.')
      setToggleTarget(null)
      fetchAll()
    } catch (err) {
      const msg = err.response?.data?.detail
        || err.response?.data?.error
        || 'Could not update area status.'
      toast.danger(typeof msg === 'string' ? msg : 'Could not update area status.')
    } finally {
      setToggleLoading(false)
    }
  }

  const statCards = [
    { label: 'Total Areas', value: counts.total, sublabel: 'All records', icon: MapPinned, accent: 'var(--blue-600)' },
    { label: 'Active', value: counts.active, sublabel: 'Available for assignment', icon: Power, accent: 'var(--success-600)' },
    { label: 'Inactive', value: counts.inactive, sublabel: 'Deactivated posts', icon: PowerOff, accent: 'var(--slate-500)' },
  ]

  return (
    <div className="op-areas-page">
      <PageHeader
        title="Operational Areas"
        action={(
          <Button icon={Plus} onClick={openCreate}>
            Add Area
          </Button>
        )}
      />
      <p className="text-caption" style={{ margin: '-6px 0 16px', color: 'var(--slate-500)' }}>
        Define geofenced posts for future team scheduling assignments.
      </p>

      {error && (
        <div style={{ marginBottom: 16 }}>
          <Alert tone="danger">
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12 }}>
              <span>{error}</span>
              <button type="button" className="link-btn" onClick={fetchAll}>Retry</button>
            </div>
          </Alert>
        </div>
      )}

      <div className="kpi-grid" style={{ marginBottom: 20 }}>
        {statCards.map((c) => <StatCard key={c.label} {...c} loading={loading} />)}
      </div>

      <div className="card" style={{ marginBottom: 20 }}>
        <div className="filter-bar" style={{ border: 'none' }}>
          <div className="search-input-wrap">
            <Search size={14} className="search-input-icon" aria-hidden="true" />
            <input
              className="input"
              placeholder="Search by area name..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              aria-label="Search operational areas"
            />
            {search && (
              <button type="button" className="search-input-clear" onClick={() => setSearch('')} aria-label="Clear search">
                <X size={12} />
              </button>
            )}
          </div>
          <select
            className="filter-select"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            aria-label="Filter by status"
          >
            <option value="all">All statuses</option>
            <option value="active">Active only</option>
            <option value="inactive">Inactive only</option>
          </select>
        </div>
      </div>

      {loading ? (
        <div className="card" style={{ padding: 32, textAlign: 'center' }}>
          <span className="spinner" aria-label="Loading" />
        </div>
      ) : displayed.length === 0 ? (
        <EmptyState
          icon={MapPinned}
          title={allAreas.length === 0 ? 'No operational areas yet' : 'No matching areas'}
          message={
            allAreas.length === 0
              ? 'Create your first post to define a geofence for scheduling.'
              : 'Try adjusting search or status filters.'
          }
          action={allAreas.length === 0 ? (
            <Button icon={Plus} onClick={openCreate}>Add Area</Button>
          ) : null}
        />
      ) : (
        <div className="card op-areas-table-wrap">
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Area name</th>
                  <th>Radius (m)</th>
                  <th>Status</th>
                  {!isMobile && <th>Updated</th>}
                  <th className="col-actions">Actions</th>
                </tr>
              </thead>
              <tbody>
                {displayed.map((area) => (
                  <tr key={area.id}>
                    <td>
                      <span className="op-area-name">{area.name}</span>
                      {area.description && (
                        <p className="text-caption op-area-desc">{area.description}</p>
                      )}
                    </td>
                    <td>{area.radius_meters}</td>
                    <td>
                      <Badge tone={area.is_active ? 'success' : 'neutral'}>
                        {area.is_active ? 'Active' : 'Inactive'}
                      </Badge>
                    </td>
                    {!isMobile && <td>{formatWhen(area.updated_at)}</td>}
                    <td className="col-actions">
                      <div className="op-area-actions">
                        <Button size="sm" variant="ghost" icon={Eye} onClick={() => setViewArea(area)} aria-label={`View ${area.name}`}>
                          {!isMobile && 'Details'}
                        </Button>
                        <Button size="sm" variant="ghost" icon={Pencil} onClick={() => openEdit(area)} aria-label={`Edit ${area.name}`}>
                          {!isMobile && 'Edit'}
                        </Button>
                        {area.is_active ? (
                          <Button
                            size="sm"
                            variant="danger-ghost"
                            icon={PowerOff}
                            onClick={() => setToggleTarget({ area, action: 'deactivate' })}
                            aria-label={`Deactivate ${area.name}`}
                          >
                            {!isMobile && 'Deactivate'}
                          </Button>
                        ) : (
                          <Button
                            size="sm"
                            variant="ghost"
                            icon={Power}
                            onClick={() => setToggleTarget({ area, action: 'activate' })}
                            aria-label={`Activate ${area.name}`}
                          >
                            {!isMobile && 'Activate'}
                          </Button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <OperationalAreaWizard
        open={wizardOpen}
        mode={wizardMode}
        area={editArea}
        onClose={() => setWizardOpen(false)}
        onSuccess={onSaved}
      />

      {viewArea && (
        <OperationalAreaViewModal area={viewArea} onClose={() => setViewArea(null)} />
      )}

      <ConfirmDialog
        open={!!toggleTarget}
        onClose={() => !toggleLoading && setToggleTarget(null)}
        title={toggleTarget?.action === 'deactivate' ? 'Deactivate operational area?' : 'Activate operational area?'}
        tone={toggleTarget?.action === 'deactivate' ? 'danger' : 'primary'}
        message={
          toggleTarget?.action === 'deactivate'
            ? 'This area will not be available for new scheduling assignments once scheduling integration is enabled. Existing schedule records and their stored geofence snapshots are not changed.'
            : 'This area will be available for future scheduling assignments once scheduling integration is enabled.'
        }
        rows={toggleTarget ? [['Area', toggleTarget.area.name]] : []}
        confirmLabel={toggleTarget?.action === 'deactivate' ? 'Deactivate' : 'Activate'}
        onConfirm={confirmToggle}
        loading={toggleLoading}
      />
    </div>
  )
}