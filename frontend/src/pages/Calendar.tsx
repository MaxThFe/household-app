import { useState, useEffect, useCallback } from 'react'
import { api, CalendarEvent, toISOWeek, offsetWeek, getMondayFromWeek, formatDateRange, todayISO, dateISO } from '../api/client'
import { useAuth } from '../App'
import { Modal } from '../components/Modal'
import { ChevronLeftIcon, ChevronRightIcon, PageHeader, PlusIcon, ShiftChip } from '../components/ui'

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

function EventRow({ event, onClick }: { event: CalendarEvent; onClick?: () => void }) {
  const isManual = event.source === 'manual'
  if (event.source === 'ics') return <ShiftChip title={event.title} />
  return (
    <div
      className="calendar-event-row"
      onClick={isManual ? onClick : undefined}
      style={isManual && onClick ? { cursor: 'pointer' } : undefined}
    >
      <div className="shift-dot-sm" style={{ background: event.color }} />
      <span>
        {event.title}
        {event.start_time && (
          <span className="time">
            {' '}{event.start_time}{event.end_time ? ` – ${event.end_time}` : ''}
          </span>
        )}
      </span>
    </div>
  )
}

// --- Event modal (add + edit) ---
interface EventModalProps {
  event?: CalendarEvent
  initialDate?: string
  onClose: () => void
  onSaved: () => void
}

function EventModal({ event, initialDate, onClose, onSaved }: EventModalProps) {
  const [title, setTitle] = useState(event?.title ?? '')
  const [date, setDate] = useState(event?.date ?? initialDate ?? todayISO())
  const [startTime, setStartTime] = useState(event?.start_time ?? '')
  const [endTime, setEndTime] = useState(event?.end_time ?? '')
  const [allDay, setAllDay] = useState(event ? event.all_day === 1 : false)
  const [saving, setSaving] = useState(false)
  const [deleting, setDeleting] = useState(false)

  async function handleSave() {
    if (!title.trim()) return
    setSaving(true)
    const payload = {
      date,
      title: title.trim(),
      start_time: allDay ? undefined : startTime || undefined,
      end_time: allDay ? undefined : endTime || undefined,
      all_day: allDay ? 1 : 0,
    }
    try {
      if (event) {
        await api.calendar.update(event.id, payload)
      } else {
        await api.calendar.create(payload)
      }
      onSaved()
      onClose()
    } catch {
      setSaving(false)
    }
  }

  async function handleDelete() {
    if (!event || !confirm(`Delete "${event.title}"?`)) return
    setDeleting(true)
    try {
      await api.calendar.delete(event.id)
      onSaved()
      onClose()
    } catch {
      setDeleting(false)
    }
  }

  return (
    <Modal
      title={event ? 'Edit event' : 'Add event'}
      onClose={onClose}
      footer={
        <>
          {event && (
            <button className="btn-danger" onClick={handleDelete} disabled={deleting}>Delete</button>
          )}
          <button className="btn-primary" onClick={handleSave} disabled={saving || !title.trim()}>
            {saving ? 'Saving…' : event ? 'Save' : 'Add event'}
          </button>
        </>
      }
    >
      <div className="form-group">
        <label className="form-label">Title</label>
        <input className="form-input" value={title} onChange={e => setTitle(e.target.value)} placeholder="Event name" autoFocus />
      </div>
      <div className="form-group">
        <label className="form-label">Date</label>
        <input className="form-input" type="date" value={date} onChange={e => setDate(e.target.value)} />
      </div>
      <label style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 16, cursor: 'pointer' }}>
        <input type="checkbox" checked={allDay} onChange={e => setAllDay(e.target.checked)} />
        <span style={{ fontSize: 14 }}>All day</span>
      </label>
      {!allDay && (
        <div style={{ display: 'flex', gap: 12 }}>
          <div className="form-group" style={{ flex: 1 }}>
            <label className="form-label">Start</label>
            <input className="form-input" type="time" value={startTime} onChange={e => setStartTime(e.target.value)} />
          </div>
          <div className="form-group" style={{ flex: 1 }}>
            <label className="form-label">End</label>
            <input className="form-input" type="time" value={endTime} onChange={e => setEndTime(e.target.value)} />
          </div>
        </div>
      )}
    </Modal>
  )
}

