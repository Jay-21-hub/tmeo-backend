// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor, cleanup, within } from '@testing-library/react'

const get = vi.fn()
const post = vi.fn()
const patch = vi.fn()
vi.mock('../../../../services/api', () => ({
  default: {
    get: (...a) => get(...a),
    post: (...a) => post(...a),
    patch: (...a) => patch(...a),
  },
}))

const toast = { success: vi.fn(), danger: vi.fn(), warning: vi.fn(), info: vi.fn() }
vi.mock('../../../../context/useToast', () => ({ useToast: () => toast }))

vi.mock('./OperationalAreaMapPicker', () => ({
  default: ({ onPositionChange, readOnly }) => (
    readOnly ? <div data-testid="map-readonly" /> : (
      <button
        type="button"
        data-testid="map-simulate-click"
        onClick={() => onPositionChange?.({ lat: 13.93, lng: 121.61 })}
      >
        Simulate map click
      </button>
    )
  ),
}))

import OperationalAreas from './OperationalAreas'

const SAMPLE_AREAS = [
  {
    id: 1,
    name: 'City Hall',
    description: 'Main post',
    latitude: 13.93,
    longitude: 121.61,
    radius_meters: 100,
    is_active: true,
    updated_at: '2026-12-01T10:00:00Z',
    created_at: '2026-11-01T10:00:00Z',
  },
  {
    id: 2,
    name: 'Market Zone',
    description: '',
    latitude: 13.94,
    longitude: 121.62,
    radius_meters: 200,
    is_active: false,
    updated_at: '2026-12-02T10:00:00Z',
    created_at: '2026-11-02T10:00:00Z',
  },
]

beforeEach(() => {
  get.mockReset()
  post.mockReset()
  patch.mockReset()
  Object.values(toast).forEach((f) => f.mockReset())
  get.mockResolvedValue({ data: SAMPLE_AREAS })
})

afterEach(cleanup)

describe('Operational Areas directory', () => {
  it('loads and lists areas from the API', async () => {
    render(<OperationalAreas />)
    expect(await screen.findByText('City Hall')).toBeTruthy()
    expect(screen.getByText('Market Zone')).toBeTruthy()
    expect(get).toHaveBeenCalledWith('/api/enforcers/operational-areas/')
  })

  it('filters by search and status client-side', async () => {
    render(<OperationalAreas />)
    await screen.findByText('City Hall')
    fireEvent.change(screen.getByLabelText(/search operational areas/i), { target: { value: 'market' } })
    expect(screen.queryByText('City Hall')).toBeNull()
    expect(screen.getByText('Market Zone')).toBeTruthy()
    fireEvent.change(screen.getByLabelText(/filter by status/i), { target: { value: 'inactive' } })
    expect(screen.getByText('Market Zone')).toBeTruthy()
  })

  it('shows empty state when API returns no rows', async () => {
    get.mockResolvedValue({ data: [] })
    render(<OperationalAreas />)
    expect(await screen.findByText(/no operational areas yet/i)).toBeTruthy()
  })

  it('shows error and retry on API failure', async () => {
    get.mockRejectedValue(new Error('network'))
    render(<OperationalAreas />)
    expect(await screen.findByText(/failed to load operational areas/i)).toBeTruthy()
    get.mockResolvedValue({ data: SAMPLE_AREAS })
    fireEvent.click(screen.getByRole('button', { name: /retry/i }))
    expect(await screen.findByText('City Hall')).toBeTruthy()
  })

  it('shows unauthorized message on 403', async () => {
    get.mockRejectedValue({ response: { status: 403 } })
    render(<OperationalAreas />)
    expect(await screen.findByText(/not authorized/i)).toBeTruthy()
  })
})

