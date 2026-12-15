import { useState, useEffect } from 'react'
import { ArrowLeft, ArrowRight, Save } from 'lucide-react'
import Modal from '../../../../components/ui/Modal'
import Button from '../../../../components/ui/Button'
import Alert from '../../../../components/ui/Alert'
import { Field, TextInput } from '../../../../components/ui/Field'
import OperationalAreaMapPicker from './OperationalAreaMapPicker'
import {
  OP_AREA_DEFAULT_RADIUS_M,
  clampRadius,
  parseApiFieldErrors,
} from './operationalAreaConstants'
import api from '../../../../services/api'
import { API } from '../../../../constants'
import './OperationalAreas.css'

const STEPS = [
  { num: 1, label: 'Area Details' },
  { num: 2, label: 'Map & Geofence' },
  { num: 3, label: 'Review' },
]

function StepIndicator({ current }) {
  return (
    <div className="op-wizard-steps" role="list" aria-label="Wizard progress">
      {STEPS.map((step, idx) => {
        const done = current > step.num
        const active = current === step.num
        return (
          <div key={step.num} className="op-wizard-step-row" role="listitem">
            <div className="op-wizard-step">
              <div
                className={`op-wizard-step-circle ${done ? 'is-done' : ''} ${active ? 'is-active' : ''}`}
                aria-current={active ? 'step' : undefined}
              >
                {done ? '✓' : step.num}
              </div>
              <span className={`op-wizard-step-label ${active ? 'is-active' : ''}`}>{step.label}</span>
            </div>
            {idx < STEPS.length - 1 && (
              <div className={`op-wizard-step-line ${current > step.num ? 'is-done' : ''}`} aria-hidden="true" />
            )}
          </div>
        )
      })}
    </div>
  )
}

function emptyForm() {
  return {
    name: '',
    description: '',
    position: null,
    radius: OP_AREA_DEFAULT_RADIUS_M,
  }
}

function areaToForm(area) {
  return {
    name: area.name || '',
    description: area.description || '',
    position: area.latitude != null && area.longitude != null
      ? { lat: Number(area.latitude), lng: Number(area.longitude) }
      : null,
    radius: clampRadius(area.radius_meters ?? OP_AREA_DEFAULT_RADIUS_M),
  }
}

