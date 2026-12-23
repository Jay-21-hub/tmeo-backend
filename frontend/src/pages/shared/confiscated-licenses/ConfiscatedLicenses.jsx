import { useCallback, useState } from 'react'
import { IdCard, ShieldOff } from 'lucide-react'
import PageHeader from '../../../components/ui/PageHeader'
import { EmptyState } from '../../../components/ui/States'
import CustodyList from './components/CustodyList'
import ReceiveLicense from './components/ReceiveLicense'
import CustodyActivity from './components/CustodyActivity'
import { custodyTitles } from './hooks/useCustodyNavigation'
import CustodyDetail from './components/CustodyDetail'
import { DEFAULT_FILTERS, canAccessCustody } from './utils/custodyConfig'
import './ConfiscatedLicenses.css'

function CustodyModule({ role, page = 'custody', recordKey = null, setPage, guard, metric }) {
  const release = page === 'custody-release'
  const history = page === 'custody-history'
  const overview = page === 'custody-overview'
  const [filters, setFilters] = useState(() => ({
    ...DEFAULT_FILTERS, ...(metric && { tab: 'all', metric }), ...(release && { tab: 'ready_for_release', scope: 'release' }),
    ...(history && { tab: 'all', scope: 'history' }),
  }))

  const patchFilters = useCallback((patch) => setFilters((f) => ({ ...f, ...patch })), [])
  const openRecord = key => setPage(page, key, false, metric)

  return (
    <div className="cl-module">
      <PageHeader icon={IdCard} title={custodyTitles[page]} />
      {page === 'custody-receive' ? (
        <ReceiveLicense guard={guard} onCancel={() => setPage('custody')}
          onComplete={key => setPage('custody', key, true)} />
      ) : recordKey ? (
        <CustodyDetail guard={guard} key={recordKey} role={role} recordKey={recordKey} backTitle={custodyTitles[page]} releaseFlow={release} onBack={() => setPage(page, null, false, metric)} />
      ) : overview || (history && role === 'admin') ? (
        <CustodyActivity overview={overview} onOpen={openRecord} onMetric={value => setPage('custody', null, false, value)} />
      ) : (
        <>
          <p className="cl-subtitle">
            {release ? 'Step 1 of 4 · Search and select a license to review its current eligibility.'
              : history ? 'Select a license to view its transaction history.'
                : 'Review physical receipts and reported confiscations. All times are in Manila time.'}
          </p>
          <CustodyList role={role} filters={filters} onFiltersChange={patchFilters} onOpen={openRecord} guard={guard}
            onClearMetric={metric ? () => setPage('custody') : undefined} />
        </>
      )}
    </div>
  )
}

/**
 * Confiscated Licenses — one module shared by Staff and Admin.
 * `role` only shapes what is shown; every action is re-checked by the backend
 * (Staff/Admin endpoints are IsAdminOrStaff, correction is IsAdmin). Enforcers
 * have no navigation entry and the backend answers them with 403; this guard
 * is a second, defensive layer so the module never renders for another role.
 */
export default function ConfiscatedLicenses({ role, ...navigation }) {
  if (!canAccessCustody(role) || (navigation.page === 'custody-overview' && role !== 'admin')) {
    return (
      <EmptyState
        icon={ShieldOff} title="Access restricted"
        message="Confiscated license records are available to Administrators and Assessment Staff only."
      />
    )
  }
  return <CustodyModule key={`${navigation.page || 'custody'}:${navigation.metric || ''}`} role={role} {...navigation} />
}