describe('Add Area wizard', () => {
  const openWizard = async () => {
    render(<OperationalAreas />)
    await screen.findByText('City Hall')
    fireEvent.click(screen.getByRole('button', { name: /^add area$/i }))
    expect(await screen.findByText(/add operational area/i)).toBeTruthy()
  }

  it('navigates steps and validates required name', async () => {
    await openWizard()
    fireEvent.click(screen.getByRole('button', { name: /^next$/i }))
    expect(await screen.findByText(/area name is required/i)).toBeTruthy()
    fireEvent.change(screen.getByLabelText(/area name/i), { target: { value: 'New Post' } })
    fireEvent.click(screen.getByRole('button', { name: /^next$/i }))
    expect(await screen.findByTestId('map-simulate-click')).toBeTruthy()
  })

  it('requires map selection and supports wizard navigation', async () => {
    await openWizard()
    fireEvent.change(screen.getByLabelText(/area name/i), { target: { value: 'New Post' } })
    fireEvent.click(screen.getByRole('button', { name: /^next$/i }))
    fireEvent.click(screen.getByRole('button', { name: /^next$/i }))
    expect(await screen.findByRole('alert')).toBeTruthy()
    fireEvent.click(screen.getByTestId('map-simulate-click'))
    fireEvent.click(screen.getByRole('button', { name: /^next$/i }))
    expect(await screen.findByText(/confirm the details/i)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: /^back$/i }))
    expect(screen.getByLabelText(/latitude/i)).toBeTruthy()
  })

  it('creates area via POST and refreshes list', async () => {
    await openWizard()
    fireEvent.change(screen.getByLabelText(/area name/i), { target: { value: 'New Post' } })
    fireEvent.click(screen.getByRole('button', { name: /^next$/i }))
    fireEvent.click(screen.getByTestId('map-simulate-click'))
    fireEvent.click(screen.getByRole('button', { name: /^next$/i }))
    post.mockResolvedValue({ data: { id: 9 } })
    fireEvent.click(screen.getByRole('button', { name: /^save area$/i }))
    await waitFor(() => expect(post).toHaveBeenCalled())
    expect(post.mock.calls[0][1]).toMatchObject({
      name: 'New Post',
      latitude: 13.93,
      longitude: 121.61,
    })
    await waitFor(() => expect(toast.success).toHaveBeenCalled())
    expect(get.mock.calls.length).toBeGreaterThan(1)
  })

  it('retains input when create fails and blocks duplicate submit', async () => {
    await openWizard()
    fireEvent.change(screen.getByLabelText(/area name/i), { target: { value: 'Dup Name' } })
    fireEvent.click(screen.getByRole('button', { name: /^next$/i }))
    fireEvent.click(screen.getByTestId('map-simulate-click'))
    fireEvent.click(screen.getByRole('button', { name: /^next$/i }))
    post.mockRejectedValue({ response: { status: 400, data: { name: ['An active operational area with this name already exists.'] } } })
    fireEvent.click(screen.getByRole('button', { name: /^save area$/i }))
    await waitFor(() => expect(screen.getByText(/already exists/i)).toBeTruthy())
    expect(screen.getByDisplayValue('Dup Name')).toBeTruthy()
  })
})

describe('View, edit, activate/deactivate', () => {
  it('opens view details without PATCH', async () => {
    render(<OperationalAreas />)
    await screen.findByText('City Hall')
    const row = screen.getByText('City Hall').closest('tr')
    fireEvent.click(within(row).getByRole('button', { name: /view city hall/i }))
    expect(await screen.findByText(/operational area details/i)).toBeTruthy()
    expect(patch).not.toHaveBeenCalled()
  })

  it('opens edit wizard and PATCHes on save', async () => {
    render(<OperationalAreas />)
    await screen.findByText('City Hall')
    const row = screen.getByText('City Hall').closest('tr')
    fireEvent.click(within(row).getByRole('button', { name: /edit city hall/i }))
    expect(await screen.findByText(/edit operational area/i)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: /^next$/i }))
    const ack = screen.getByRole('checkbox')
    fireEvent.click(ack)
    fireEvent.click(screen.getByRole('button', { name: /^next$/i }))
    patch.mockResolvedValue({ data: { ...SAMPLE_AREAS[0], name: 'City Hall Updated' } })
    fireEvent.click(screen.getByRole('button', { name: /^save changes$/i }))
    await waitFor(() => expect(patch).toHaveBeenCalled())
  })

  it('deactivate requires confirmation', async () => {
    render(<OperationalAreas />)
    await screen.findByText('City Hall')
    const row = screen.getByText('City Hall').closest('tr')
    fireEvent.click(within(row).getByRole('button', { name: /deactivate city hall/i }))
    expect(await screen.findByText(/deactivate operational area/i)).toBeTruthy()
    post.mockResolvedValue({ data: { ...SAMPLE_AREAS[0], is_active: false } })
    fireEvent.click(screen.getByRole('button', { name: /^deactivate$/i }))
    await waitFor(() => expect(post).toHaveBeenCalledWith('/api/enforcers/operational-areas/1/deactivate/', {}))
  })
})