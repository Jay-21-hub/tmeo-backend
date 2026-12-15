import { useState } from 'react'
import { FileCheck2, Printer } from 'lucide-react'
import Button from '../../../../components/ui/Button'
import PaymentAcknowledgmentPreview from '../../../../components/print/PaymentAcknowledgmentPreview'
import './acknowledgmentReview.css'

const date = new Intl.DateTimeFormat('en-PH', {
  timeZone: 'Asia/Manila', dateStyle: 'medium', timeStyle: 'medium',
})

function Verification({ doc, disabled, treasury, signed, onTreasury, onSigned, paid }) {
  return <>
    <fieldset disabled={disabled || !doc?.print_confirmed || paid}>
      <legend>Staff verification</legend>
      <label><input type="checkbox" checked={treasury} onChange={e => onTreasury(e.target.checked)} />
        I have verified the Treasury official receipt and payment amount.</label>
      <label><input type="checkbox" checked={signed} onChange={e => onSigned(e.target.checked)} />
        I have received and verified the signed acknowledgment slip.</label>
    </fieldset>
    <p>{paid ? 'Payment confirmed.' : treasury && signed && doc?.print_confirmed && !disabled ? 'Both checks complete. You can confirm the payment.' : 'Complete both checks before confirming payment.'}</p>
  </>
}

export default function AcknowledgmentReview({ ack, onGenerate, receipt, treasury, signed, onTreasury, onSigned, paid, settlementBusy, recovering, onRecover, confirming }) {
  const { doc, busy, invalid, error, blocked } = ack
  const [direct, setDirect] = useState(false)
  const open = print => { setDirect(print); ack.check(true) }
  const label = paid ? 'Payment confirmed' : blocked ? 'Reload required' : error ? 'Check required' : doc?.print_confirmed ? 'Printing confirmed'
    : doc ? 'Awaiting print confirmation' : invalid ? 'Slip outdated' : 'Not generated'
  return <section className="af-section af-ack" aria-label="Payment Acknowledgment">
    <div className="af-section-head">
      <span className="af-section-icon"><FileCheck2 size={17} /></span>
      <h3 className="af-section-title">Payment Acknowledgment</h3>
      <span role="status" className="af-ack-status" data-confirmed={paid || (!!doc?.print_confirmed && !error)}>
        {busy ? 'Checking…' : label}
      </span>
    </div>
    {error && !paid && <p role="alert">{error}</p>}
    {recovering && !paid && <div className="af-ack-buttons">
      <p role="alert">A payment confirmation may already have reached the server. Check its result before starting another assessment.</p>
      <Button variant="secondary" onClick={onRecover} disabled={confirming}>Check Payment Result</Button>
    </div>}
    {doc && !paid ? <>
      <div className="af-ack-document">
        <div><strong>Reference</strong>{doc.display_reference || doc.reference}</div>
        <div><strong>Generated · Manila</strong>{date.format(new Date(doc.generated_at))}</div>
      </div>
      <div className="af-ack-buttons">
        <Button variant="secondary" disabled={busy || settlementBusy} onClick={() => open(false)}>Preview</Button>
        <Button icon={Printer} disabled={busy || settlementBusy} onClick={() => open(true)}>{doc.print_requested ? 'Reprint' : 'Print'}</Button>
      </div>
      {ack.preview && <PaymentAcknowledgmentPreview doc={doc} printOnOpen={direct} onClose={ack.close} />}
    </> : !blocked && !paid && <>
      <p>{!receipt.trim() ? 'Enter the Treasury O.R. number in Step 3.' : invalid
        ? 'The previous slip can no longer be used. Generate a new one after reviewing the changes.'
        : 'Print the slip for signing, then confirm that it printed successfully.'}</p>
      <Button disabled={busy || settlementBusy || !receipt.trim()} onClick={() => { setDirect(false); onGenerate() }}>
        {error ? 'Retry preparation' : 'Generate Acknowledgment Slip'}
      </Button>
    </>}
    <Verification doc={doc} treasury={treasury} signed={signed} onTreasury={onTreasury} onSigned={onSigned} paid={paid} disabled={busy || confirming || !!error || blocked} />
  </section>
}
