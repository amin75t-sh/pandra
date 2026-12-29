import type { ReactNode } from 'react'
import { EntryContext, useEntryState } from './entryContext'

export function EntryProvider({ children }: { children: ReactNode }) {
  return <EntryContext.Provider value={useEntryState()}>{children}</EntryContext.Provider>
}
