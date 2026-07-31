import { createBrowserRouter, Navigate } from 'react-router-dom'
import { AuthLayout } from '../layouts/AuthLayout'
import { AppLayout } from '../layouts/AppLayout'
import { SplashPage } from '../pages/Splash/SplashPage'
import { PhonePage } from '../pages/Phone/PhonePage'
import { OtpPage } from '../pages/Otp/OtpPage'
import { WelcomePage } from '../pages/Welcome/WelcomePage'
import { HomePage } from '../pages/Home/HomePage'
import { RoadmapPage } from '../pages/Roadmap/RoadmapPage'
import { RoadmapDetailPage } from '../pages/RoadmapDetail/RoadmapDetailPage'
import { LessonPage } from '../pages/Lesson/LessonPage'
import { TutorPage } from '../pages/Tutor/TutorPage'
import { FocusPage } from '../pages/Focus/FocusPage'
import { ProfilePage } from '../pages/Profile/ProfilePage'
import { QuizPage } from '../pages/Quiz/QuizPage'
import { ResultPage } from '../pages/Result/ResultPage'
import { ProgressPage } from '../pages/Progress/ProgressPage'
import { NotificationsPage } from '../pages/Notifications/NotificationsPage'

/**
 * Routes — onboarding (auth) flow + the authenticated app (design-only mock).
 * The `/app/*` routes are intentionally ungated for now; backend wiring is a
 * follow-up. `/welcome` redirects to the real home so post-login lands there.
 */
export const router = createBrowserRouter([
  {
    element: <AuthLayout />,
    children: [
      { path: '/', element: <SplashPage /> },
      { path: '/phone', element: <PhonePage /> },
      { path: '/otp', element: <OtpPage /> },
      { path: '/welcome', element: <WelcomePage /> },
    ],
  },
  // Authenticated app shell — full bottom nav.
  {
    element: <AppLayout nav="home" />,
    children: [{ path: '/app/home', element: <HomePage /> }],
  },
  {
    element: <AppLayout nav="roadmap" />,
    children: [
      { path: '/app/roadmap', element: <RoadmapPage /> },
      { path: '/app/roadmap/:id', element: <RoadmapDetailPage /> },
      { path: '/app/roadmap/:id/lesson/:nodeId', element: <LessonPage /> },
    ],
  },
  {
    element: <AppLayout nav="tutor" pb="150px" />,
    children: [{ path: '/app/tutor', element: <TutorPage /> }],
  },
  {
    element: <AppLayout nav="focus" />,
    children: [{ path: '/app/focus', element: <FocusPage /> }],
  },
  {
    element: <AppLayout nav="profile" />,
    children: [
      { path: '/app/profile', element: <ProfilePage /> },
      { path: '/app/progress', element: <ProgressPage /> },
    ],
  },
  // Quiz uses the subtle nav variant (no highlighted tab).
  {
    element: <AppLayout subtle pb="180px" />,
    children: [{ path: '/app/quiz', element: <QuizPage /> }],
  },
  // Result hides the bottom nav entirely.
  {
    element: <AppLayout noNav />,
    children: [{ path: '/app/result', element: <ResultPage /> }],
  },
  // Lock-screen notifications — standalone, full-bleed.
  { path: '/notifications', element: <NotificationsPage /> },
  { path: '*', element: <Navigate to="/app/home" replace /> },
])
