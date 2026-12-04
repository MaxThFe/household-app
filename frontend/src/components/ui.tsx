import type { ReactNode } from 'react'
import { useNavigate } from 'react-router-dom'

// Shared presentational pieces: page header, icons and the shift chip.

export function PageHeader({ title, subtitle, back, children }: {
  title: ReactNode
  subtitle?: ReactNode
  /** Route the back arrow returns to; no arrow when left out. */
  back?: string
  /** Buttons on the right. */
  children?: ReactNode
}) {
  const navigate = useNavigate()
  return (
    <div className="page-header">
      <div className="page-header-row">
        <div className="header-left">
          {back !== undefined && (
            <button className="back-btn" aria-label="Back" onClick={() => navigate(back)}>
              <ChevronLeftIcon />
            </button>
          )}
          <div style={{ minWidth: 0 }}>
            <p className="page-title">{title}</p>
            {subtitle && <p className="page-subtitle">{subtitle}</p>}
          </div>
        </div>
        {children && <div className="header-buttons">{children}</div>}
      </div>
    </div>
  )
}

export function ChevronLeftIcon({ size = 20 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <path d="M15 5l-7 7 7 7" />
    </svg>
  )
}

export function ChevronRightIcon({ size = 20 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <path d="M9 5l7 7-7 7" />
    </svg>
  )
}

export function PlusIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round">
      <path d="M12 5v14M5 12h14" />
    </svg>
  )
}

export function CloseIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round">
      <path d="M6 6l12 12M18 6L6 18" />
    </svg>
  )
}

export function SearchIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <circle cx="11" cy="11" r="6.5" />
      <path d="M16 16l4.5 4.5" />
    </svg>
  )
}

export function MicIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round">
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21" />
    </svg>
  )
}

export function VacuumIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round">
      <circle cx="12" cy="12" r="8.5" />
      <path d="M7.5 8.5a6 6 0 0 1 9 0" />
      <circle cx="12" cy="13.5" r="2.2" />
    </svg>
  )
}

export function MoonIcon({ size = 13 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor">
      <path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z" />
    </svg>
  )
}

export function SunIcon({ size = 13 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round">
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5L19 19M5 19l1.5-1.5M17.5 6.5L19 5" />
    </svg>
  )
}

const isNight = (title: string) => /night/i.test(title)

/** A work shift, dark with a moon at night and pale yellow with a sun by day. */
export function ShiftChip({ title }: { title: string }) {
  const night = isNight(title)
  return (
    <span className={`chip-shift${night ? '' : ' day'}`}>
      {night ? <MoonIcon /> : <SunIcon />}
      {title || 'Shift'}
    </span>
  )
}

export function ShiftBanner({ who, title }: { who: string; title: string }) {
  const night = isNight(title)
  return (
    <div className="shift-banner">
      <span className="shift-banner-icon">{night ? <MoonIcon size={16} /> : <SunIcon size={16} />}</span>
      <div>
        <b>{who}</b>
        <span>{title || 'Shift'}</span>
      </div>
    </div>
  )
}
