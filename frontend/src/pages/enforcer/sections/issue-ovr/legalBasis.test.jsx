// @vitest-environment jsdom
import { cleanup, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { SelectedLegalBasis } from './Steps'

describe('Issue OVR selected legal basis', () => {
  afterEach(cleanup)
  it('shows the saved reference, section, and a safe source link', () => {
    render(<SelectedLegalBasis selectedViolations={[{
      id: 1, name: 'No Helmet', legal_reference: 'City Ordinance 12-34',
      legal_section: 'Section 5(a)', legal_source_url: 'https://lucena.example/ordinance',
    }]} />)
    const panel = screen.getByRole('region', { name: 'Selected violations legal basis' })
    expect(within(panel).getByText('Law or ordinance: City Ordinance 12-34')).toBeTruthy()
    expect(within(panel).getByText('Section or provision: Section 5(a)')).toBeTruthy()
    expect(within(panel).getByRole('link', { name: 'View source' }).getAttribute('rel')).toBe('noopener noreferrer')
  })

  it('uses the missing-information message for blank or legacy cached fields', () => {
    render(<SelectedLegalBasis selectedViolations={[{ id: 2, name: 'Old violation type' }]} />)
    expect(screen.getByText('Law or ordinance: Legal basis not yet specified.')).toBeTruthy()
    expect(screen.queryByRole('link', { name: 'View source' })).toBeNull()
  })

  it('shows a separate legal basis for every selected violation and rejects unsafe URLs', () => {
    render(<SelectedLegalBasis selectedViolations={[
      { id: 3, name: 'No Helmet', legal_reference: 'Ordinance A', legal_source_url: 'javascript:alert(1)' },
      { id: 4, name: 'Illegal Parking', legal_reference: '', legal_section: 'Section 9', legal_source_url: '//example.test/law' },
    ]} />)
    const panel = screen.getByRole('region', { name: 'Selected violations legal basis' })
    expect(within(panel).getByText('Law or ordinance: Ordinance A')).toBeTruthy()
    expect(within(panel).getByText('Section or provision: Section 9')).toBeTruthy()
    expect(within(panel).getAllByText('Law or ordinance: Legal basis not yet specified.')).toHaveLength(1)
    expect(within(panel).queryByRole('link', { name: 'View source' })).toBeNull()
  })
})
