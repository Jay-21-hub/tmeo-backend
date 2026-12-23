export function legalBasisRows(type = {}) {
  const rows = []
  if (type.legal_reference) rows.push({ label: 'Law or Ordinance', value: type.legal_reference })
  if (type.legal_section) rows.push({ label: 'Section or Provision', value: type.legal_section })
  if (type.legal_source_url) rows.push({ label: 'Official Source', value: type.legal_source_url, href: type.legal_source_url })
  return rows.length ? rows : [{ label: 'Legal Basis', value: 'Not yet specified' }]
}
