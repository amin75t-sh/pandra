/**
 * Tiny classname joiner — filters falsy values and joins with a space.
 * Avoids pulling a dependency for a job this small.
 *
 * @example cn('card', isActive && 'active', undefined) → "card active"
 */
export type ClassValue = string | number | false | null | undefined

export function cn(...values: ClassValue[]): string {
  return values.filter(Boolean).join(' ')
}
