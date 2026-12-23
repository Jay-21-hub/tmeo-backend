// @vitest-environment jsdom
import { it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/react'
import ReceiveLicense from '../components/ReceiveLicense'

const get = vi.fn()
const post = vi.fn()
const success = vi.fn()
vi.mock('../../../../services/api', () => ({
  default: { get: (...args) => get(...args), post: (...args) => post(...args) },
}))
vi.mock('../../../../context/useToast', () => ({ useToast: () => ({ success, warning: vi.fn() }) }))

const record = {
  key: 'v2', owner_name: 'Driver Two', license_number: 'D123', ticket_number: 'OVR2',
  violations: ['Parking'], plate_number: 'ABC123', enforcer: 'Officer', payment_status: 'Pending',
  date_issued: '2026-03-02T18:00:00Z', receiver: 'Staff 1', version: 0, review_token: 'token',
}
const button = name => screen.getByRole('button', { name })
const click = name => fireEvent.click(button(name))
const fill = (label, value) => fireEvent.change(screen.getByLabelText(label), { target: { value } })
const done = vi.fn()
beforeEach(() => {
  vi.resetAllMocks()
  render(<ReceiveLicense onCancel={vi.fn()} onComplete={done} />)
})
afterEach(cleanup)

async function select(overrides = {}) {
  get.mockResolvedValueOnce({ data: { results: [1, 2].map(id => ({
    id, ovr_number: 'OVR' + id, violator_name: 'Driver ' + id,
  })) } }).mockResolvedValueOnce({ data: { ...record, ...overrides } })
  fill(/License number,/, 'Driver')
  click('Search')
  await screen.findByRole('button', { name: /OVR2/ })
  expect(get).toHaveBeenCalledTimes(1)
  click(/OVR2/)
  await screen.findByText('Parking')
  expect(get.mock.calls[1][0]).toMatch(/v2\/review\/$/)
}

it('requires explicit selection and physical confirmation, and keeps details on back', async () => {
  await select()
  expect(screen.getByText('ABC123')).toBeTruthy()
  expect(screen.getByText('Officer')).toBeTruthy()
  expect(screen.getByText('Pending')).toBeTruthy()
  click('Continue')
  expect(button('Review and Confirm').disabled).toBe(true)
  fill('Storage reference', 'Shelf 4')
  expect(button('Review and Confirm').disabled).toBe(true)
  fireEvent.click(screen.getByRole('checkbox'))
  click('Review and Confirm')
  expect(screen.getByText('Staff 1')).toBeTruthy()
  click('Back')
  expect(screen.getByLabelText('Storage reference').value).toBe('Shelf 4')
  expect(post).not.toHaveBeenCalled()
})

it('requires a valid missing number and retries a lost response with the same ID', async () => {
  await select({ license_number: '' })
  click('Continue')
  fill('Storage reference', 'Tray')
  fireEvent.click(screen.getByRole('checkbox'))
  fill('Number on physical license', '???')
  expect(button('Review and Confirm').disabled).toBe(true)
  fill('Number on physical license', 'N01-123')
  click('Review and Confirm')
  post.mockRejectedValueOnce(new Error('timeout')).mockResolvedValueOnce({ data: { key: 'v2', replayed: true } })
  click('Confirm Receipt')
  click('Confirm Receipt')
  await screen.findByRole('alert')
  expect(post).toHaveBeenCalledTimes(1)
  expect(success).not.toHaveBeenCalled()
  click('Confirm Receipt')
  await waitFor(() => expect(done).toHaveBeenCalledWith('v2'))
  expect(post.mock.calls[0]).toEqual(post.mock.calls[1])
  expect(post.mock.calls[0][1]).toMatchObject({ missing_license_number: 'N01-123', physical_confirmation: true })
  expect(success).toHaveBeenCalledTimes(1)
})

it('shows search errors and permits a new search', async () => {
  get.mockRejectedValueOnce(new Error('offline'))
  fill(/License number,/, 'OVR')
  click('Search')
  await screen.findByRole('alert')
  expect(button('Search').disabled).toBe(false)
})

it('blocks receiving released records', async () => {
  await select({ status: 'released' })
  expect(button('Continue').disabled).toBe(true)
})
