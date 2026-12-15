// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor, cleanup, within } from '@testing-library/react'

const get = vi.fn()
const post = vi.fn()
vi.mock('../../../../services/api', () => ({
  default: { get: (...a) => get(...a), post: (...a) => post(...a), delete: vi.fn() },
}))
const toast = { success: vi.fn(), danger: vi.fn(), warning: vi.fn(), info: vi.fn() }
vi.mock('../../../../context/useToast', () => ({ useToast: () => toast }))

vi.mock('./OperationalAreaMapPicker', () => ({
  default: ({ readOnly }) => (readOnly ? <div data-testid="map-preview" /> : null),
}))

vi.mock('./OperationalAreaWizard', () => ({
  default: ({ open, onClose, onSuccess }) => open ? (
    <div data-testid="area-wizard">
      <button type="button" onClick={() => onSuccess?.()}>Simulate save area</button>
      <button type="button" onClick={onClose}>Cancel wizard</button>
    </div>
  ) : null,
}))

import TeamScheduling from './TeamScheduling'

const ENFORCERS = [
  { id: 1, full_name: 'Alpha Enforcer', id_number: 'E-1', badge_number: 'B1', is_active: true },
  { id: 2, full_name: 'Beta Enforcer', id_number: 'E-2', badge_number: 'B2', is_active: true },
]

const AREAS = [
  { id: 10, name: 'City Hall Post', radius_meters: 100, latitude: 13.93, longitude: 121.61, is_active: true },
]

const futureDate = () => {
  const d = new Date()
  d.setDate(d.getDate() + 2)
  return d.toISOString().slice(0, 10)
}

beforeEach(() => {
  get.mockReset()
  post.mockReset()
  Object.values(toast).forEach((f) => f.mockReset())
  get.mockImplementation((url) => {
    if (url.includes('operational-areas')) return Promise.resolve({ data: AREAS })
    if (url.includes('schedules')) return Promise.resolve({ data: [] })
    return Promise.resolve({ data: [] })
  })
})

afterEach(cleanup)

describe('TeamScheduling operational area integration', () => {
  it('loads active operational areas', async () => {
    render(<TeamScheduling enforcers={ENFORCERS} loading={false} />)
    expect(await screen.findByRole('combobox', { name: /operational area/i })).toBeTruthy()
    expect(get).toHaveBeenCalledWith(expect.stringContaining('operational-areas'))
  })

  it('shows empty state when no active areas', async () => {
    get.mockImplementation((url) => {
      if (url.includes('operational-areas')) return Promise.resolve({ data: [] })
      return Promise.resolve({ data: [] })
    })
    render(<TeamScheduling enforcers={ENFORCERS} loading={false} />)
    expect(await screen.findByText(/no active operational areas/i)).toBeTruthy()
  })

  it('opens wizard from Others option', async () => {
    render(<TeamScheduling enforcers={ENFORCERS} loading={false} />)
    await screen.findByRole('combobox', { name: /operational area/i })
    fireEvent.change(screen.getByRole('combobox', { name: /operational area/i }), { target: { value: '__create_new__' } })
    expect(await screen.findByTestId('area-wizard')).toBeTruthy()
  })

  it('submits operational_area_id in bulk payload after review', async () => {
    post.mockResolvedValue({ data: { status: 'ok', assigned: 1 } })
    render(<TeamScheduling enforcers={ENFORCERS} loading={false} />)
    await screen.findByRole('combobox', { name: /operational area/i })
    fireEvent.change(screen.getByRole('combobox', { name: /operational area/i }), { target: { value: '10' } })
    fireEvent.click(screen.getByRole('button', { name: /select alpha enforcer/i }))
    fireEvent.click(screen.getByRole('button', { name: /review assignment/i }))
    fireEvent.click(await screen.findByRole('button', { name: /^confirm assignment$/i }))
    await waitFor(() => expect(post).toHaveBeenCalled())
    const body = post.mock.calls[0][1]
    expect(body.operational_area_id).toBe(10)
    expect(body.assigned_area).toBeUndefined()
  })
})