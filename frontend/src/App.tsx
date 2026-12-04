import { useState, useEffect, useRef, createContext, useContext, useCallback } from 'react'
import { BrowserRouter, Routes, Route, NavLink, useLocation } from 'react-router-dom'
import { api, AppConfig, getUser, setUser } from './api/client'
import Home from './pages/Home'
import Meals from './pages/Meals'
import CalendarPage from './pages/Calendar'
import Recipes from './pages/Recipes'
import Rooms from './pages/Rooms'
import Shopping from './pages/Shopping'
import Spending from './pages/Spending'
import Tasks from './pages/Tasks'

// --- Auth context ---

interface AuthCtx {
  user: string
  config: AppConfig | null
}

const AuthContext = createContext<AuthCtx>({ user: '', config: null })
export const useAuth = () => useContext(AuthContext)

// --- User select screen ---

function UserSelect({ onSelect }: { onSelect: (name: string) => void }) {
  const [config, setConfig] = useState<AppConfig | null>(null)

  useEffect(() => {
    api.config.get().then(setConfig).catch(() => {})
  }, [])

  const names = config ? [config.user1_name, config.user2_name] : ['Max', 'Margaux']

  return (
    <div className="pin-screen">
      <div style={{ width: 64, height: 64, borderRadius: 32, background: 'var(--accent)', color: '#fff', display: 'grid', placeItems: 'center', marginBottom: 16 }}>
        <svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
          <path d="M3.5 11L12 3.5l8.5 7.5M6 9.5V20h4.5v-6h3v6H18V9.5" />
        </svg>
      </div>
      <h1>OurHome</h1>
      <p>Who are you?</p>
      <div className="user-buttons">
        {names.map(name => (
          <button key={name} className="user-btn" onClick={() => onSelect(name)}>
            {name}
          </button>
        ))}
      </div>
    </div>
  )
}

// --- Tab bar ---

const tabIcon = (children: React.ReactNode) => (
  <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
    {children}
  </svg>
)

const tabs = [
  {
    path: '/calendar',
    label: 'Calendar',
    icon: tabIcon(<><rect x="3.5" y="5" width="17" height="15" rx="2.5" /><path d="M3.5 10h17M8 3v4M16 3v4" /></>),
  },
  {
    path: '/meals',
    label: 'Meals',
    icon: tabIcon(<path d="M7 3v5a2 2 0 0 0 4 0V3M9 10v11M17 21V3c-2 1.5-3 4-3 7h3" />),
  },
  {
    path: '/',
    label: 'Home',
    icon: tabIcon(<path d="M3.5 11L12 3.5l8.5 7.5M6 9.5V20h4.5v-6h3v6H18V9.5" />),
  },
  {
    path: '/recipes',
    label: 'Recipes',
    icon: tabIcon(<path d="M12 6v14M12 6c-2-2-5-2-8-1v14c3-1 6-1 8 1M12 6c2-2 5-2 8-1v14c-3-1-6-1-8 1" />),
  },
  {
    path: '/shopping',
    label: 'Shopping',
    icon: tabIcon(<><path d="M3 4h2l2.2 11h11l2-8H6.3" /><circle cx="9" cy="19.5" r="1.3" /><circle cx="17" cy="19.5" r="1.3" /></>),
  },
]

// Sub-pages of Home keep the Home tab lit.
const HOME_SUBPAGES = ['/rooms', '/tasks', '/spending']

function TabBar() {
  const { pathname } = useLocation()
  const onHomeSubpage = HOME_SUBPAGES.includes(pathname)
  return (
    <nav className="tab-bar">
      {tabs.map(tab => (
        <NavLink
          key={tab.path}
          to={tab.path}
          end={tab.path === '/'}
          className={({ isActive }) => `tab-item${isActive || (tab.path === '/' && onHomeSubpage) ? ' active' : ''}`}
        >
          {tab.icon}
          <span>{tab.label}</span>
        </NavLink>
      ))}
    </nav>
  )
}

// --- Main app shell ---

function AppShell() {
  const screenRef = useRef<HTMLDivElement>(null)
  const [pullDistance, setPullDistance] = useState(0)
  const [refreshing, setRefreshing] = useState(false)
  const touchStartY = useRef(0)
  const pulling = useRef(false)
  const threshold = 80

  const onTouchStart = useCallback((e: React.TouchEvent) => {
    const el = screenRef.current
    if (el && el.scrollTop <= 0 && !refreshing) {
      touchStartY.current = e.touches[0].clientY
      pulling.current = true
    }
  }, [refreshing])

  const onTouchMove = useCallback((e: React.TouchEvent) => {
    if (!pulling.current) return
    const dy = e.touches[0].clientY - touchStartY.current
    if (dy > 0) {
      setPullDistance(Math.min(dy * 0.5, 120))
    } else {
      pulling.current = false
      setPullDistance(0)
    }
  }, [])

  const onTouchEnd = useCallback(() => {
    if (!pulling.current) return
    pulling.current = false
    if (pullDistance >= threshold) {
      setRefreshing(true)
      setPullDistance(threshold * 0.5)
      window.location.reload()
    } else {
      setPullDistance(0)
    }
  }, [pullDistance, threshold])

  return (
    <div className="app-shell">
      <div
        className="screen"
        ref={screenRef}
        onTouchStart={onTouchStart}
        onTouchMove={onTouchMove}
        onTouchEnd={onTouchEnd}
      >
        <div
          className="pull-indicator"
          style={{
            height: pullDistance,
            opacity: refreshing ? 1 : Math.min(pullDistance / threshold, 1),
          }}
        >
          <svg
            className={`pull-spinner${refreshing ? ' spinning' : ''}`}
            width="22"
            height="22"
            viewBox="0 0 22 22"
            style={{
              transform: refreshing ? undefined : `rotate(${pullDistance * 3}deg)`,
            }}
          >
            <circle cx="11" cy="11" r="9" fill="none" stroke="var(--text-muted)" strokeWidth="2"
              strokeDasharray="42" strokeDashoffset={refreshing ? '0' : `${42 - (pullDistance / threshold) * 42}`}
              strokeLinecap="round" />
          </svg>
        </div>
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/meals" element={<Meals />} />
          <Route path="/calendar" element={<CalendarPage />} />
          <Route path="/recipes" element={<Recipes />} />
          <Route path="/shopping" element={<Shopping />} />
          {/* Sub-pages of Home, so they get no tab of their own. */}
          <Route path="/rooms" element={<Rooms />} />
          <Route path="/tasks" element={<Tasks />} />
          <Route path="/spending" element={<Spending />} />
        </Routes>
      </div>
      <TabBar />
    </div>
  )
}

// --- Root ---

export default function App() {
  const [user, setUserState] = useState(getUser)
  const [config, setConfig] = useState<AppConfig | null>(null)

  useEffect(() => {
    api.config.get().then(setConfig).catch(() => {})
  }, [])

  const handleSelect = useCallback((name: string) => {
    setUser(name)
    setUserState(name)
  }, [])

  useEffect(() => {
    const handler = () => { localStorage.removeItem('ht_user'); setUserState('') }
    window.addEventListener('ht:unauthorized', handler)
    return () => window.removeEventListener('ht:unauthorized', handler)
  }, [])

  if (!user) {
    return (
      <div className="app-shell">
        <UserSelect onSelect={handleSelect} />
      </div>
    )
  }

  return (
    <AuthContext.Provider value={{ user, config }}>
      <BrowserRouter>
        <AppShell />
      </BrowserRouter>
    </AuthContext.Provider>
  )
}
