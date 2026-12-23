export function presenceDisplay(row) {
  if (row.gps_presence === 'reporting') return { label: 'Recent location update', tone: 'success' }
  if (row.gps_presence === 'not_reporting') return { label: 'Location unavailable', tone: 'warning' }
  return { label: 'Off duty · updates not expected', tone: 'neutral' }
}

export function lastLocationUpdate(row) {
  if (!row.last_seen) return null
  const date = new Date(row.last_seen)
  if (Number.isNaN(date.getTime())) return null
  return new Intl.DateTimeFormat('en-PH', {
    timeZone: 'Asia/Manila', year: 'numeric', month: 'short', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: true,
  }).format(date)
}

export function complianceDisplay(row) {
  const states = {
    INSIDE: ['Within Assigned Area', 'success'],
    OUTSIDE_CONFIRMED: [row.incident_reason === 'initial_outside' ? 'Not Yet in Assigned Area' : 'Outside Assigned Area', 'danger'],
    OUTSIDE_PENDING_VERIFICATION: ['Verifying Outside Location', 'warning'],
    UNCERTAIN: ['Boundary Uncertain', 'warning'],
    LOCATION_UNAVAILABLE: ['Location unavailable', 'warning'],
    SUSPENDED: ['Compliance Suspended', 'neutral'],
    INACTIVE: ['Off Duty', 'neutral'],
    NOT_CONFIGURED: ['Area Not Configured', 'warning'],
    NOT_APPLICABLE: ['Not Applicable', 'neutral'],
  }
  const [label, tone] = states[row.assigned_area_compliance] || ['Verification Unavailable', 'neutral']
  return { label, tone }
}
