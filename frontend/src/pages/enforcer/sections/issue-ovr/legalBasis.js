export function legalBasisDetails(type = {}) {
  const reference = typeof type.legal_reference === 'string' ? type.legal_reference.trim() : ''
  const section = typeof type.legal_section === 'string' ? type.legal_section.trim() : ''
  let sourceUrl = null
  if (typeof type.legal_source_url === 'string' && type.legal_source_url.trim()) {
    try {
      const parsed = new URL(type.legal_source_url.trim())
      if (['http:', 'https:'].includes(parsed.protocol) && parsed.hostname && !parsed.username && !parsed.password) {
        sourceUrl = parsed.href
      }
    } catch { /* malformed or relative URLs are not linkable */ }
  }
  return { reference, section, sourceUrl }
}
