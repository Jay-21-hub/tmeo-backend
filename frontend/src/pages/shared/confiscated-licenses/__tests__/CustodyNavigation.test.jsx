// @vitest-environment jsdom
import { it, expect, vi, afterEach, beforeEach } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router-dom'
import Sidebar from '../../../../components/layout/Sidebar'
import ConfiscatedLicenses from '../ConfiscatedLicenses'
import useCustodyNavigation, { custodyRoute } from '../hooks/useCustodyNavigation'
import { detailOf, listBody, row, SUMMARY } from './custodyTestUtils'

const get = vi.fn()
const post = vi.fn()
vi.mock('../../../../services/api', () => ({ default: { get: (...a) => get(...a), post: (...a) => post(...a) } }))
vi.mock('../../../../context/useToast', () => ({ useToast: () => ({ success: vi.fn() }) }))

function Portal({ role }) {
  const nav = useCustodyNavigation(role)
  const location = useLocation()
  return <>
    <output>{location.pathname}</output>
    <Sidebar role={role} page={nav.page} setPage={nav.setPage} isOpen />
    {nav.page.startsWith('custody') && <ConfiscatedLicenses key={nav.page} role={role} {...nav} />}
  </>
}

const mount = (role, path) => render(<MemoryRouter initialEntries={[path]}><Portal role={role} /></MemoryRouter>)
const btn = name => screen.getByRole('button', { name })
const click = name => fireEvent.click(btn(name))

beforeEach(() => {
  window.innerWidth = 1280
  get.mockReset()
  get.mockImplementation(async url => {
    if (url.endsWith('summary/')) return { data: { ...SUMMARY, overview: { receipts: 18, current: 12, ready: 4, released: 6, legacy: 9 } } }
    if (url.endsWith('history/')) return { data: { events: [{ id: 9, key: 'v1', custody_id: 32, actor_name: 'Receiver', event_type: 'license_received', created_at: '2026-01-01T17:30:00Z' }] } }
    if (url.endsWith('timeline/')) return { data: { results: [] } }
    if (url.endsWith('v1/')) return { data: detailOf({ payment_status: 'pending', original_violation_id: 41 }) }
    if (url.endsWith('search/')) return { data: { results: [{ id: 1, violator_name: 'Test person', ovr_number: 'MATCH' }] } }
    if (url.endsWith('review/')) return { data: { ...detailOf(), receiver: 'Staff', review_token: 'test' } }
    return { data: listBody([row({ received_at: null, payment_status: 'paid' })]) }
  })
})
afterEach(() => { cleanup(); vi.restoreAllMocks() })

it.each(['admin', 'staff'])('expands and restores %s detail on direct access', async role => {
  const path = '/' + role + '/custody/directory/v1'
  mount(role, path)
  expect(btn('License Custody').getAttribute('aria-expanded')).toBe('true')
  expect(btn('Licenses in Custody').getAttribute('aria-current')).toBe('page')
  expect(await screen.findByText('#41')).toBeTruthy()
  expect(btn('Mark Ready for Release').disabled).toBe(true)
  click('Back to Licenses in Custody')
  expect(await screen.findByText('Reported confiscation')).toBeTruthy()
  expect(screen.getByRole('cell', { name: 'Paid' })).toBeTruthy()
  expect(screen.getAllByText('Not recorded').length).toBeGreaterThan(1)
  click(/View license/)
  expect(screen.getByText(path)).toBeTruthy()
  cleanup()
  mount(role, path)
  expect(await screen.findByText('#41')).toBeTruthy()
})

it('keeps groups independent and opens global history only for Admin', async () => {
  mount('admin', '/admin')
  click('License Custody')
  click('Manage Enforcers')
  expect(btn('Custody Overview')).toBeTruthy()
  click('Custody Overview')
  expect(await screen.findByText('18')).toBeTruthy()
  expect(screen.getByText('Receiver')).toBeTruthy()
  click('Custody History')
  expect(await screen.findByText('Global custody transactions')).toBeTruthy()
  click('LC-32')
  expect(await screen.findByText('#41')).toBeTruthy()
})

it('limits staff history to record timelines and scopes release requests', async () => {
  mount('staff', '/staff/custody/history')
  expect(screen.queryByRole('button', { name: 'Custody Overview' })).toBeNull()
  expect(get.mock.calls.some(([url]) => url.endsWith('/history/'))).toBe(false)
  click('Release License')
  await waitFor(() => expect(get.mock.calls.some(([, cfg]) =>
    cfg.params?.status === 'ready_for_release' && cfg.params.scope === 'release')).toBe(true))
  expect(screen.queryByRole('tab', { name: /Released/ })).toBeNull()
})

