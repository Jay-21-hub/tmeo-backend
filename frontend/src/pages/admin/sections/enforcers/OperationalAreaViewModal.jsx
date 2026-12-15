import Modal from '../../../../components/ui/Modal'
import Button from '../../../../components/ui/Button'
import OperationalAreaMapPicker from './OperationalAreaMapPicker'
import Badge from '../../../../components/ui/Badge'
import './OperationalAreas.css'

function formatWhen(iso) {
  if (!iso) return '—'
  try {
    return new Date(iso).toLocaleString('en-PH', { dateStyle: 'medium', timeStyle: 'short' })
  } catch {
    return iso
  }
}

export default function OperationalAreaViewModal({ area, onClose }) {
  if (!area) return null
  const position = area.latitude != null && area.longitude != null
    ? { lat: Number(area.latitude), lng: Number(area.longitude) }
  : null

  return (
    <Modal
      open
      onClose={onClose}
      title="Operational Area Details"
      width={640}
      footer={<Button variant="secondary" onClick={onClose}>Close</Button>}
    >
      <div className="op-view-header">
        <div>
          <h3 style={{ margin: 0, fontSize: 17, fontWeight: 700 }}>{area.name}</h3>
          <p className="text-caption" style={{ margin: '6px 0 0' }}>{area.description || 'No description'}</p>
        </div>
        <Badge tone={area.is_active ? 'success' : 'neutral'}>
          {area.is_active ? 'Active' : 'Inactive'}
        </Badge>
      </div>

      <div className="op-review-grid" style={{ marginBottom: 16 }}>
        <div><span className="text-label">Latitude</span><p>{area.latitude ?? '—'}</p></div>
        <div><span className="text-label">Longitude</span><p>{area.longitude ?? '—'}</p></div>
        <div><span className="text-label">Radius</span><p>{area.radius_meters} m</p></div>
        <div><span className="text-label">Last updated</span><p>{formatWhen(area.updated_at)}</p></div>
        <div><span className="text-label">Created</span><p>{formatWhen(area.created_at)}</p></div>
      </div>

      <OperationalAreaMapPicker
        position={position}
        radiusMeters={area.radius_meters}
        readOnly
        mapActive
        height={260}
        onPositionChange={() => {}}
        onRadiusChange={() => {}}
      />
    </Modal>
  )
}