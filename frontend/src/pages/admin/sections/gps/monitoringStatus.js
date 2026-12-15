export function presenceDisplay(row) {
  if (row.gps_presence === 'reporting') return { label: 'GPS Online', tone: 'success' }
  if (row.gps_presence === 'not_reporting') return { label: 'GPS Offline / No Fix', tone: 'warning' }
  return { label: 'GPS Not Expected', tone: 'neutral' }
}

export function complianceDisplay(row) {
  const states = {
    INSIDE: ['Within Assigned Area', 'success'],
    OUTSIDE_CONFIRMED: [row.incident_reason === 'initial_outside' ? 'Not Yet in Assigned Area' : 'Outside Assigned Area', 'danger'],
    OUTSIDE_PENDING_VERIFICATION: ['Verifying Outside Location', 'warning'],
    UNCERTAIN: ['Boundary Uncertain', 'warning'],
    LOCATION_UNAVAILABLE: ['GPS Unavailable', 'warning'],
    SUSPENDED: ['Compliance Suspended', 'neutral'],
    INACTIVE: ['Off Duty', 'neutral'],
    NOT_CONFIGURED: ['Area Not Configured', 'warning'],
    NOT_APPLICABLE: ['Not Applicable', 'neutral'],
  }
  const [label, tone] = states[row.assigned_area_compliance] || ['Verification Unavailable', 'neutral']
  return { label, tone }
}
