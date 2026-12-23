import { useState } from 'react'
import {
  LayoutDashboard, FileText, Map, Navigation, Users, ListChecks,
  BarChart2, UserCog, Ticket, ClipboardList, LogOut,
  TrendingUp, ShieldCheck, MapPin, Send, RefreshCw, Camera,
  ChevronsLeft, ChevronsRight, Car, Menu, Archive, IdCard,
  ChevronRight, UsersRound, CalendarRange, MapPinned, History, Inbox, PackageCheck,
} from 'lucide-react'
import tmeoLogo from '../../assets/TMEO_ICON.jpg'
import { useBreakpoint } from '../../hooks/useBreakpoint'
import './Sidebar.css'

// Preserve the existing named export used by sidebar consumers.
// eslint-disable-next-line react-refresh/only-export-components
export const ENFORCER_NAV_CHILD_KEYS = ['enforcers', 'enforcers-scheduling', 'operational-areas']

function custodyGroup(admin = false) {
  return {
    type: 'group', id: 'license-custody', icon: IdCard, label: 'License Custody',
    children: [
      ...(admin ? [{ key: 'custody-overview', icon: LayoutDashboard, label: 'Custody Overview' }] : []),
      { key: 'custody-receive', icon: Inbox, label: 'Receive License' },
      { key: 'custody', icon: IdCard, label: 'Licenses in Custody' },
      { key: 'custody-release', icon: PackageCheck, label: 'Release License' },
      { key: 'custody-history', icon: History, label: 'Custody History' },
    ],
  }
}

const navMap = {
  admin: [
    { key: 'dashboard', icon: LayoutDashboard, label: 'Dashboard' },
    { key: 'violations', icon: FileText, label: 'Violation Records' },
    { key: 'gis', icon: Map, label: 'GIS Violation Map' },
    { key: 'gps', icon: Navigation, label: 'GPS Enforcer Tracking' },
    custodyGroup(true),
    { key: 'reports', icon: BarChart2, label: 'Reports' },
    { key: 'analytics', icon: TrendingUp, label: 'Analytics' },
    {
      type: 'group',
      id: 'manage-enforcers',
      icon: Users,
      label: 'Manage Enforcers',
      children: [
        { key: 'enforcers', icon: UsersRound, label: 'Enforcer Directory' },
        { key: 'enforcers-scheduling', icon: CalendarRange, label: 'Team Scheduling' },
        { key: 'operational-areas', icon: MapPinned, label: 'Operational Areas' },
      ],
    },
    { key: 'users', icon: UserCog, label: 'User Management' },
    { key: 'vtypes', icon: ListChecks, label: 'Violation Types' },
    { key: 'vehiclecatalog', icon: Car, label: 'Vehicle Catalog' },
    { key: 'audit', icon: ShieldCheck, label: 'Audit Trail' },
    { key: 'archive', icon: Archive, label: 'Archive Management' },
  ],
  staff: [
    { key: 'dashboard', icon: LayoutDashboard, label: 'Dashboard' },
    { key: 'pending', icon: ClipboardList, label: 'Pending Violations' },
    { key: 'assessment', icon: FileText, label: 'Assessment Form' },
    { key: 'tickets', icon: Ticket, label: 'Digital Tickets' },
    custodyGroup(),
  ],
  enforcer: [
    { key: 'dashboard', icon: LayoutDashboard, label: 'Dashboard' },
    { key: 'issue-ovr', icon: Send, label: 'Issue OVR' },
    { key: 'evidence', icon: Camera, label: 'Camera Evidence' },
    { key: 'gps', icon: MapPin, label: 'GPS Tracking' },
    { key: 'reports', icon: FileText, label: 'My Reports' },
    { key: 'sync', icon: RefreshCw, label: 'Sync Data' },
  ],
}

const roleLabel = { admin: 'Administrator', staff: 'Assessment Staff', enforcer: 'Traffic Enforcer' }
const roleDot = { admin: 'var(--blue-400, #60a5fa)', staff: 'var(--success-500)', enforcer: 'var(--warning-500)' }