it('restores the wizard, guards unfinished work and redirects after confirmation', async () => {
  mount('staff', '/staff/custody/receive')
  const input = screen.getByLabelText(/License number, OVR/)
  fireEvent.change(input, { target: { value: 'MATCH' } })
  vi.spyOn(window, 'confirm').mockReturnValue(false)
  click('Cancel')
  click('Custody History')
  expect(input.value).toBe('MATCH')
  expect(window.confirm).toHaveBeenCalledTimes(2)
  click('Search')
  fireEvent.click(await screen.findByRole('button', { name: /MATCH/ }))
  fireEvent.click(await screen.findByRole('button', { name: 'Continue' }))
  fireEvent.change(screen.getByLabelText('Storage reference'), { target: { value: 'A1' } })
  fireEvent.click(screen.getByRole('checkbox'))
  click('Review and Confirm')
  post.mockResolvedValueOnce({ data: { key: 'v1' } })
  click('Confirm Receipt')
  expect(await screen.findByText('/staff/custody/directory/v1')).toBeTruthy()
})

it('rejects role mismatches and preserves legacy links', () => {
  expect(custodyRoute('staff', '/staff/custody/overview')).toBeNull()
  expect(custodyRoute('staff', '/admin/custody')).toBeNull()
  expect(custodyRoute('enforcer', '/enforcer/custody')).toBeNull()
  expect(custodyRoute('admin', '/admin/confiscated-licenses').page).toBe('custody')
})

it('returns to the directory after confirmed cancellation', async () => {
  mount('admin', '/admin/custody/receive')
  fireEvent.change(screen.getByLabelText(/License number, OVR/), { target: { value: 'TEST' } })
  vi.spyOn(window, 'confirm').mockReturnValue(true)
  click('Cancel')
  expect(await screen.findByText('/admin/custody/directory')).toBeTruthy()
  expect(btn('Licenses in Custody').getAttribute('aria-current')).toBe('page')
})

it('offers accessible collapsed navigation and Escape dismissal', () => {
  render(<Sidebar role="admin" page="dashboard" setPage={vi.fn()} collapsed />)
  click('License Custody')
  fireEvent.keyDown(btn('Receive License'), { key: 'Escape' })
  expect(btn('License Custody').getAttribute('aria-expanded')).toBe('false')
  expect(document.activeElement).toBe(btn('License Custody'))
})

it('closes the mobile drawer on selection', () => {
  window.innerWidth = 390
  const close = vi.fn()
  render(<Sidebar role="staff" page="dashboard" setPage={vi.fn()} collapsed isOpen onClose={close} />)
  click('License Custody')
  click('Receive License')
  expect(close).toHaveBeenCalled()
})


it('filters global history on the server and preserves staff scope', async () => {
  mount('admin', '/admin/custody/history')
  await screen.findByText('Global custody transactions')
  fireEvent.change(screen.getByLabelText('Search custody history'), { target: { value: 'LC-32' } })
  fireEvent.change(screen.getByLabelText('Transaction type'), { target: { value: 'receive' } })
  click('Apply filters')
  await waitFor(() => expect(get.mock.calls.some(([url, cfg]) => url.endsWith('/history/') &&
    cfg.params.search === 'LC-32' && cfg.params.operation === 'receive' && cfg.params.page === 1)).toBe(true))
  click('Clear filters')
  await waitFor(() => expect(screen.getByLabelText('Search custody history').value).toBe(''))
})


it('opens an exact overview metric filter and resets release page filters', async () => {
  mount('admin', '/admin/custody/overview')
  fireEvent.click(await screen.findByRole('button', { name: 'View In physical custody' }))
  await waitFor(() => expect(get.mock.calls.some(([url, cfg]) => url.endsWith('/confiscated-licenses/') && cfg.params.metric === 'current' && !cfg.params.status)).toBe(true))
  expect(screen.getByText('Overview filter: In physical custody')).toBeTruthy()
  click('Remove overview filter')
  await waitFor(() => expect(screen.queryByText('Overview filter: In physical custody')).toBeNull())
  click('Release License')
  await waitFor(() => expect(get.mock.calls.some(([url, cfg]) => url.endsWith('/confiscated-licenses/') && cfg.params.scope === 'release')).toBe(true))
})
