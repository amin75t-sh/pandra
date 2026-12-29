type Card = { id: string; steps: unknown[] }
export type CardState = Record<string, number>
type Action = { type: 'next' | 'toggle' | 'full'; id: string } | { type: 'all' }

export function initialCards(cards: Card[]): CardState {
  return cards.length ? { [cards[0].id]: 1 } : {}
}

export function reduceCards(state: CardState, cards: Card[], action: Action): CardState {
  if (action.type === 'all') return Object.fromEntries(cards.map((c) => [c.id, Math.max(1, c.steps.length)]))
  const card = cards.find((c) => c.id === action.id)
  if (!card) return state
  const next = { ...state }
  const visible = Object.hasOwn(state, card.id) ? state[card.id] : 0
  if (action.type === 'toggle' && visible) delete next[card.id]
  else
    return {
      ...state,
      [card.id]: Math.max(1, Math.min(card.steps.length, action.type === 'full' ? Infinity : visible + 1)),
    }
  return next
}
