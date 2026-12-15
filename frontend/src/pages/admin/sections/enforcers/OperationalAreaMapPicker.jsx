import { useEffect, useMemo } from 'react'
import { MapContainer, TileLayer, Marker, Circle, useMap, useMapEvents } from 'react-leaflet'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import {
  OP_AREA_MAP_FRAME_CENTER,
  OP_AREA_MAP_DEFAULT_ZOOM,
  clampRadius,
} from './operationalAreaConstants'
import './OperationalAreaMapPicker.css'

// Default Leaflet marker assets (same pattern as other maps in this app).
import markerIcon2x from 'leaflet/dist/images/marker-icon-2x.png'
import markerIcon from 'leaflet/dist/images/marker-icon.png'
import markerShadow from 'leaflet/dist/images/marker-shadow.png'
// eslint-disable-next-line no-underscore-dangle
delete L.Icon.Default.prototype._getIconUrl
L.Icon.Default.mergeOptions({
  iconRetinaUrl: markerIcon2x,
  iconUrl: markerIcon,
  shadowUrl: markerShadow,
})

function MapResizeWatcher({ active }) {
  const map = useMap()
  useEffect(() => {
    if (!active) return
    const t = window.setTimeout(() => map.invalidateSize(), 80)
    return () => window.clearTimeout(t)
  }, [active, map])
  return null
}

function MapClickHandler({ onPick, disabled }) {
  useMapEvents({
    click(e) {
      if (disabled) return
      onPick(e.latlng.lat, e.latlng.lng)
    },
  })
  return null
}

/**
 * Interactive picker: explicit click or drag required before a center is set.
 * `position` is null until the administrator selects a point.
 */
export default function OperationalAreaMapPicker({
  position,
  radiusMeters,
  onPositionChange,
  onRadiusChange,
  mapActive = true,
  readOnly = false,
  height = 280,
}) {
  const radius = clampRadius(radiusMeters)
  const center = useMemo(
    () => (position ? [position.lat, position.lng] : OP_AREA_MAP_FRAME_CENTER),
    [position],
  )

  return (
    <div className="op-area-map-wrap" style={{ height }}>
      <MapContainer
        center={center}
        zoom={position ? 16 : OP_AREA_MAP_DEFAULT_ZOOM}
        className="op-area-map"
        scrollWheelZoom={!readOnly}
      >
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        <MapResizeWatcher active={mapActive} />
        {!readOnly && <MapClickHandler disabled={readOnly} onPick={(lat, lng) => onPositionChange({ lat, lng })} />}
        {position && (
          <>
            <Marker
              position={[position.lat, position.lng]}
              draggable={!readOnly}
              eventHandlers={{
                dragend: (e) => {
                  const { lat, lng } = e.target.getLatLng()
                  onPositionChange({ lat, lng })
                },
              }}
            />
            <Circle
              center={[position.lat, position.lng]}
              radius={radius}
              pathOptions={{ color: '#2563eb', fillColor: '#3b82f6', fillOpacity: 0.15, weight: 2 }}
            />
          </>
        )}
      </MapContainer>
      {!position && !readOnly && (
        <p className="op-area-map-hint" aria-live="polite">
          Click the map to set the geofence center. No location is selected yet.
        </p>
      )}
      {!readOnly && (
        <DraftRadiusControls radius={radius} onRadiusChange={onRadiusChange} />
      )}
    </div>
  )
}

function DraftRadiusControls({ radius, onRadiusChange }) {
  return (
    <div className="op-area-radius-controls">
      <label className="op-area-radius-label">
        <span>Radius (meters)</span>
        <input
          type="number"
          className="input"
          min={25}
          max={5000}
          step={1}
          value={radius}
          onChange={(e) => onRadiusChange(clampRadius(e.target.value))}
          aria-describedby="op-area-radius-hint"
        />
      </label>
      <input
        type="range"
        className="op-area-radius-slider"
        min={25}
        max={5000}
        step={5}
        value={radius}
        onChange={(e) => onRadiusChange(clampRadius(e.target.value))}
        aria-label="Geofence radius slider"
      />
      <p id="op-area-radius-hint" className="text-caption" style={{ color: 'var(--slate-500)', margin: 0 }}>
        Allowed range: 25–5,000 m (default 100 m).
      </p>
    </div>
  )
}
