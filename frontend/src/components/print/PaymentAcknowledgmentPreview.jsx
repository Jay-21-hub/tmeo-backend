import { useEffect, useEffectEvent, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { isPrintable, printEvent } from '../../services/acknowledgments'
import PaymentAcknowledgmentPrintTemplate from './PaymentAcknowledgmentPrintTemplate'
import './acknowledgmentPreview.css'

export default function PaymentAcknowledgmentPreview({ doc, onClose, initialWidth = 80, printOnOpen = false }) {
  return createPortal(<Preview key={doc?.reference + '/' + doc?.status} doc={doc} onClose={onClose}
    initialWidth={initialWidth} printOnOpen={printOnOpen} />, document.body)
}

function Preview({ doc, onClose, initialWidth, printOnOpen }) {
  const dialog = useRef(null)
  const frame = useRef(null)
  const busy = useRef(false)
  const attempt = useRef(null)
  const [width, setWidth] = useState(Number(initialWidth) === 58 ? 58 : 80)
  const [stage, setStage] = useState('ready')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [reprint, setReprint] = useState(doc?.print_requested)
  const [retry, setRetry] = useState(null)

  useEffect(() => {
    const modal = dialog.current
    modal.showModal()
    return () => {
      modal.close()
      frame.current?.remove()
    }
  }, [])

  async function record(event, again = false) {
    if (busy.current) return
    busy.current = true
    setSaving(true)
    setError('')
    setRetry(null)
    let result
    try {
      if (event === 'requested') attempt.current ??= crypto.randomUUID()
      result = await printEvent(doc, attempt.current, event)
    } catch (e) {
      const status = e.response?.status
      if ([400, 401, 403, 404, 409].includes(status)) {
        setStage('blocked')
        setError('Access or document state changed. Close and reload the assessment.')
      } else {
        setError('Could not save the print event. Check your connection and retry.')
        setRetry({ event, again })
      }
      return
    } finally {
      busy.current = false
      setSaving(false)
    }
    if (!dialog.current) return
    if (event === 'requested') {
      setReprint(true)
      const fields = ['reference', 'display_reference', 'revision', 'violation_id', 'ovr_number', 'motorist_name',
        'plate_number', 'or_number', 'amount_received', 'generated_at', 'status']
      if (!isPrintable(result) || fields.some(k => doc[k] !== result[k])) {
        setStage('blocked')
        setError('Document changed. Close and reload the assessment.')
        return
      }
      openPrint()
    } else if (event === 'closed') {
      setStage('decision')
    } else {
      attempt.current = null
      setStage(event === 'confirmed' ? 'confirmed' : 'ready')
      if (event === 'failed') setError('Could not open printing. Check your browser and try again.')
      if (again) await record('requested')
    }
  }

  const startPrint = useEffectEvent(() => {
    if (isPrintable(doc) && !attempt.current) record('requested')
  })
  useEffect(() => {
    if (!printOnOpen) return
    const timer = setTimeout(startPrint, 0)
    return () => clearTimeout(timer)
  }, [printOnOpen])

  function closed() {
    if (!frame.current) return
    frame.current.remove()
    frame.current = null
    record('closed')
  }

  function openPrint() {
    // Only the immutable slip and its embedded styles enter the print context.
    const target = document.createElement('iframe')
    target.title = 'Acknowledgment print target'
    target.style.cssText = 'position:fixed;left:-10000px;top:0;border:0;width:90mm;height:1px'
    try {
      document.body.append(target)
      frame.current = target
      const page = target.contentDocument
      const slip = dialog.current.querySelector('.ack-slip').cloneNode(true)
      if (!slip.querySelector('style')?.textContent) throw new Error('Missing slip styles')
      page.body.style.margin = '0'
      page.body.append(slip)
      const style = page.createElement('style')
      const height = Math.ceil(slip.getBoundingClientRect().height * 25.4 / 96) + 1
      style.textContent = `@page { margin: 0; size: ${width}mm ${height}mm; }`
      page.head.append(style)
      target.contentWindow.addEventListener('afterprint', closed, { once: true })
      setStage('dialog')
      target.contentWindow.print()
    } catch {
      target.remove()
      frame.current = null
      record('failed')
    }
  }

  const ready = stage === 'ready' || stage === 'confirmed'
  return <dialog ref={dialog} className="ack-preview" aria-label="Payment acknowledgment preview"
    onCancel={e => { e.preventDefault(); if (!saving) onClose() }}>
    <div className="ack-toolbar">
      <label>Paper width <select value={width} disabled={saving || !ready || !!retry}
        onChange={e => setWidth(Number(e.target.value))}>
        <option value="80">80 mm</option><option value="58">58 mm</option>
      </select></label>
      <button type="button" disabled={saving} onClick={onClose}>Close</button>
    </div>
    {stage !== 'blocked' && <div className="ack-paper">
      <PaymentAcknowledgmentPrintTemplate doc={doc} width={width} />
    </div>}
    <div className="ack-actions">
      {error && <p role="alert">{error}</p>}
      {saving && <p role="status">Saving print event…</p>}
      {stage === 'confirmed' && <p role="status">Printing confirmed.</p>}
      {retry ? <button type="button" onClick={() => record(retry.event, retry.again)}>Retry saving</button>
        : !saving && <>
          {ready && isPrintable(doc) && <button type="button" className="ack-primary"
            onClick={() => record('requested')}>{reprint ? 'Reprint' : 'Print'}</button>}
          {stage === 'dialog' && <button type="button" onClick={closed}>I closed the print dialog</button>}
          {stage === 'decision' && <>
            <p>Did the acknowledgment print correctly?</p>
            <button type="button" className="ack-primary" onClick={() => record('confirmed')}>Printed Successfully</button>
            <button type="button" onClick={() => record('cancelled')}>Printing Failed or Cancelled</button>
            <button type="button" onClick={() => record('cancelled', true)}>Try Again</button>
          </>}
        </>}
    </div>
  </dialog>
}
