import avatar01 from '../../assets/personalization/avatar-01.png'
import avatar02 from '../../assets/personalization/avatar-02.png'
import avatar03 from '../../assets/personalization/avatar-03.png'
import avatar04 from '../../assets/personalization/avatar-04.png'
import avatar05 from '../../assets/personalization/avatar-05.png'
import avatar06 from '../../assets/personalization/avatar-06.png'
import avatar07 from '../../assets/personalization/avatar-07.png'
import avatar08 from '../../assets/personalization/avatar-08.png'
import avatar09 from '../../assets/personalization/avatar-09.png'
import avatar10 from '../../assets/personalization/avatar-10.png'
import avatar11 from '../../assets/personalization/avatar-11.png'
import avatar12 from '../../assets/personalization/avatar-12.png'
import avatar13 from '../../assets/personalization/avatar-13.png'
import avatar14 from '../../assets/personalization/avatar-14.png'
import avatar15 from '../../assets/personalization/avatar-15.png'
import avatar16 from '../../assets/personalization/avatar-16.png'
import avatar17 from '../../assets/personalization/avatar-17.png'
import avatar18 from '../../assets/personalization/avatar-18.png'
import avatar19 from '../../assets/personalization/avatar-19.png'
import avatar20 from '../../assets/personalization/avatar-20.png'
import avatar21 from '../../assets/personalization/avatar-21.png'
import avatar22 from '../../assets/personalization/avatar-22.png'
import avatar23 from '../../assets/personalization/avatar-23.png'
import avatar24 from '../../assets/personalization/avatar-24.png'
import avatar25 from '../../assets/personalization/avatar-25.png'
import avatar26 from '../../assets/personalization/avatar-26.png'
import avatar27 from '../../assets/personalization/avatar-27.png'
import avatar28 from '../../assets/personalization/avatar-28.png'
import avatar29 from '../../assets/personalization/avatar-29.png'
import avatar30 from '../../assets/personalization/avatar-30.png'

export type AvatarPriceGlyph = 'coin' | 'flame'

export interface AvatarOption {
  id: string
  name: string
  price: number
  priceGlyph: AvatarPriceGlyph
  image: string
}

/** Left-to-right order is intentional: it mirrors each row of personaliz.svg. */
export const AVATAR_OPTIONS: AvatarOption[] = [
  { id: 'pansa-default', name: 'پانزا', price: 0, priceGlyph: 'coin', image: avatar01 },
  { id: 'pansa-reader', name: 'پانزا', price: 0, priceGlyph: 'coin', image: avatar02 },
  { id: 'pansa-writer', name: 'پانزا', price: 0, priceGlyph: 'coin', image: avatar03 },
  { id: 'pansa-gamer', name: 'پانزا گیمر', price: 300, priceGlyph: 'coin', image: avatar04 },
  { id: 'bardia', name: 'بردیا', price: 300, priceGlyph: 'coin', image: avatar05 },
  { id: 'milo', name: 'میلو', price: 600, priceGlyph: 'coin', image: avatar06 },
  { id: 'mika', name: 'میکا', price: 600, priceGlyph: 'coin', image: avatar07 },
  { id: 'amin', name: 'امین', price: 800, priceGlyph: 'coin', image: avatar08 },
  { id: 'mahan', name: 'ماهان', price: 800, priceGlyph: 'coin', image: avatar09 },
  { id: 'atlas', name: 'اطلس', price: 1200, priceGlyph: 'coin', image: avatar10 },
  { id: 'kiana', name: 'کیانا', price: 1200, priceGlyph: 'coin', image: avatar11 },
  { id: 'luka', name: 'لوکا', price: 1200, priceGlyph: 'coin', image: avatar12 },
  { id: 'artin', name: 'آرتین', price: 1500, priceGlyph: 'coin', image: avatar13 },
  { id: 'juno', name: 'جونو', price: 1500, priceGlyph: 'coin', image: avatar14 },
  { id: 'ramtin', name: 'رامتین', price: 1700, priceGlyph: 'coin', image: avatar15 },
  { id: 'loka', name: 'لوکا', price: 1700, priceGlyph: 'coin', image: avatar16 },
  { id: 'helia-fox', name: 'هلیا', price: 2000, priceGlyph: 'coin', image: avatar17 },
  { id: 'max', name: 'مکس', price: 2000, priceGlyph: 'coin', image: avatar18 },
  { id: 'theo', name: 'تئو', price: 2000, priceGlyph: 'coin', image: avatar19 },
  { id: 'noa', name: 'نوآ', price: 2500, priceGlyph: 'coin', image: avatar20 },
  { id: 'robin', name: 'روبین', price: 2500, priceGlyph: 'coin', image: avatar21 },
  { id: 'leo', name: 'لئو', price: 3500, priceGlyph: 'coin', image: avatar22 },
  { id: 'helia-cat', name: 'هلیا', price: 3500, priceGlyph: 'coin', image: avatar23 },
  { id: 'nico', name: 'نیکو', price: 5000, priceGlyph: 'coin', image: avatar24 },
  { id: 'rio', name: 'ریو', price: 30, priceGlyph: 'flame', image: avatar25 },
  { id: 'melina', name: 'ملینا', price: 30, priceGlyph: 'flame', image: avatar26 },
  { id: 'arezo', name: 'آرزو', price: 60, priceGlyph: 'flame', image: avatar27 },
  { id: 'sora', name: 'سورا', price: 60, priceGlyph: 'flame', image: avatar28 },
  { id: 'amin-tiger', name: 'امین', price: 120, priceGlyph: 'flame', image: avatar29 },
  { id: 'alex', name: 'الکس', price: 120, priceGlyph: 'flame', image: avatar30 },
]

export const DEFAULT_AVATAR_ID = 'pansa-default'
const SELECTED_AVATAR_KEY = 'ta:selected-profile-avatar'

export function avatarById(id: string): AvatarOption | undefined {
  return AVATAR_OPTIONS.find((avatar) => avatar.id === id)
}

export function getSelectedAvatarId(): string {
  if (typeof window === 'undefined') return DEFAULT_AVATAR_ID
  try {
    const saved = window.localStorage.getItem(SELECTED_AVATAR_KEY)
    return saved && avatarById(saved) ? saved : DEFAULT_AVATAR_ID
  } catch {
    return DEFAULT_AVATAR_ID
  }
}

export function setSelectedAvatarId(id: string): void {
  if (!avatarById(id) || typeof window === 'undefined') return
  try {
    window.localStorage.setItem(SELECTED_AVATAR_KEY, id)
  } catch {
    // Selection still works for this render when storage is unavailable.
  }
}

export function selectedAvatar(): AvatarOption {
  return avatarById(getSelectedAvatarId()) ?? AVATAR_OPTIONS[0]
}
