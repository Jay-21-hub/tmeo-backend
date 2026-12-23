// @vitest-environment jsdom
import { fireEvent, render, screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import ReportResultsPanel from './ReportResultsPanel'

const payload = {
  meta: {
    report: 'status', title: 'Violations by Status', scope: 'Active + archived records',
    generated_at: '2026-12-22T10:00:00+08:00', generated_by: 'Admin', filters_applied: {},
    columns: [{ key: 'status', label: 'Status', type: 'text', align: 'left' }], notes: [],
  },
  summary: {},
  rows: [{ status: 'pending', status_label: 'Pending' }],
}

describe('ReportResultsPanel export options', () => {
  it('renders the three report downloads and calls the matching export handlers', () => {
    const onExportPdf = vi.fn()
    const onExportSpreadsheet = vi.fn()
    render(
      <ReportResultsPanel phase="data" reportId="status" payload={payload} stale={false} page={1} rowsPerPage={10}
        onSetPage={vi.fn()} onSetRowsPerPage={vi.fn()} onRetry={vi.fn()} onExportPdf={onExportPdf}
        onExportSpreadsheet={onExportSpreadsheet} exporting="" />,
    )

    const exports = screen.getByRole('region', { name: 'Report export options' })
    fireEvent.click(within(exports).getByRole('button', { name: 'PDF' }))
    fireEvent.click(within(exports).getByRole('button', { name: 'Excel (.xlsx)' }))
    fireEvent.click(within(exports).getByRole('button', { name: 'CSV' }))
    expect(onExportPdf).toHaveBeenCalledOnce()
    expect(onExportSpreadsheet.mock.calls).toEqual([['xlsx'], ['csv']])
  })

  it('keeps export options visible but disabled for stale or empty results', () => {
    const { rerender, container } = render(
      <ReportResultsPanel phase="data" reportId="status" payload={payload} stale page={1} rowsPerPage={10}
        onSetPage={vi.fn()} onSetRowsPerPage={vi.fn()} onRetry={vi.fn()} onExportPdf={vi.fn()}
        onExportSpreadsheet={vi.fn()} exporting="" />,
    )
    let exports = container.querySelector('[aria-label="Report export options"]')
    expect(within(exports).getByRole('button', { name: 'PDF' }).disabled).toBe(true)
    expect(within(exports).getByRole('button', { name: 'Excel (.xlsx)' }).disabled).toBe(true)
    expect(within(exports).getByRole('button', { name: 'CSV' }).disabled).toBe(true)

    rerender(
      <ReportResultsPanel phase="zero" reportId="status" payload={{ ...payload, rows: [] }} stale={false} page={1} rowsPerPage={10}
        onSetPage={vi.fn()} onSetRowsPerPage={vi.fn()} onRetry={vi.fn()} onExportPdf={vi.fn()}
        onExportSpreadsheet={vi.fn()} exporting="" />,
    )
    exports = container.querySelector('[aria-label="Report export options"]')
    expect(within(exports).getByRole('button', { name: 'PDF' }).disabled).toBe(true)
    expect(within(exports).getByRole('button', { name: 'Excel (.xlsx)' }).disabled).toBe(true)
    expect(within(exports).getByRole('button', { name: 'CSV' }).disabled).toBe(true)
  })
})
