import { useEffect } from 'react'
import { Box, Typography } from '@mui/material'
import { useNavigate } from 'react-router-dom'
import { Mascot } from '../Splash/components/Mascot'
import { PrimaryButton } from '../../shared/components/PrimaryButton'
import { useAuth } from '../../shared/hooks/useAuth'
import { fetchMe } from '../../shared/api/authApi'
import { toFa } from '../../utils/faDigits'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'

/** Minimal post-login placeholder (home screen is out of scope). */
export function WelcomePage() {
  const nav = useNavigate()
  const { token, user, setUser, logout } = useAuth()
  useDocumentTitle('خوش آمدی')

  useEffect(() => {
    if (!token) {
      nav('/', { replace: true })
      return
    }
    // token survived a refresh but user object didn't — reload it, then land
    // on the authenticated home screen.
    if (!user) {
      fetchMe()
        .then((u) => {
          setUser(u)
          nav('/app/home', { replace: true })
        })
        .catch(() => {
          logout()
          nav('/', { replace: true })
        })
    } else {
      nav('/app/home', { replace: true })
    }
  }, [token, user, setUser, logout, nav])

  return (
    <Box
      sx={{
        flex: 1,
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'space-between',
        p: 3,
      }}
    >
      <Box sx={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 2, mt: 8 }}>
        <Mascot size={140} />
        <Typography variant="h1" sx={{ fontSize: 26 }}>
          خوش آمدی!
        </Typography>
        <Typography sx={{ color: 'text.secondary', textAlign: 'center' }}>
          با موفقیت وارد شدی
          {user ? ` — ${toFa(user.phone.replace('+98', '0'))}` : ''}.
        </Typography>
      </Box>

      <PrimaryButton
        variant="outlined"
        onClick={() => {
          logout()
          nav('/', { replace: true })
        }}
      >
        خروج از حساب
      </PrimaryButton>
    </Box>
  )
}
