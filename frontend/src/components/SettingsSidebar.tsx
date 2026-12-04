import { useState, useEffect, useCallback } from 'react'
import { api, VacuumScheduleEntry, dateISO, getMondayFromWeek, toISOWeek } from '../api/client'
import { CloseIcon, VacuumIcon } from './ui'

interface Props {
  onClose: () => void
}

export function SettingsSidebar({ onClose }: Props) {
  const [schedule, setSchedule] = useState<VacuumScheduleEntry[]>([])
  const [editingDate, setEditingDate] = useState<string | null>(null)
  const [editTime, setEditTime] = useState('')
  const [sending, setSending] = useState(false)

  const loadSchedule = useCallback(() => {
    const monday = getMondayFromWeek(toISOWeek(new Date()))
    const sunday = new Date(monday)
    sunday.setDate(monday.getDate() + 6)
    api.vacuum.schedule(dateISO(monday), dateISO(sunday))
      .then(setSchedule)
      .catch(() => {})
  }, [])

  useEffect(() => {
    loadSchedule()
  }, [loadSchedule])

  useEffect(() => {
    const handler = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', handler)
    return () => document.removeEventListener('keydown', handler)
  }, [onClose])

  const formatDay = (dateStr: string) => {
    const d = new Date(dateStr + 'T00:00:00')
    return d.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' })
  }

  const isToday = (dateStr: string) => dateStr === dateISO(new Date())

  const handleDelete = async (date: string) => {
    await api.vacuum.deleteCleaning(date).catch(() => {})
    loadSchedule()
  }

  const handleRestore = async (date: string) => {
    await api.vacuum.restore(date).catch(() => {})
    loadSchedule()
  }

  const handleEditStart = (entry: VacuumScheduleEntry) => {
    setEditingDate(entry.date)
    setEditTime(entry.clean_time ?? '')
  }

  const handleEditSave = async () => {
    if (editingDate && editTime) {
      await api.vacuum.setOverride(editingDate, editTime).catch(() => {})
      setEditingDate(null)
      loadSchedule()
    }
  }

  const handleEditCancel = () => {
    setEditingDate(null)
  }

  const handleWashAndGoto = async () => {
    setSending(true)
    await api.vacuum.washAndGoto().catch(() => {})
    setSending(false)
  }

  return (
    <>
      <div className="sidebar-overlay" onClick={onClose} />
      <div className="sidebar-panel">
        <div className="sidebar-header">
          <span className="page-title">Larry</span>
          <button className="close-btn" aria-label="Close" onClick={onClose}><CloseIcon /></button>
        </div>
        <div className="sidebar-body feed">
          <section className="panel">
          <div className="panel-h"><h2>This week</h2><span className="meta">Tap a time to change it</span></div>
          <div className="list-card">
            {schedule.map(entry => {
              const deleted = entry.clean_time === null
              const overridden = !entry.is_default && !deleted

              if (editingDate === entry.date) {
                return (
                  <div key={entry.date} className="vacuum-row" style={{ flexDirection: 'column', alignItems: 'stretch', gap: 8 }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <span style={{ fontSize: 15, fontWeight: isToday(entry.date) ? 600 : 500 }}>{formatDay(entry.date)}</span>
                      <span className="row-sub">{entry.shift_type ?? 'Day off'}</span>
                    </div>
                    <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                      <input
                        type="time"
                        value={editTime}
                        onChange={e => setEditTime(e.target.value)}
                        className="form-input"
                        style={{ flex: 1, padding: '6px 10px' }}
                        autoFocus
                      />
                      <button
                        onClick={handleEditSave}
                        className="pill pill-active"
                      >
                        Save
                      </button>
                      <button
                        onClick={handleEditCancel}
                        className="pill"
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                )
              }

              return (
                <div
                  key={entry.date}
                  className={`vacuum-row${deleted ? ' deleted' : ''}${overridden ? ' overridden' : ''}`}
                >
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <p className="vacuum-day">
                      {formatDay(entry.date)} · {entry.shift_type ?? 'Day off'}
                      {isToday(entry.date) && <span className="today-badge">Today</span>}
                    </p>
                    {deleted ? (
                      <p className="vacuum-none">No cleaning</p>
                    ) : (
                      <button className="vacuum-time" onClick={() => handleEditStart(entry)}>
                        {entry.clean_time}
                        {overridden && <small>edited</small>}
                      </button>
                    )}
                  </div>
                  <div className="vacuum-actions">
                    {deleted ? (
                      <button
                        onClick={() => handleRestore(entry.date)}
                        title="Restore"
                        aria-label="Restore"
                      >
                        <RestoreIcon />
                      </button>
                    ) : (
                      <>
                        <button
                          onClick={() => handleDelete(entry.date)}
                          title="Remove cleaning"
                          aria-label="Remove cleaning"
                        >
                          <TrashIcon />
                        </button>
                        {overridden && (
                          <button
                            onClick={() => handleRestore(entry.date)}
                            title="Restore default"
                            aria-label="Restore default"
                          >
                            <RestoreIcon />
                          </button>
                        )}
                      </>
                    )}
                  </div>
                </div>
              )
            })}
          </div>
          </section>
          <div style={{ padding: '4px 16px 0' }}>
            <button
              className="big-btn"
              onClick={handleWashAndGoto}
              disabled={sending}
              style={{ opacity: sending ? 0.6 : 1 }}
            >
              <VacuumIcon />
              {sending ? 'Sending…' : 'Prepare for upstairs'}
            </button>
          </div>
        </div>
      </div>
    </>
  )
}

function TrashIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M4 7h16M9 7V5h6v2M6.5 7l1 13h9l1-13" />
    </svg>
  )
}

function RestoreIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <path d="M4 12a8 8 0 1 0 2.5-5.8M4 4v4h4" />
    </svg>
  )
}