export default function OperationalAreaWizard({
  open,
  mode = 'create',
  area = null,
  onClose,
  onSuccess,
}) {
  const isEdit = mode === 'edit'
  const [step, setStep] = useState(1)
  const [form, setForm] = useState(emptyForm)
  const [errors, setErrors] = useState({})
  const [submitting, setSubmitting] = useState(false)
  const [apiError, setApiError] = useState(null)
  const [geoWarningAck, setGeoWarningAck] = useState(false)

  useEffect(() => {
    if (!open) return
    setStep(1)
    setErrors({})
    setApiError(null)
    setSubmitting(false)
    setGeoWarningAck(false)
    setForm(isEdit && area ? areaToForm(area) : emptyForm())
  }, [open, isEdit, area])

  const setField = (key, value) => setForm((f) => ({ ...f, [key]: value }))

  const validateStep1 = () => {
    const e = {}
    if (!form.name.trim()) e.name = 'Area name is required'
    setErrors(e)
    return Object.keys(e).length === 0
  }

  const validateStep2 = () => {
    const e = {}
    if (!form.position) {
      e.location = 'Select a map location by clicking the map or entering coordinates.'
    } else {
      const { lat, lng } = form.position
      if (lat < -90 || lat > 90) e.latitude = 'Latitude must be between -90 and 90.'
      if (lng < -180 || lng > 180) e.longitude = 'Longitude must be between -180 and 180.'
    }
    const r = clampRadius(form.radius)
    if (r < 25 || r > 5000) e.radius_meters = 'Radius must be between 25 and 5,000 meters.'
    setErrors(e)
    return Object.keys(e).length === 0
  }

  const goNext = () => {
    setApiError(null)
    if (step === 1 && !validateStep1()) return
    if (step === 2) {
      if (!validateStep2()) return
      if (isEdit && !geoWarningAck) {
        setErrors((er) => ({ ...er, geo_ack: 'Please acknowledge the schedule snapshot notice before continuing.' }))
        return
      }
    }
    setErrors({})
    setStep((s) => Math.min(3, s + 1))
  }

  const goBack = () => {
    setErrors({})
    setApiError(null)
    setStep((s) => Math.max(1, s - 1))
  }

  const buildPayload = () => ({
    name: form.name.trim(),
    description: form.description.trim(),
    latitude: form.position.lat,
    longitude: form.position.lng,
    radius_meters: clampRadius(form.radius),
  })

  const submit = async () => {
    if (submitting) return
  if (!validateStep1() || !validateStep2()) {
      setStep(validateStep1() ? 2 : 1)
      return
    }
    setSubmitting(true)
    setApiError(null)
    try {
      const payload = buildPayload()
      let saved = null
      if (isEdit && area?.id) {
        saved = (await api.patch(API.OPERATIONAL_AREA_DETAIL(area.id), payload)).data
      } else {
        saved = (await api.post(API.OPERATIONAL_AREAS, payload)).data
      }
      onSuccess?.(saved)
      onClose()
    } catch (err) {
      const status = err.response?.status
      if (status === 401 || status === 403) {
        setApiError('You are not authorized to save operational areas.')
      } else if (err.response?.data) {
        const fieldErrs = parseApiFieldErrors(err.response.data)
        setErrors(fieldErrs)
        if (fieldErrs.name || fieldErrs.description) setStep(1)
        else if (fieldErrs.latitude || fieldErrs.longitude || fieldErrs.radius_meters) setStep(2)
        setApiError(
          typeof err.response.data.detail === 'string'
            ? err.response.data.detail
            : 'Please fix the highlighted fields and try again.',
        )
      } else {
        setApiError('Network error. Check your connection and try again.')
      }
    } finally {
      setSubmitting(false)
    }
  }

  const onCoordInput = (latStr, lngStr) => {
    const lat = parseFloat(latStr)
    const lng = parseFloat(lngStr)
    if (Number.isFinite(lat) && Number.isFinite(lng)) {
      setField('position', { lat, lng })
    } else if (latStr === '' && lngStr === '') {
      setField('position', null)
    }
  }

  const title = isEdit ? 'Edit Operational Area' : 'Add Operational Area'

  return (
    <Modal
      open={open}
      onClose={submitting ? undefined : onClose}
      title={title}
      width={680}
      footer={(
        <div className="op-wizard-footer">
          <Button variant="ghost" onClick={onClose} disabled={submitting}>Cancel</Button>
          <div className="op-wizard-footer-actions">
            {step > 1 && (
              <Button variant="secondary" icon={ArrowLeft} onClick={goBack} disabled={submitting}>
                Back
              </Button>
            )}
            {step < 3 ? (
              <Button iconRight={ArrowRight} onClick={goNext} disabled={submitting}>
                Next
              </Button>
            ) : (
              <Button icon={Save} onClick={submit} loading={submitting} disabled={submitting}>
                {isEdit ? 'Save Changes' : 'Save Area'}
              </Button>
            )}
          </div>
        </div>
      )}
    >
      <StepIndicator current={step} />
      {apiError && (
        <div style={{ marginBottom: 16 }}>
          <Alert tone="danger">{apiError}</Alert>
        </div>
      )}

      {step === 1 && (
        <div className="op-wizard-body">
          <Field label="Area name" error={errors.name} required>
            {(id) => (
              <TextInput
                id={id}
                value={form.name}
                onChange={(e) => setField('name', e.target.value)}
                placeholder="e.g. City Hall junction"
                autoFocus
              />
            )}
          </Field>
          <Field label="Description" error={errors.description} helper="Optional">
            {(id) => (
              <TextInput
                id={id}
                value={form.description}
                onChange={(e) => setField('description', e.target.value)}
                placeholder="Short notes for administrators"
              />
            )}
          </Field>
        </div>
      )}

      {step === 2 && (
        <div className="op-wizard-body">
          <OperationalAreaMapPicker
            position={form.position}
            radiusMeters={form.radius}
            onPositionChange={(p) => setField('position', p)}
            onRadiusChange={(r) => setField('radius', r)}
            mapActive={open && step === 2}
            height={300}
          />
          {errors.location && (
            <p className="field-error" role="alert">{errors.location}</p>
          )}
          <div className="op-coord-grid">
            <Field label="Latitude" error={errors.latitude}>
              {(id) => (
                <TextInput
                  id={id}
                  inputMode="decimal"
                  value={form.position?.lat ?? ''}
                  onChange={(e) => onCoordInput(e.target.value, String(form.position?.lng ?? ''))}
                  placeholder="Click map to set"
                />
              )}
            </Field>
            <Field label="Longitude" error={errors.longitude}>
              {(id) => (
                <TextInput
                  id={id}
                  inputMode="decimal"
                  value={form.position?.lng ?? ''}
                  onChange={(e) => onCoordInput(String(form.position?.lat ?? ''), e.target.value)}
                  placeholder="Click map to set"
                />
              )}
            </Field>
          </div>
          {errors.radius_meters && (
            <p className="field-error" role="alert">{errors.radius_meters}</p>
          )}
          {isEdit && (
            <Alert tone="warning" style={{ marginTop: 12 }}>
              <label style={{ display: 'flex', gap: 10, alignItems: 'flex-start', cursor: 'pointer' }}>
                <input
                  type="checkbox"
                  checked={geoWarningAck}
                  onChange={(e) => {
                    setGeoWarningAck(e.target.checked)
                    if (e.target.checked) setErrors((er) => ({ ...er, geo_ack: undefined }))
                  }}
                  style={{ marginTop: 3 }}
                />
                <span>
                  I understand that changing coordinates or radius updates this area for future use only.
                  Existing schedule snapshots keep the boundary that was stored when each shift was assigned.
                </span>
              </label>
              {errors.geo_ack && <p className="field-error" role="alert">{errors.geo_ack}</p>}
            </Alert>
          )}
        </div>
      )}

      {step === 3 && (
        <div className="op-wizard-body">
          <div className="op-review-grid">
            <div><span className="text-label">Area name</span><p>{form.name}</p></div>
            <div><span className="text-label">Description</span><p>{form.description || '—'}</p></div>
            <div><span className="text-label">Coordinates</span>
              <p>
                {form.position
                  ? `${form.position.lat.toFixed(6)}, ${form.position.lng.toFixed(6)}`
                  : '—'}
              </p>
            </div>
            <div><span className="text-label">Geofence radius</span><p>{clampRadius(form.radius)} m</p></div>
            <div><span className="text-label">Initial status</span><p>{isEdit ? (area?.is_active ? 'Active' : 'Inactive') : 'Active (default)'}</p></div>
          </div>
          <OperationalAreaMapPicker
            position={form.position}
            radiusMeters={form.radius}
            readOnly
            mapActive={open && step === 3}
            height={240}
            onPositionChange={() => {}}
            onRadiusChange={() => {}}
          />
          <p className="text-caption" style={{ marginTop: 12, color: 'var(--slate-500)' }}>
            Confirm the details above, then save to {isEdit ? 'update' : 'create'} this operational area.
          </p>
        </div>
      )}
    </Modal>
  )
}