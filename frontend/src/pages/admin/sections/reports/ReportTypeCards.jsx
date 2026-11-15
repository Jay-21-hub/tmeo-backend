import { useState } from 'react'
import { ChevronDown, ChevronUp } from 'lucide-react'
import { REPORT_TYPES, PRIMARY_REPORT_IDS } from './reportsConfig'

/** Selecting a card only SELECTS the report. Generating is an explicit action. */
export default function ReportTypeCards({ selectedId, onSelect }) {
  const [expanded, setExpanded] = useState(false)

  const hiddenCount = REPORT_TYPES.filter(r => !PRIMARY_REPORT_IDS.includes(r.id)).length
  // When collapsed, a selected report from "more" stays visible so the page never loses it.
  const visible = expanded
    ? REPORT_TYPES
    : REPORT_TYPES.filter(r => PRIMARY_REPORT_IDS.includes(r.id) || r.id === selectedId)

  return (
    <div style={{ marginBottom: 20 }}>
      <div id="report-cards" role="radiogroup" aria-label="Report type" className="kpi-grid">
        {visible.map((r) => {
          const Icon = r.icon
          const selected = selectedId === r.id
          return (
            <button
              key={r.id} type="button" role="radio" aria-checked={selected}
              onClick={() => onSelect(r.id)}
              className="card card-padded card-interactive"
              style={{
                textAlign: 'left', cursor: 'pointer', font: 'inherit', color: 'inherit',
                borderLeft: `4px solid ${r.accent}`,
                outline: selected ? '2px solid var(--blue-600)' : undefined, outlineOffset: -2,
                boxShadow: selected ? 'var(--shadow-md)' : undefined,
              }}
            >
              <span style={{ display: 'inline-flex', padding: 10, borderRadius: 'var(--radius-md)', background: r.iconBg, marginBottom: 10 }}>
                <Icon size={20} color={r.accent} aria-hidden="true" />
              </span>
              <span className="text-title" style={{ display: 'block', lineHeight: 1.35 }}>{r.title}</span>
              <span className="text-caption" style={{ display: 'block', marginTop: 4, lineHeight: 1.5 }}>{r.desc}</span>
            </button>
          )
        })}
      </div>

      <button
        type="button" className="btn btn-ghost btn-sm" style={{ marginTop: 10 }}
        aria-expanded={expanded} aria-controls="report-cards"
        onClick={() => setExpanded(v => !v)}
      >
        {expanded ? <ChevronUp size={14} aria-hidden="true" /> : <ChevronDown size={14} aria-hidden="true" />}
        {expanded ? 'Show fewer reports' : `More reports (${hiddenCount})`}
      </button>
    </div>
  )
}
