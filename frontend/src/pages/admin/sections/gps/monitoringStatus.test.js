import { describe, it, expect } from 'vitest'
import { complianceDisplay, presenceDisplay } from './monitoringStatus'

describe('Admin assigned-area monitoring labels', () => {
  it('distinguishes initial absence from departure', () => {
    expect(complianceDisplay({ assigned_area_compliance: 'OUTSIDE_CONFIRMED', incident_reason: 'initial_outside' }).label).toBe('Not Yet in Assigned Area')
    expect(complianceDisplay({ assigned_area_compliance: 'OUTSIDE_CONFIRMED', incident_reason: 'after_entry' }).label).toBe('Outside Assigned Area')
  })
  it('does not label stale or missing GPS as outside', () => {
    expect(complianceDisplay({ assigned_area_compliance: 'LOCATION_UNAVAILABLE', incident_reason: 'initial_outside' }).label).toBe('GPS Unavailable')
  })
  it('keeps GPS presence independent of duty', () => {
    expect(presenceDisplay({ status: 'on_duty', gps_presence: 'not_reporting' }).label).toBe('GPS Offline / No Fix')
    expect(presenceDisplay({ status: 'off_duty', gps_presence: 'not_expected' }).label).toBe('GPS Not Expected')
  })
  it('distinguishes uncertain, suspended and pending results', () => {
    expect(complianceDisplay({ assigned_area_compliance: 'UNCERTAIN' }).tone).toBe('warning')
    expect(complianceDisplay({ assigned_area_compliance: 'SUSPENDED' }).tone).toBe('neutral')
    expect(complianceDisplay({ assigned_area_compliance: 'OUTSIDE_PENDING_VERIFICATION' }).tone).toBe('warning')
  })
})
