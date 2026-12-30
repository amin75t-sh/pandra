import { createContext, useContext, useEffect, useRef, useState } from 'react'
import type { TutorUpload } from '../api/tutorApi'
import { useTurn } from '../../pages/Tutor/turnController'
import type { Completed } from '../api/turnApi'
import { useAuth } from '../hooks/useAuth'

export type EntryIntent =
  | { kind: 'send'; id: string }
  | { kind: 'signin' | 'record' }
  | { kind: 'navigate'; path: string }

type Draft = { text: string; file?: File; owner?: string }
type ConversationDraft = { text: string; image: TutorUpload | null }

export function useEntryState() {
  const { user, token, hydrating } = useAuth()
  const [draft, setDraft] = useState<Draft>({ text: '' })
  const conversations = useRef(new Map<string, ConversationDraft>())
  const [handoff, setHandoff] = useState<{ owner: string; result: Completed }>()
  const [intent, setIntent] = useState<EntryIntent>()
  const pending = useRef<EntryIntent | undefined>(undefined)
  const owner = user?.id
  const ready = Boolean(!hydrating && owner && token && user?.is_complete)
  const changed = Boolean(owner && draft.owner && draft.owner !== owner)

  // The upload and first turn must survive the transition from home to chat.
  const firstTurn = useTurn({
    owner,
    onDone(result) {
      if (!owner) return
      setDraft({ text: '', owner })
      setHandoff({ owner, result })
    },
  })

  function request(action?: EntryIntent) {
    pending.current = action
    setIntent(action)
  }
  function take() {
    if (!ready || changed) return
    const action = pending.current
    request()
    return action
  }
  useEffect(() => {
    function clear() {
      conversations.current.clear()
      setHandoff(undefined)
      setDraft({ text: '' })
      request()
    }
    window.addEventListener('entry:logout', clear)
    return () => window.removeEventListener('entry:logout', clear)
  }, [])
  useEffect(() => {
    if (changed) {
      conversations.current.clear()
      setHandoff(undefined)
      request()
      setDraft({ text: '' })
    } else if (owner && !draft.owner) setDraft((d) => ({ ...d, owner }))
  }, [owner, changed, draft.owner])

  const visible = changed || (draft.owner && !owner) ? { text: '' } : draft
  return {
    firstTurn,
    conversations,
    handoff,
    setHandoff,
    draft: visible,
    intent,
    ready,
    take,
    request,
    edit: (value: Draft) => setDraft({ ...value, owner }),
  }
}
export const EntryContext = createContext<ReturnType<typeof useEntryState> | null>(null)
export function useEntry() {
  const context = useContext(EntryContext)
  if (!context) throw Error('EntryProvider missing')
  return context
}
