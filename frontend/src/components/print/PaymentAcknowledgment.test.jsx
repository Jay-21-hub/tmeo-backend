// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import api from '../../services/api'
import { generationRequest, generateAcknowledgment } from '../../services/acknowledgments'
import Preview from './PaymentAcknowledgmentPreview'

vi.mock('../../services/api', () => ({ default: { post: vi.fn() } }))
const doc = {
  violation_id: 7, reference: '12345678-1234-1234-1234-123456789012', status: 'current', revision: 2,
  ovr_number: '', motorist_name: 'A'.repeat(200), plate_number: 'TEST-1', or_number: 'Z'.repeat(50),
  amount_received: '1234.50', generated_at: '2026-01-01T18:04:05Z', received_by: 'PRIVATE',
}
const close = vi.fn()
const print = vi.fn()
const click = async text => fireEvent.click(await screen.findByText(text))
const events = () => api.post.mock.calls.map(([, body]) => body.event)
const mount = (data = doc) => render(<Preview doc={data} onClose={close} />)
beforeEach(() => {
  vi.clearAllMocks()
  api.post.mockResolvedValue({ data: doc })
  HTMLDialogElement.prototype.showModal = function () { this.open = true }
  HTMLDialogElement.prototype.close = function () { this.open = false }
  const original = Object.getOwnPropertyDescriptor(HTMLIFrameElement.prototype, 'contentWindow').get
  vi.spyOn(HTMLIFrameElement.prototype, 'contentWindow', 'get').mockImplementation(function () {
    const win = original.call(this)
    if (win) win.print = print
    return win
  })
})
afterEach(() => { cleanup(); vi.restoreAllMocks() })

it('prints server fields in Manila with blank signature, N/A and both widths', () => {
  mount()
  const slip = screen.getByRole('article')
  for (const value of [doc.reference, doc.motorist_name, doc.plate_number, doc.or_number, 'N/A',
    '₱1,234.50', 'Jan 2, 2026', '2:04:05', 'Not an official Treasury receipt.']) {
    expect(slip.textContent).toContain(value)
  }
  expect(slip.textContent).not.toContain('PRIVATE')
  expect(slip.querySelector('.ack-sign').textContent).toBe('Received by: Signature')
  expect(slip.style.width).toBe('80mm')
  fireEvent.change(screen.getByRole('combobox'), { target: { value: '58' } })
  expect(slip.style.width).toBe('58mm')
  expect(getComputedStyle(slip).overflowWrap).toBe('anywhere')
})

it('closes without payment or print calls', async () => {
  mount()
  await click('Close')
  expect(close).toHaveBeenCalledOnce()
  expect(api.post).not.toHaveBeenCalled()
})

it.each([{ ...doc, status: 'invalidated' }, null, { ...doc, generated_at: '' }])(
  'rejects unavailable snapshots', data => {
    mount(data)
    expect(screen.getByRole('alert')).toBeTruthy()
    expect(screen.queryByRole('article')).toBeNull()
    expect(screen.queryByText('Print')).toBeNull()
  })

async function dialogClosed() {
  await screen.findByText('I closed the print dialog')
  const frame = document.querySelector('iframe')
  expect(frame.contentDocument.body.querySelector('button')).toBeNull()
  expect(frame.contentDocument.querySelector('article').textContent).toContain(doc.reference)
  await act(async () => frame.contentWindow.dispatchEvent(new Event('afterprint')))
  expect(document.querySelector('iframe')).toBeNull()
}

it('audits cancellation and reprint with a fresh attempt and unchanged snapshot', async () => {
  mount()
  await click('Print')
  await dialogClosed()
  expect(events()).toEqual(['requested', 'closed'])
  await click('Printing Failed or Cancelled')
  await click('Reprint')
  await dialogClosed()
  await click('Printed Successfully')
  await screen.findByText('Printing confirmed.')
  expect(events()).toEqual(['requested', 'closed', 'cancelled', 'requested', 'closed', 'confirmed'])
  expect(print).toHaveBeenCalledTimes(2)
  const calls = api.post.mock.calls
  expect(calls[0][1].attempt_id).not.toBe(calls[3][1].attempt_id)
  for (const [url, body] of calls) {
    expect(url).toBe(`/api/violations/7/acknowledgments/${doc.reference}/print-events/`)
    expect(body.revision).toBe(2)
  }
  expect(screen.getByRole('article').textContent).toContain('2:04:05')
})

it('retries recording success without reopening the printer', async () => {
  mount()
  await click('Print')
  await dialogClosed()
  api.post.mockRejectedValueOnce(new Error('private'))
  await click('Printed Successfully')
  await click('Retry saving')
  await screen.findByText('Printing confirmed.')
  expect(print).toHaveBeenCalledOnce()
  expect(api.post.mock.calls[2]).toEqual(api.post.mock.calls[3])
})

it('opens the Review print action once without treating closure as success', async () => {
  render(<Preview doc={doc} printOnOpen onClose={close} />)
  await dialogClosed()
  expect(print).toHaveBeenCalledOnce()
  expect(events()).toEqual(['requested', 'closed'])
  await click('Printing Failed or Cancelled')
  await screen.findByText('Reprint')
  expect(events()).toEqual(['requested', 'closed', 'cancelled'])
})

it('stops stale printing before opening the browser dialog', async () => {
  api.post.mockRejectedValueOnce({ response: { status: 409 } })
  mount()
  await click('Print')
  expect((await screen.findByRole('alert')).textContent).toContain('reload')
  expect(print).not.toHaveBeenCalled()
})

it('keeps generation request IDs across retries', async () => {
  const payload = generationRequest({ or_number: 'X' })
  await generateAcknowledgment(7, payload)
  await generateAcknowledgment(7, payload)
  expect(api.post.mock.calls[0]).toEqual(api.post.mock.calls[1])
  expect(payload.request_id).toBeTruthy()
})

it('records browser failure and lets staff try again without confirming', async () => {
  print.mockImplementationOnce(() => { throw new Error('Printer unavailable') })
  mount()
  await click('Print')
  await screen.findByRole('alert')
  expect(events()).toEqual(['requested', 'failed'])
  await click('Reprint')
  await dialogClosed()
  await click('Try Again')
  await dialogClosed()
  expect(events()).toEqual(['requested', 'failed', 'requested', 'closed', 'cancelled', 'requested', 'closed'])
})


it('shows a shorter server display reference while retaining the immutable document identifier', () => {
  mount({ ...doc, display_reference: 'TMEO-ACK-2026-000042' })
  expect(screen.getByRole('article').textContent).toContain('TMEO-ACK-2026-000042')
  expect(screen.getByRole('article').textContent).not.toContain(doc.reference)
})
