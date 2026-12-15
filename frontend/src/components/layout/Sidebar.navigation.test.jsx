// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, fireEvent, cleanup } from '@testing-library/react'
import Sidebar, { ENFORCER_NAV_CHILD_KEYS } from './Sidebar'

vi.mock('../../hooks/useBreakpoint', () => ({
  useBreakpoint: () => ({ isMobile: false }),
}))

afterEach(cleanup)

describe('Admin sidebar — Manage Enforcers group', () => {
  it('renders collapsible submenu items', () => {
    const setPage = vi.fn()
    render(
      <Sidebar
        page="dashboard"
        setPage={setPage}
        role="admin"
        onLogout={vi.fn()}
        collapsed={false}
        onToggleCollapse={vi.fn()}
      />,
    )
    const parent = screen.getByRole('button', { name: /manage enforcers/i })
    expect(parent.getAttribute('aria-expanded')).toBe('false')
    fireEvent.click(parent)
    expect(parent.getAttribute('aria-expanded')).toBe('true')
    expect(screen.getByRole('button', { name: /enforcer directory/i })).toBeTruthy()
    expect(screen.getByRole('button', { name: /team scheduling/i })).toBeTruthy()
    expect(screen.getByRole('button', { name: /operational areas/i })).toBeTruthy()
  })

  it('navigates to child pages and marks active state', () => {
    const setPage = vi.fn()
    const { rerender } = render(
      <Sidebar page="dashboard" setPage={setPage} role="admin" onLogout={vi.fn()} collapsed={false} onToggleCollapse={vi.fn()} />,
    )
    fireEvent.click(screen.getByRole('button', { name: /manage enforcers/i }))
    fireEvent.click(screen.getByRole('button', { name: /operational areas/i }))
    expect(setPage).toHaveBeenCalledWith('operational-areas')
    rerender(
      <Sidebar page="operational-areas" setPage={setPage} role="admin" onLogout={vi.fn()} collapsed={false} onToggleCollapse={vi.fn()} />,
    )
    const child = screen.getByRole('button', { name: /operational areas/i })
    expect(child.getAttribute('aria-current')).toBe('page')
    expect(ENFORCER_NAV_CHILD_KEYS).toContain('operational-areas')
  })

  it('keeps GPS Enforcer Tracking as a top-level item', () => {
    render(
      <Sidebar page="gps" setPage={vi.fn()} role="admin" onLogout={vi.fn()} collapsed={false} onToggleCollapse={vi.fn()} />,
    )
    const gps = screen.getByRole('button', { name: /gps enforcer tracking/i })
    expect(gps.getAttribute('aria-current')).toBe('page')
  })
})