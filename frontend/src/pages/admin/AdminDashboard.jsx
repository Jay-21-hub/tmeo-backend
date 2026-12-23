import { useState } from 'react'
import AppShell, { AppShellLoading } from '../../components/layout/AppShell'
import DashboardHome from './sections/DashboardHome'
import ViolationRecords from './sections/ViolationRecords'
import GISViolationMap from './sections/GISViolationMap'
import GPSEnforcerTracking from './sections/GPSEnforcerTracking'
import ManageEnforcers from './sections/ManageEnforcers'
import EnforcerSchedulingPage from './sections/enforcers/EnforcerSchedulingPage'
import OperationalAreas from './sections/enforcers/OperationalAreas'
import ManageViolationTypes from './sections/ManageViolationTypes'
import ManageVehicleCatalog from './sections/ManageVehicleCatalog'
import useAuth from '../../hooks/useAuth'
import Reports from './sections/Reports'
import UserManagement from './sections/UserManagement'
import Analytics from './sections/Analytics'
import AuditTrail from './sections/AuditTrail'
import ArchiveManagement from './sections/ArchiveManagement'
import ConfiscatedLicenses from '../shared/confiscated-licenses/ConfiscatedLicenses'
import useCustodyNavigation, { custodyTitles } from '../shared/confiscated-licenses/hooks/useCustodyNavigation'
import { EmptyState } from '../../components/ui/States'
import { Construction } from 'lucide-react'

const PAGE_TITLES = {
  dashboard: 'Dashboard', violations: 'Violation Records', gis: 'GIS Violation Map',
  gps: 'GPS Enforcer Tracking',
  enforcers: 'Enforcer Directory',
  'enforcers-scheduling': 'Team Scheduling',
  'operational-areas': 'Operational Areas',
  vtypes: 'Violation Types',
  vehiclecatalog: 'Vehicle Catalog',
  reports: 'Reports', analytics: 'Analytics', audit: 'Audit Trail', users: 'User Management',
  archive: 'Archive Management', ...custodyTitles,
}

export default function AdminDashboard() {
  const { user, logout, loading, updateUser } = useAuth('admin')
  const navigation = useCustodyNavigation('admin')
  const { page, setPage } = navigation
  const [pageParam, setPageParam] = useState(null)

  if (!user || loading) return <AppShellLoading role="admin" />

  const renderPage = () => {
    if (Object.hasOwn(custodyTitles, page)) return <ConfiscatedLicenses role="admin" {...navigation} />
    switch (page) {
      case 'dashboard':  return <DashboardHome user={user} setPage={setPage} />
      case 'violations': return <ViolationRecords />
      case 'gis':        return <GISViolationMap />
      case 'gps':        return <GPSEnforcerTracking />
      case 'enforcers':  return <ManageEnforcers />
      case 'enforcers-scheduling': return <EnforcerSchedulingPage />
      case 'operational-areas': return <OperationalAreas />
      case 'vtypes':     return <ManageViolationTypes />
      case 'vehiclecatalog': return <ManageVehicleCatalog />
      case 'reports':    return <Reports />
      case 'users':      return <UserManagement />
      case 'analytics':  return <Analytics scrollTo={pageParam} />
      case 'audit':      return <AuditTrail />
      case 'archive':    return <ArchiveManagement />
      default:
        return <EmptyState icon={Construction} title={PAGE_TITLES[page] || page} message="This section is under development." />
    }
  }

  return (
    <AppShell
      role="admin" user={user} onLogout={() => { if (!navigation.guard.current || navigation.guard.current()) logout() }}
      page={page} onPageChange={(p) => { setPage(p); setPageParam(null) }}
      pageTitle={PAGE_TITLES[page]}
      onNavigate={setPage}
      onUserUpdate={updateUser}
    >
      {renderPage()}
    </AppShell>
  )
}
