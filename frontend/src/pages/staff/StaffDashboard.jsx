import { useState, useEffect, useRef, useEffectEvent } from 'react'
import useAuth from '../../hooks/useAuth'
import AppShell, { AppShellLoading } from '../../components/layout/AppShell'
import AssessmentDashboard from './sections/AssessmentDashboard'
import PendingViolation from './sections/PendingViolation'
import AssessmentForm from './sections/AssessmentForm'
import DigitalTickets from './sections/DigitalTickets'
import ConfiscatedLicenses from '../shared/confiscated-licenses/ConfiscatedLicenses'
import useCustodyNavigation, { custodyTitles } from '../shared/confiscated-licenses/hooks/useCustodyNavigation'
import { useToast } from '../../context/useToast'
import { paymentWorkflow, openAssessment, recoverAssessment, remember, forget, confirmationPointer } from './sections/assessment/assessmentSession'
import { EmptyState } from '../../components/ui/States'
import { Construction } from 'lucide-react'

const PAGE_TITLES = {
  dashboard: 'Dashboard', pending: 'Pending Violations', assessment: 'Assessment Form',
  tickets: 'Digital Tickets', ...custodyTitles,
}

export default function StaffDashboard() {
  const { user, logout, loading, updateUser } = useAuth('staff')
  const toast = useToast()
  const custodyNavigation = useCustodyNavigation('staff')
  const { page, setPage } = custodyNavigation
  const [selectedViolation, setSelectedViolation] = useState(null)
  const [workflowState, setWorkflowState] = useState(null)

  const navigation = useRef(0)
  const opening = useRef(false)
  const actor = user?.id
  const workflow = workflowState && workflowState.actor === actor ? workflowState.enabled : null
  const workflowError = !!(workflowState && workflowState.actor === actor && workflowState.error)

  useEffect(() => {
    if (!actor || loading) return
    let active = true
    paymentWorkflow().then(value => { if (active) setWorkflowState({ actor, enabled: value, error: false }) })
      .catch(() => { if (active) setWorkflowState({ actor, enabled: null, error: true }) })
    return () => { active = false }
  }, [actor, loading])

  const recoveryError = useEffectEvent(() => toast.danger('Could not resume the assessment. Check Pending Violations before starting another.'))
  // Check current navigation during startup recovery without initiating a
  // fresh recovery every time the user changes dashboard sections.
  const skipRecovery = useEffectEvent(() => Object.hasOwn(custodyTitles, page) && !confirmationPointer(actor))
  const resumeAssessment = useEffectEvent(() => setPage('assessment'))
  useEffect(() => {
    if (workflow !== true || !actor || loading) return
    if (skipRecovery()) return
    const seq = navigation.current
    let active = true
    recoverAssessment(actor).then(ticket => {
      if (!active || !ticket || seq !== navigation.current || skipRecovery()) return
      remember(actor, { id: ticket.id })
      setSelectedViolation(ticket)
      resumeAssessment()
    }).catch(() => {
      if (active && seq === navigation.current) recoveryError()
    })
    return () => { active = false }
  }, [actor, loading, workflow])

  if (!user || loading) return <AppShellLoading role="staff" />

  const handleProcess = async item => {
    if (opening.current) return
    if (workflow === null) { toast.danger('Payment workflow unavailable. Reload and check configuration.'); return }
    if (confirmationPointer(actor)) { toast.danger('Resume the outstanding confirmation before starting another assessment. Reload the page.'); return }
    opening.current = true
    const seq = ++navigation.current
    try {
      const ticket = await openAssessment(actor, item, workflow)
      if (seq !== navigation.current) return
      if (workflow) remember(actor, { id: ticket.id })
      setSelectedViolation(ticket)
      setPage('assessment')
    } catch {
      toast.danger('Could not verify processing ownership. Refresh the queue and check the ticket status.')
    } finally { opening.current = false }
  }

  // Sidebar navigation (as opposed to Pending Violations → Process) always
  // opens a clean Assessment Form — this is what lets the SAME form serve
  // as the manual/no-OVR entry point (source: 'staff_walk_in' on submit)
  // without a separate "Walk-in Complaint" page. handleProcess above sets
  // selectedViolation itself and navigates directly via setPage, so it is
  // NOT affected by this reset.
  const handleSidebarNav = (p) => {
    navigation.current++
    if (workflow && page === 'assessment' && p === page) return
    if (confirmationPointer(actor)) { toast.danger('Complete or recover the outstanding payment before leaving the assessment.'); return }
    if (workflow) forget(actor)
    if (p === 'assessment') setSelectedViolation(null)
    setPage(p)
  }

  const renderPage = () => {
    if (Object.hasOwn(custodyTitles, page)) return <ConfiscatedLicenses role="staff" {...custodyNavigation} />
    switch (page) {
      case 'dashboard':
        return <AssessmentDashboard user={user} onProcess={handleProcess} onNavigate={handleSidebarNav} />
      case 'pending':
        return <PendingViolation onProcess={handleProcess} />
      case 'assessment':
        if (workflow === null) return <EmptyState icon={Construction} title="Payment workflow unavailable" message={workflowError ? 'Frontend and server settings could not be verified. Reload after checking the configuration.' : 'Checking the server payment configuration…'} />
        // ONE Assessment Form for both cases:
        //  - selectedViolation set (via Pending Violations → Process) → pre-filled from the Enforcer's OVR
        //  - selectedViolation null (direct sidebar nav) → blank, Staff enters everything manually
        // AssessmentForm/AssessmentFormSteps key off violationData being
        // present or null to decide what's read-only (OVR Number) vs shown.
        return (
          <AssessmentForm
            key={selectedViolation?.id ?? 'new'}
            actorId={actor} acknowledgmentEnabled={workflow}
            violationData={selectedViolation}
            onSuccess={() => { setSelectedViolation(null); setPage('dashboard') }}
          />
        )
      case 'tickets': return <DigitalTickets />
      default:
        return <EmptyState icon={Construction} title={PAGE_TITLES[page] || page} message="This section is under development." />
    }
  }

  return (
    <AppShell role="staff" user={user} onLogout={() => { if (!custodyNavigation.guard.current || custodyNavigation.guard.current()) logout() }} page={page} onPageChange={handleSidebarNav} pageTitle={PAGE_TITLES[page]} onUserUpdate={updateUser}>
      {renderPage()}
    </AppShell>
  )
}
