export function paymentErrorMessage(error) {
  const status = error?.response?.status
  if (status === 401) return 'Your session has expired. Sign in again, then check the payment result before continuing.'
  if (status === 403) return 'You do not have permission to confirm this payment. Ask an administrator for access.'
  if (status === 400) return 'The payment request was rejected. Review the receipt, Treasury selection, and current assessment before trying again.'
  if (status === 404) return 'The violation or payment record could not be found. Reopen the assessment and check its current status.'
  if (status === 409) return 'The assessment or payment state changed. Reopen the record and check its current status before continuing.'
  return 'Payment result is uncertain. Check this violation’s status in Pending Violations or Digital Tickets before continuing. Do not submit payment again until its status is confirmed.'
}
