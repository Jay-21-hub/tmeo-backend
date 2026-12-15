/** Mirrors backend enforcers/models.py operational area limits. */
export const OP_AREA_DEFAULT_RADIUS_M = 100
export const OP_AREA_MIN_RADIUS_M = 25
export const OP_AREA_MAX_RADIUS_M = 5000

/** Map framing only — not a confirmed post location until the admin clicks the map. */
export const OP_AREA_MAP_FRAME_CENTER = [13.9322, 121.617]
export const OP_AREA_MAP_DEFAULT_ZOOM = 14

export function clampRadius(n) {
  const v = Number(n)
  if (Number.isNaN(v)) return OP_AREA_DEFAULT_RADIUS_M
  return Math.min(OP_AREA_MAX_RADIUS_M, Math.max(OP_AREA_MIN_RADIUS_M, Math.round(v)))
}

export function parseApiFieldErrors(data) {
  if (!data || typeof data !== 'object') return {}
  const out = {}
  for (const [k, v] of Object.entries(data)) {
    if (Array.isArray(v)) out[k] = v[0]
    else if (typeof v === 'string') out[k] = v
  }
  return out
}