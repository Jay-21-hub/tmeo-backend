export function submissionFailureMessage(error) {
  const status = error?.response?.status
  if (status === 401) return 'Your session has expired. This OVR was not queued locally. Sign in again before submitting; your entered details are still here.'
  if (status === 403) return 'Your account is not permitted to submit this OVR, and it was not queued locally. Your entered details are still here; contact an administrator if you need access.'
  if (status === 400 || status === 422) return 'The server could not accept this OVR, and it was not queued locally. Review the required details and try again; your entries are still here.'
  if (!status || status >= 500) return 'No offline copy was queued. The server response was interrupted, so receipt could not be confirmed; the OVR may have reached the server. Retry this same submission; it is protected against duplicates.'
  return 'The OVR was not submitted or queued. Your entered details are still here. Please try again.'
}

export function isUncertainSubmission(error) {
  const status = error?.response?.status
  return !status || status >= 500
}