function renderNavIcon(icon, active, size = 16) {
  const IconComponent = icon
  return <IconComponent size={size} strokeWidth={active ? 2.4 : 1.8} style={{ flexShrink: 0 }} aria-hidden="true" />
}

export default function Sidebar({ page, setPage, role, onLogout, isOpen, onClose, onOpenMenu, collapsed, onToggleCollapse }) {
  const { isMobile } = useBreakpoint()
  const navItems = navMap[role] || []
  const isCollapsed = !isMobile && collapsed
  const activeGroup = navItems.find(item => item.children?.some(child => child.key === page))?.id
  const [openGroups, setOpenGroups] = useState(() => activeGroup ? { [activeGroup]: true } : {})
  const [flyout, setFlyout] = useState(null)

  const context = [role, page, isCollapsed].join('/')
  const [previousContext, setPreviousContext] = useState(context)
  if (previousContext !== context) {
    setPreviousContext(context)
    if (activeGroup && !openGroups[activeGroup]) setOpenGroups({ ...openGroups, [activeGroup]: true })
    setFlyout(null)
  }

  const sidebarClass = [
    'sidebar',
    isCollapsed ? 'sidebar--collapsed' : '',
    isMobile ? 'sidebar--mobile' : '',
    isMobile && isOpen ? 'sidebar--open' : '',
    isMobile && !isOpen ? 'sidebar--hidden' : '',
  ].filter(Boolean).join(' ')

  const goTo = (key) => {
    setPage(key)
    if (isMobile) onClose?.()
    setFlyout(null)
  }

  const renderGroup = (item) => {
    const childActive = item.children.some((c) => c.key === page)
    const groupOpen = isCollapsed ? flyout?.id === item.id : !!openGroups[item.id]
    const submenuId = `submenu-${item.id}`

    const onParentClick = (event) => {
      if (isCollapsed) {
        const { top, right } = event.currentTarget.getBoundingClientRect()
        setFlyout(groupOpen ? null : { id: item.id, top: Math.max(8, Math.min(top, window.innerHeight - 300)), left: right + 8 })
      } else {
        setOpenGroups(groups => ({ ...groups, [item.id]: !groupOpen }))
      }
    }

    return (
      <div key={item.id} className={`sidebar-group ${childActive ? 'is-child-active' : ''}`}
        onBlur={e => { if (isCollapsed && !e.currentTarget.contains(e.relatedTarget)) setFlyout(null) }}
        onKeyDown={e => {
          if (e.key !== 'Escape' || !groupOpen) return
          e.stopPropagation()
          e.currentTarget.querySelector('.sidebar-group-toggle').focus()
          if (isCollapsed) setFlyout(null)
          else setOpenGroups(groups => ({ ...groups, [item.id]: false }))
        }}>
        <button
          type="button"
          className={`sidebar-link sidebar-group-toggle ${childActive ? 'is-parent-active' : ''}`}
          onClick={onParentClick}
          aria-label={item.label}
          aria-expanded={groupOpen}
          aria-controls={submenuId}
          title={isCollapsed ? item.label : undefined}
        >
          {renderNavIcon(item.icon, childActive)}
          <span className="sidebar-link-label">{item.label}</span>
          {!isCollapsed && (
            <ChevronRight
              size={14}
              className={`sidebar-chevron ${groupOpen ? 'is-open' : ''}`}
              aria-hidden="true"
            />
          )}
        </button>
        <div
          id={submenuId}
          className={`sidebar-submenu ${groupOpen ? 'is-open' : ''} ${isCollapsed ? 'sidebar-submenu--flyout' : ''}`}
          aria-hidden={!groupOpen}
          inert={!groupOpen}
          style={isCollapsed && groupOpen ? { top: flyout.top, left: flyout.left } : undefined}
        >
          {item.children.map((child) => {
            const active = page === child.key
            return (
              <button
                key={child.key}
                type="button"
                className={`sidebar-link sidebar-sublink ${active ? 'is-active' : ''}`}
                onClick={() => goTo(child.key)}
                aria-current={active ? 'page' : undefined}
              >
                {renderNavIcon(child.icon, active, 14)}
                <span className="sidebar-link-label">{child.label}</span>
              </button>
            )
          })}
        </div>
      </div>
    )
  }

  const renderItem = (item) => {
    if (item.type === 'group') return renderGroup(item)
    const active = page === item.key
    return (
      <button
        key={item.key}
        type="button"
        className={`sidebar-link ${active ? 'is-active' : ''}`}
        onClick={() => goTo(item.key)}
        title={isCollapsed ? item.label : undefined}
        aria-label={isCollapsed ? item.label : undefined}
        aria-current={active ? 'page' : undefined}
      >
        {renderNavIcon(item.icon, active)}
        <span className="sidebar-link-label">{item.label}</span>
      </button>
    )
  }

  const content = (
    <aside className={sidebarClass} aria-label="Main navigation" inert={isMobile && !isOpen}>
      <div className="sidebar-brand">
        <div className="sidebar-brand-row">
          <div className="sidebar-logo-frame">
            <img src={tmeoLogo} alt="" style={{ width: 36, height: 36, borderRadius: 8, objectFit: 'cover' }} />
          </div>
          {!isCollapsed && (
            <div>
              <div style={{ font: 'var(--text-title)', color: 'var(--white)', letterSpacing: 0.3 }}>TMEO</div>
              <div className="text-caption" style={{ color: 'rgba(255,255,255,0.55)' }}>Lucena City</div>
            </div>
          )}
        </div>

        <div className="sidebar-role-badge">
          <span style={{ width: 7, height: 7, borderRadius: '50%', background: roleDot[role] || roleDot.admin, flexShrink: 0 }} aria-hidden="true" />
          <span className="sidebar-role-label" style={{ fontSize: 12, fontWeight: 600, color: 'var(--white)' }}>
            {roleLabel[role] || role}
          </span>
        </div>
      </div>

      <nav className="sidebar-nav">
        {navItems.map(renderItem)}
      </nav>

      <div className="sidebar-footer">
        {!isMobile && (
          <button type="button" className="sidebar-collapse-btn" onClick={onToggleCollapse} aria-label={isCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}>
            {isCollapsed ? <ChevronsRight size={15} /> : <><ChevronsLeft size={15} /><span className="text-caption" style={{ fontWeight: 600 }}>Collapse</span></>}
          </button>
        )}
        <button type="button" className="sidebar-logout" onClick={onLogout} title={isCollapsed ? 'Logout' : undefined} aria-label={isCollapsed ? 'Logout' : undefined}>
          <LogOut size={15} strokeWidth={1.8} style={{ flexShrink: 0 }} aria-hidden="true" />
          {!isCollapsed && 'Logout'}
        </button>
      </div>
    </aside>
  )

  return (
    <>
      {isMobile && isOpen && <div className="sidebar-overlay" onClick={onClose} aria-hidden="true" />}
      {content}
      {isMobile && (
        <nav className="bottom-nav" aria-label="Quick navigation">
          {navItems.slice(0, 4).map((item) => {
            const key = item.type === 'group' ? item.children[0].key : item.key
            const label = item.type === 'group' ? item.label : item.label
            const icon = item.type === 'group' ? item.icon : item.icon
            const active = item.type === 'group'
              ? item.children.some((c) => c.key === page)
              : page === item.key
            return (
              <button
                key={key}
                type="button"
                className={`bottom-nav-item ${active ? 'is-active' : ''}`}
                onClick={() => {
                  if (item.type === 'group') goTo(item.children[0].key)
                  else goTo(item.key)
                }}
                aria-current={active ? 'page' : undefined}
              >
                <span className="bottom-nav-icon">{renderNavIcon(icon, active, 18)}</span>
                <span>{label}</span>
              </button>
            )
          })}
          <button
            type="button"
            className={`bottom-nav-item ${!navItems.slice(0, 4).some((i) => (i.type === 'group' ? i.children.some((c) => c.key === page) : i.key === page)) ? 'is-active' : ''}`}
            onClick={onOpenMenu}
            aria-label="More navigation options"
          >
            <span className="bottom-nav-icon"><Menu size={18} strokeWidth={1.8} aria-hidden="true" /></span>
            <span>More</span>
          </button>
        </nav>
      )}
    </>
  )
}
