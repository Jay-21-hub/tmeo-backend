export function loginFailureMessage(error) {
  const status = error?.response?.status
  if (status === 429) return 'Too many sign-in attempts. Wait a minute, then try again.'
  if (status === 400 || status === 401 || status === 403) {
    return 'Unable to sign in with these details. Check your ID number and password, or contact an administrator for access help.'
  }
  if (!status) return 'Unable to reach the sign-in service. Check your connection and try again.'
  if (status >= 500) return 'Sign-in is temporarily unavailable. Please try again shortly.'
  return 'Unable to sign in right now. Please try again.'
}
