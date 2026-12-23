import { describe, expect, it } from 'vitest'
import { legalBasisRows } from './legalBasis'

describe('legal basis display', () => {
  it('shows saved reference, provision, and source', () => {
    expect(legalBasisRows({
      legal_reference: 'Synthetic Ordinance 1',
      legal_section: 'Section 2',
      legal_source_url: 'https://example.test/law',
    })).toEqual([
      { label: 'Law or Ordinance', value: 'Synthetic Ordinance 1' },
      { label: 'Section or Provision', value: 'Section 2' },
      { label: 'Official Source', value: 'https://example.test/law', href: 'https://example.test/law' },
    ])
  })

  it('labels legacy records without a legal basis', () => {
    expect(legalBasisRows()).toEqual([{ label: 'Legal Basis', value: 'Not yet specified' }])
  })
})