// --- Main calendar page ---

export default function CalendarPage() {
  const { config } = useAuth()
  const [week, setWeek] = useState(toISOWeek(new Date()))
  const [events, setEvents] = useState<CalendarEvent[]>([])
  const [showAddModal, setShowAddModal] = useState(false)
  const [addDate, setAddDate] = useState<string | undefined>()
  const [editingEvent, setEditingEvent] = useState<CalendarEvent | null>(null)

  const today = todayISO()
  const user2Name = config?.user2_name ?? 'Margaux'
  const currentWeek = toISOWeek(new Date())
  const isCurrentWeek = week === currentWeek
  const monday = getMondayFromWeek(week)
  const sunday = new Date(monday)
  sunday.setDate(monday.getDate() + 6)

  const startStr = dateISO(monday)
  const endStr = dateISO(sunday)

  const loadEvents = useCallback(() => {
    api.calendar.list({ start: startStr, end: endStr })
      .then(setEvents)
      .catch(() => {})
  }, [startStr, endStr])

  useEffect(() => { loadEvents() }, [loadEvents])

  const days = DAYS.map((day, i) => {
    const d = new Date(monday)
    d.setDate(monday.getDate() + i)
    const date = dateISO(d)
    return {
      date,
      day,
      dateNum: d.getDate(),
      isToday: date === today,
      events: events.filter(e => e.date === date),
    }
  })

  return (
    <div>
      <PageHeader title="Calendar" subtitle={formatDateRange(monday)}>
        {!isCurrentWeek && (
          <button className="pill" style={{ padding: '5px 12px', fontSize: 13 }} onClick={() => setWeek(currentWeek)}>Today</button>
        )}
        <button className="nav-btn" aria-label="Previous week" onClick={() => setWeek(w => offsetWeek(w, -1))}>
          <ChevronLeftIcon />
        </button>
        <button className="nav-btn" aria-label="Next week" onClick={() => setWeek(w => offsetWeek(w, 1))}>
          <ChevronRightIcon />
        </button>
        <button className="add-btn" aria-label="Add event" onClick={() => { setAddDate(undefined); setShowAddModal(true) }}>
          <PlusIcon />
        </button>
      </PageHeader>

      <div className="feed">
        <div className="week-list">
          {days.map(({ date, day, dateNum, isToday, events: dayEvents }) => (
            <div key={date} className={`wd${isToday ? ' today' : ''}`}>
              <div className="wd-date"><small>{day}</small><b>{dateNum}</b></div>
              <div className="wd-events">
                {dayEvents.length > 0
                  ? dayEvents.map(e => <EventRow key={e.id} event={e} onClick={() => setEditingEvent(e)} />)
                  : <span className="wd-none">Nothing planned</span>}
              </div>
            </div>
          ))}
        </div>

        {/* Legend */}
        <div className="legend">
          <span><i style={{ background: 'var(--bg-active)' }} />Shifts</span>
          <span><i style={{ background: '#2F8F8A' }} />{user2Name}</span>
          <span><i style={{ background: '#534AB7' }} />{config?.user1_name ?? 'Max'}</span>
        </div>
      </div>

      {showAddModal && (
        <EventModal
          initialDate={addDate}
          onClose={() => setShowAddModal(false)}
          onSaved={loadEvents}
        />
      )}

      {editingEvent && (
        <EventModal
          event={editingEvent}
          onClose={() => setEditingEvent(null)}
          onSaved={loadEvents}
        />
      )}
    </div>
  )
}


