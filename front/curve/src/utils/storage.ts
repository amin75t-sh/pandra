const TOKEN_KEY = 'auth.token'

/** Bearer-token persistence in localStorage. */
export const saveToken = (t: string): void => localStorage.setItem(TOKEN_KEY, t)
export const getToken = (): string | null => localStorage.getItem(TOKEN_KEY)
export const clearToken = (): void => localStorage.removeItem(TOKEN_KEY)
