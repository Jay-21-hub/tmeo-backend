import { useCallback, useLayoutEffect, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { OVERVIEW_METRICS } from '../utils/custodyConfig'

export const custodyTitles = {
  custody: 'Licenses in Custody',
  'custody-overview': 'Custody Overview',
  'custody-receive': 'Receive License',
  'custody-release': 'Release License',
  'custody-history': 'Custody History',
}

export function custodyRoute(role, path) {
  const [, portal, root, child, key, extra] = path.replace(/\/+$/, '').split('/')
  if (role !== portal || !['admin', 'staff'].includes(role) || extra) return null
  if (!['custody', 'confiscated-licenses'].includes(root)) return null
  const page = !child || child === 'directory' ? 'custody' : 'custody-' + child
  if (!Object.hasOwn(custodyTitles, page) || (page === 'custody-overview' && role !== 'admin')) return null
  if (key && (!/^[va]\d+$/.test(key) || page === 'custody-receive')) return null
  return { page, key: key || null }
}

// Existing dashboards keep unrelated pages in component state. Only custody
// sections and record identifiers need a durable URL.
export default function useCustodyNavigation(role) {
  const { pathname, search } = useLocation()
  const address = pathname + search
  const requestedMetric = new URLSearchParams(search).get('metric')
  const metric = role === 'admin' && Object.hasOwn(OVERVIEW_METRICS, requestedMetric) ? requestedMetric : null
  const navigate = useNavigate()
  const guard = useRef(null)
  const [route, setRoute] = useState(() => ({ ...(custodyRoute(role, pathname) || { page: 'dashboard' }), metric }))
  const accepted = useRef(address)

  useLayoutEffect(() => {
    if (address === accepted.current) return
    if (guard.current && !guard.current()) {
      navigate(accepted.current, { replace: true })
      return
    }
    accepted.current = address
    setRoute({ ...(custodyRoute(role, pathname) || { page: 'dashboard' }), metric })
  }, [address, pathname, navigate, role, metric])

  const setPage = useCallback((page, key = null, completed = false, nextMetric = null) => {
    const custody = Object.hasOwn(custodyTitles, page)
    if (page === 'custody-overview' && role !== 'admin') return
    const child = page === 'custody' ? 'directory' : page.slice('custody-'.length)
    const selectedMetric = role === 'admin' && page === 'custody' && Object.hasOwn(OVERVIEW_METRICS, nextMetric) ? nextMetric : null
    const path = '/' + role + (custody ? '/custody/' + child + (key ? '/' + key : '') : '') + (selectedMetric ? '?metric=' + selectedMetric : '')
    if (!completed && (page !== route.page || key !== (route.key || null) || selectedMetric !== (route.metric || null)) && guard.current && !guard.current()) return
    if (custody || custodyRoute(role, accepted.current.split('?')[0])) {
      accepted.current = path
      navigate(path, { replace: completed })
    }
    setRoute({ page, key, metric: selectedMetric })
  }, [navigate, role, route.page, route.key, route.metric])

  return { page: route.page, recordKey: route.key, setPage, guard, metric: route.page === 'custody' ? route.metric : null }
}
