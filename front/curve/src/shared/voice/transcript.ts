import { cleanTranscript } from './lid'

export type TranscriptRoute =
  | { kind: 'empty'; text: '' }
  | { kind: 'draft'; text: string }
  | { kind: 'send-image'; text: string }
  | { kind: 'send'; text: string }

export interface TranscriptRouteInput {
  text: string
  online: boolean
  hasImage: boolean
}

/**
 * Decide what to do with the finished transcript:
 * - silence / empty → nothing
 * - offline → keep it in the composer draft (the model is cached locally)
 * - online + a staged image → send the image message
 * - online → send a normal message
 */
export function routeTranscript({ text, online, hasImage }: TranscriptRouteInput): TranscriptRoute {
  const clean = cleanTranscript(text)
  if (!clean) return { kind: 'empty', text: '' }
  if (!online) return { kind: 'draft', text: clean }
  if (hasImage) return { kind: 'send-image', text: clean }
  return { kind: 'send', text: clean }
}
