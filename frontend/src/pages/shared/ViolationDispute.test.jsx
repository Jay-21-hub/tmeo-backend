// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import api from '../../services/api'
import ViolationDispute from './ViolationDispute'

vi.mock('../../services/api', () => ({ default: { get: vi.fn(), post: vi.fn() } }))

const ticket = { id: 22, name: 'Example', status: 'processing', items: ['Parking'], date_issued: '2026-01-03' }
const complaint = { id: 4, status: 'open', complaint_reason: 'Wrong plate', submitted_by_name: 'Staff',
  submitted_at: '2026-01-04' }
const data = { ticket, history: [complaint], evidence: [{ id: 5, url: '/photo.jpg', captured_at: '2026-01-03' }] }
const saved = vi.fn()
const show = admin => render(<ViolationDispute id={22} admin={admin} onClose={vi.fn()} onSaved={saved} />)
beforeEach(() => {
  vi.resetAllMocks()
  api.get.mockResolvedValue({ data })
  api.post.mockResolvedValue({ data: {} })
})
afterEach(cleanup)

it('records a trimmed complaint and optional supporting remarks for staff', async () => {
  api.get.mockResolvedValue({ data: { ...data, history: [] } })
  show(false)
  expect(screen.getByRole('status')).toBeTruthy()
  const reason = await screen.findByLabelText('Complaint reason')
  const submit = screen.getByRole('button', { name: 'Record complaint' })
  fireEvent.change(reason, { target: { value: '  ' } })
  expect(submit.disabled).toBe(true)
  fireEvent.change(reason, { target: { value: ' Wrong plate ' } })
  fireEvent.change(screen.getByLabelText(/Supporting remarks/), { target: { value: 'Photo 5' } })
  fireEvent.click(submit)
  await waitFor(() => expect(saved).toHaveBeenCalledWith('open'))
  expect(api.post).toHaveBeenCalledWith('/api/violations/22/disputes/', {
    complaint_reason: 'Wrong plate', remarks: 'Photo 5',
  })
})

it('shows evidence and history without resolution controls to staff', async () => {
  show(false)
  await screen.findByText('Wrong plate')
  expect(screen.getByRole('img').getAttribute('src')).toBe('/photo.jpg')
  expect(screen.queryByText('Decline Violation')).toBeNull()
  expect(screen.queryByText('Uphold Violation')).toBeNull()
  expect(screen.queryByText('Record complaint')).toBeNull()
})

it.each([['Uphold Violation', 'Confirm uphold', 'upheld'], ['Decline Violation', 'Confirm decline', 'declined']])(
  'requires a reason and explicit confirmation for %s', async (choice, confirm, decision) => {
    show(true)
    const button = await screen.findByRole('button', { name: choice })
    expect(button.disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('Decision reason'), { target: { value: 'Reviewed photo' } })
    fireEvent.click(button)
    expect(api.post).not.toHaveBeenCalled()
    fireEvent.click(screen.getByText('Back'))
    expect(api.post).not.toHaveBeenCalled()
    fireEvent.click(screen.getByText(choice))
    fireEvent.click(screen.getByText(confirm))
    await waitFor(() => expect(saved).toHaveBeenCalledWith(decision))
    expect(api.post).toHaveBeenCalledWith('/api/violations/22/disputes/4/resolve/', {
      decision, resolution_reason: 'Reviewed photo',
    })
  })

it('explains the decline restriction and permits upholding a paid ticket', async () => {
  api.get.mockResolvedValue({ data: { ...data, ticket: { ...ticket, status: 'paid' },
    decline_restriction: 'Payment is complete.' } })
  show(true)
  await screen.findByText('Payment is complete.')
  fireEvent.change(screen.getByLabelText('Decision reason'), { target: { value: 'Reviewed' } })
  expect(screen.getByRole('button', { name: 'Decline Violation' }).disabled).toBe(true)
  expect(screen.getByRole('button', { name: 'Uphold Violation' }).disabled).toBe(false)
})

it('recovers from load failure and surfaces a concurrent decision', async () => {
  api.get.mockRejectedValueOnce(new Error())
  api.post.mockRejectedValueOnce({ response: { data: { detail: 'Already resolved.' } } })
  show(true)
  fireEvent.click(await screen.findByText('Retry'))
  fireEvent.change(await screen.findByLabelText('Decision reason'), { target: { value: 'Reason' } })
  fireEvent.click(screen.getByRole('button', { name: 'Uphold Violation' }))
  fireEvent.click(screen.getByText('Confirm uphold'))
  await screen.findByText('Already resolved.')
  expect(saved).not.toHaveBeenCalled()
})
