import styles from './acknowledgmentSlip.css?raw'
import { isPrintable } from '../../services/acknowledgments'

const money = new Intl.NumberFormat('en-PH', { style: 'currency', currency: 'PHP' })
const manila = new Intl.DateTimeFormat('en-PH', {
  timeZone: 'Asia/Manila', year: 'numeric', month: 'short', day: 'numeric',
  hour: 'numeric', minute: '2-digit', second: '2-digit', hour12: true,
})

export default function PaymentAcknowledgmentPrintTemplate({ doc, width = 80 }) {
  if (!doc || !['current', 'consumed'].includes(doc.status)) {
    return <p role="alert">{doc?.status === 'invalidated' ? 'Invalidated acknowledgment' : 'Acknowledgment unavailable'}</p>
  }
  if (!isPrintable(doc)) {
    return <p role="alert">Incomplete acknowledgment. Reload the assessment.</p>
  }
  return <article className="ack-slip" style={{ width: Number(width) === 58 ? '58mm' : '80mm' }}>
    <style>{styles}</style>
    <header>
      <strong>CITY GOVERNMENT OF LUCENA</strong>
      <div>Traffic Management and Enforcement Office</div>
      <h2>PAYMENT ACKNOWLEDGMENT</h2>
    </header>
    <section>
      <div><b>Reference No.:</b> {doc.display_reference || doc.reference}</div>
      <div><b>OVR No.:</b> {doc.ovr_number?.trim() || 'N/A'}</div>
      <div><b>Motorist:</b> {doc.motorist_name}</div>
      <div><b>Plate No.:</b> {doc.plate_number || 'N/A'}</div>
      <div><b>Treasury OR No.:</b> {doc.or_number}</div>
    </section>
    <section className="ack-amount">Amount Received:
      <strong>{money.format(doc.amount_received)}</strong>
    </section>
    <section>
      <div><b>Date/Time:</b> {manila.format(new Date(doc.generated_at))}</div>
      <div className="ack-sign">Received by: <span>Signature</span></div>
    </section>
    <footer>Subject to payment verification by TMEO Assessment Staff.<br />
      <strong>Not an official Treasury receipt.</strong>
    </footer>
  </article>
}
