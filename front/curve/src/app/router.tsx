import { createBrowserRouter, Navigate } from 'react-router-dom'
import { AuthLayout } from '../layouts/AuthLayout'
import { SplashPage } from '../pages/Splash/SplashPage'
import { PhonePage } from '../pages/Phone/PhonePage'
import { OtpPage } from '../pages/Otp/OtpPage'
import { WelcomePage } from '../pages/Welcome/WelcomePage'

/** Onboarding flow: splash → phone → otp → welcome. */
export const router = createBrowserRouter([
  {
    element: <AuthLayout />,
    children: [
      { path: '/', element: <SplashPage /> },
      { path: '/phone', element: <PhonePage /> },
      { path: '/otp', element: <OtpPage /> },
      { path: '/welcome', element: <WelcomePage /> },
      { path: '*', element: <Navigate to="/" replace /> },
    ],
  },
])
