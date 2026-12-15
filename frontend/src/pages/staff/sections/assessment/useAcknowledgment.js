import { useCallback, useEffect, useRef, useState } from 'react'
import { generateAcknowledgment, generationRequest, invalidateAcknowledgment, isPrintable } from '../../../../services/acknowledgments'
import { prepare, readCurrent, remember, requireOwned } from './assessmentSession'

const stale = 'The assessment or slip changed. Reopen it from Pending Violations to check ownership and payment status.'

export default function useAcknowledgment(ticket, actor, enabled) {
  const [doc, setDoc] = useState(enabled ? ticket?.slip : null)
  const [prepared, setPrepared] = useState(ticket)
  const [preview, show] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [invalid, setInvalid] = useState(false)
  const [blocked, setBlocked] = useState(false)
  const lock = useRef(false)
  const pending = useRef(null)
  const outdated = useRef(null)
  const active = useRef(false)
  useEffect(() => {
    active.current = true
    return () => { active.current = false }
  }, [])

  const run = useCallback(async work => {
    if (lock.current) return
    lock.current = true
    setBusy(true)
    setError('')
    try {
      await work()
    } catch (e) {
      const code = e.response?.status
      if ([401, 403, 404, 409].includes(code)) {
        setBlocked(true)
        setError(stale)
      } else if (code === 400) {
        pending.current = null
        setError('Check the assessment, receipt, Treasury selection and current fine before trying again.')
      } else {
        setError('Could not verify the slip. Check the connection and retry.')
      }
    } finally {
      lock.current = false
      setBusy(false)
    }
  }, [])

  function discard() {
    if (!enabled) return
    if (pending.current?.saved || pending.current?.existing) pending.current = null
    if (!doc || outdated.current) return
    outdated.current = doc
    setDoc(null)
    setInvalid(true)
    run(invalidate)
  }

  const invalidate = useCallback(async () => {
    await invalidateAcknowledgment(outdated.current)
    outdated.current = null
  }, [])

  const check = useCallback((open = false) => run(async () => {
    const latest = await readCurrent(doc.violation_id)
    // An edit can arrive during a background focus refresh. Never restore
    // the old document over that edit, even if the GET began first.
    if (outdated.current) return invalidate()
    if (!latest) {
      setDoc(null)
      setInvalid(true)
    } else if (latest.status !== 'current' || latest.reference !== doc.reference || latest.revision !== doc.revision || !isPrintable(latest)) {
      setBlocked(true)
      setError(stale)
    } else {
      setDoc(latest)
      if (open) show(true)
    }
  }), [doc, run, invalidate])

  useEffect(() => {
    if (!doc || preview || blocked) return
    const refresh = () => check()
    window.addEventListener('focus', refresh)
    return () => window.removeEventListener('focus', refresh)
  }, [doc, preview, blocked, check])

  const generate = (fields, receipt, personnel, amount) => run(async () => {
    if (outdated.current) await invalidate()
    const id = prepared?.id
    pending.current ??= {
      key: crypto.randomUUID(), existing: !!id,
      payload: { fields, ...(id && { violation_id: id, expected_updated_at: prepared.updated_at }) },
    }
    const job = pending.current
    if (!job.saved) {
      if (!id) remember(actor, { key: job.key })
      const saved = requireOwned(await prepare(job.key, job.payload), actor)
      if (!active.current) return
      remember(actor, { id: saved.id })
      setPrepared(saved)
      job.saved = saved
      if (JSON.stringify(job.payload.fields) !== JSON.stringify(fields) || Number(saved.penalty_amount) !== amount) {
        pending.current = null
        setError('The saved details or fine changed. Review the updated amount before generating.')
        return
      }
    }
    job.request ??= generationRequest({
      expected_updated_at: job.saved.updated_at, or_number: receipt.trim(),
      received_by_personnel: personnel ? Number(personnel) : null, amount_received: amount.toFixed(2),
    })
    const issued = await generateAcknowledgment(job.saved.id, job.request)
    if (!isPrintable(issued) || issued.violation_id !== job.saved.id) throw new Error('Invalid snapshot')
    pending.current = null
    setDoc(issued)
    setInvalid(false)
    show(true)
  })

  return {
    prepared, doc: blocked ? null : doc, preview, busy, error, invalid, blocked,
    discard, generate, check,
    close: () => { show(false); check() },
  }
}
