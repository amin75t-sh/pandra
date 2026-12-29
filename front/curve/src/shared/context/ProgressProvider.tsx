import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { getProgress } from '../api/progressApi'
import type { Progress, XpAward } from '../api/progressApi'
import { ApiError } from '../api/client'
import { useAuth } from '../hooks/useAuth'
import { getToken } from '../../utils/storage'
import { useToast } from '../components/Toast'
import { toFa } from '../../utils/faDigits'
import { LevelUpModal } from '../components/LevelUpModal'

interface ProgressContextValue {
  progress: Progress | null
  loading: boolean
  error: string | null
  /** Refetch authoritative progress from the backend. */
  refresh: () => Promise<void>
  /** Fold an award response into local state + fire the toast / level-up modal. */
  applyAward: (award: XpAward) => void
}

const ProgressContext = createContext<ProgressContextValue | null>(null)

/**
 * Holds the learner's authoritative XP/level state so the header chip, quiz page,
 * and progress screens share one source of truth. Awards patch it in place (no
 * refetch), and level-ups raise the celebration modal exactly once.
 */
export function ProgressProvider({ children }: { children: ReactNode }) {
  const toast = useToast()
  const {user} = useAuth()
  const owner = user?.is_complete ? user.id : null
  const [progress, setProgress] = useState<Progress | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [levelUpTo, setLevelUpTo] = useState<number | null>(null)

  const refresh = useCallback(async () => {
    const token = getToken()
    if (!owner || !token) {
      setProgress(null)
      return
    }
    setLoading(true)
    setError(null)
    try {
      const value = await getProgress()
      if (getToken() === token) setProgress(value)
    } catch (e) {
      if (getToken() === token) setError(e instanceof ApiError ? e.message : 'دریافت پیشرفت ناموفق بود.')
    } finally {
      setLoading(false)
    }
  }, [owner])

  useEffect(() => {
    setLevelUpTo(null)
    setProgress(null)
    void refresh()
  }, [refresh])

  const applyAward = useCallback((a: XpAward) => {
    setProgress((prev) => ({
      totalXp: a.totalXp,
      currentLevel: a.currentLevel,
      levelTitle: prev?.levelTitle ?? '',
      levelMinXp: a.levelMinXp,
      nextLevelMinXp: a.nextLevelMinXp,
      xpToNextLevel: a.xpToNextLevel,
      currentStreakDays: prev?.currentStreakDays ?? 0,
      longestStreakDays: prev?.longestStreakDays ?? 0,
      dailyXpEarned: a.dailyXpEarned,
      dailyXpCap: a.dailyXpCap,
    }))
    if (a.awardedXp > 0) toast.show(`+${toFa(a.awardedXp)} امتیاز`)
    if (a.leveledUp) setLevelUpTo(a.currentLevel)
  }, [toast])

  return (
    <ProgressContext.Provider value={{ progress, loading, error, refresh, applyAward }}>
      {children}
      <LevelUpModal open={levelUpTo != null} level={levelUpTo} onClose={() => setLevelUpTo(null)} />
    </ProgressContext.Provider>
  )
}

/** Access shared XP/level state. Must be used inside <ProgressProvider>. */
export function useUserProgress(): ProgressContextValue {
  const ctx = useContext(ProgressContext)
  if (!ctx) throw new Error('useUserProgress must be used inside <ProgressProvider>')
  return ctx
}
