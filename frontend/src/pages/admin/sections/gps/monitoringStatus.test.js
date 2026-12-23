import { describe, it, expect } from 'vitest'
import { complianceDisplay, presenceDisplay, lastLocationUpdate } from './monitoringStatus'

describe('Admin assigned-area monitoring labels', () => {
  it('distinguishes initial absence from departure', () => {
    expect(complianceDisplay({ assigned_area_compliance: 'OUTSIDE_CONFIRMED', incident_reason: 'initial_outside' }).label).toBe('Not Yet in Assigned Area')
    expect(complianceDisplay({ assigned_area_compliance: 'OUTSIDE_CONFIRMED', incident_reason: 'after_entry' }).label).toBe('Outside Assigned Area')
  })
  it('does not label stale or missing GPS as outside', () => {
    expect(complianceDisplay({ assigned_area_compliance: 'LOCATION_UNAVAILABLE', incident_reason: 'initial_outside' }).label).toBe('Location unavailable')
  })
  it('uses evidence-based recent, stale/missing, and off-duty labels', () => {
    expect(presenceDisplay({ status: 'on_duty', gps_presence: 'reporting' }).label).toBe('Recent location update')
    expect(presenceDisplay({ status: 'on_duty', gps_presence: 'not_reporting' }).label).toBe('Location unavailable')
    expect(presenceDisplay({ status: 'off_duty', gps_presence: 'not_expected' }).label).toBe('Off duty · updates not expected')
    expect(lastLocationUpdate({ last_seen: '2026-12-14T02:00:00Z' })).toContain('Dec 14, 2026, 10:00:00 AM')
    expect(lastLocationUpdate({ last_seen: null })).toBeNull()
  })
  it('distinguishes uncertain, suspended and pending results', () => {
    expect(complianceDisplay({ assigned_area_compliance: 'UNCERTAIN' }).tone).toBe('warning')
    expect(complianceDisplay({ assigned_area_compliance: 'SUSPENDED' }).tone).toBe('neutral')
    expect(complianceDisplay({ assigned_area_compliance: 'OUTSIDE_PENDING_VERIFICATION' }).tone).toBe('warning')
  })
})
