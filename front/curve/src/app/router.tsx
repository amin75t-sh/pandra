import { lazy, Suspense } from 'react'
import type { ReactNode } from 'react'
import { createBrowserRouter, Navigate } from 'react-router-dom'
import { Box } from '@mui/material'
import { PageSkeleton } from '../shared/components/Skeletons'
import { RouteError } from './RouteError'
import { AuthLayout } from '../layouts/AuthLayout'
import { AppLayout } from '../layouts/AppLayout'
import { BOTTOM_NAV_OFFSET } from '../theme/layout'
import { AuthGuard } from '../shared/components/AuthGuard'
import { GuestGuard } from '../shared/components/GuestGuard'
import { ProfileCompletionGuard } from '../shared/components/ProfileCompletionGuard'
import { useAuth } from '../shared/hooks/useAuth'
import { isPrimaryUser } from '../shared/primary'
// Splash is the first paint on a cold start, so it stays in the main bundle;
// everything else is split so the onboarding flow doesn't ship the whole app.
import { SplashPage } from '../pages/Splash/SplashPage'

const PhonePage = lazy(() => import('../pages/Phone/PhonePage').then((m) => ({ default: m.PhonePage })))
const OtpPage = lazy(() => import('../pages/Otp/OtpPage').then((m) => ({ default: m.OtpPage })))
const WelcomePage = lazy(() => import('../pages/Welcome/WelcomePage').then((m) => ({ default: m.WelcomePage })))
const CompleteProfilePage = lazy(() => import('../pages/CompleteProfile/CompleteProfilePage').then((m) => ({ default: m.CompleteProfilePage })))
const HomePage = lazy(() => import('../pages/Home/HomePage').then((m) => ({ default: m.HomePage })))
const RoadmapPage = lazy(() => import('../pages/Roadmap/RoadmapPage').then((m) => ({ default: m.RoadmapPage })))
const RoadmapDetailPage = lazy(() => import('../pages/RoadmapDetail/RoadmapDetailPage').then((m) => ({ default: m.RoadmapDetailPage })))
const LessonPage = lazy(() => import('../pages/Lesson/LessonPage').then((m) => ({ default: m.LessonPage })))
const TutorPage = lazy(() => import('../pages/Tutor/TutorPage').then((m) => ({ default: m.TutorPage })))
const FocusPage = lazy(() => import('../pages/Focus/FocusPage').then((m) => ({ default: m.FocusPage })))
const CompetitionPage = lazy(() => import('../pages/Competition/CompetitionPage').then((m) => ({ default: m.CompetitionPage })))
const ProfilePage = lazy(() => import('../pages/Profile/ProfilePage').then((m) => ({ default: m.ProfilePage })))
const PersonalizationPage = lazy(() => import('../pages/Profile/PersonalizationPage').then((m) => ({ default: m.PersonalizationPage })))
const AccountPage = lazy(() => import('../pages/Profile/AccountPage').then((m) => ({ default: m.AccountPage })))
const SettingsPage = lazy(() => import('../pages/Profile/SettingsPage').then((m) => ({ default: m.SettingsPage })))
const AchievementsPage = lazy(() => import('../pages/Profile/AchievementsPage').then((m) => ({ default: m.AchievementsPage })))
const InvitePage = lazy(() => import('../pages/Profile/InvitePage').then((m) => ({ default: m.InvitePage })))
const SupportPage = lazy(() => import('../pages/Profile/SupportPage').then((m) => ({ default: m.SupportPage })))
const LegalPage = lazy(() => import('../pages/Profile/LegalPage').then((m) => ({ default: m.LegalPage })))
const AboutPage = lazy(() => import('../pages/Profile/AboutPage').then((m) => ({ default: m.AboutPage })))
const PlansPage = lazy(() => import('../pages/Plans/PlansPage').then((m) => ({ default: m.PlansPage })))
const MockPayPage = lazy(() => import('../pages/Plans/MockPayPage').then((m) => ({ default: m.MockPayPage })))
const CallbackPage = lazy(() => import('../pages/Plans/CallbackPage').then((m) => ({ default: m.CallbackPage })))
const QuizPage = lazy(() => import('../pages/Quiz/QuizPage').then((m) => ({ default: m.QuizPage })))
const DailyChallengePage = lazy(() => import('../pages/DailyChallenge/DailyChallengePage').then((m) => ({ default: m.DailyChallengePage })))
const FinalExamsPage = lazy(() => import('../pages/FinalExams/FinalExamsPage').then((m) => ({ default: m.FinalExamsPage })))
const FinalExamAttemptPage = lazy(() => import('../pages/FinalExams/FinalExamAttemptPage').then((m) => ({ default: m.FinalExamAttemptPage })))
const ExamChatPage = lazy(() => import('../pages/FinalExams/ExamChatPage').then((m) => ({ default: m.ExamChatPage })))
const ResultPage = lazy(() => import('../pages/Result/ResultPage').then((m) => ({ default: m.ResultPage })))
const ProgressPage = lazy(() => import('../pages/Progress/ProgressPage').then((m) => ({ default: m.ProgressPage })))
const NotificationsPage = lazy(() => import('../pages/Notifications/NotificationsPage').then((m) => ({ default: m.NotificationsPage })))
const CreateTopicSessionPage = lazy(() => import('../pages/AdaptiveLearning/CreateTopicSessionPage').then((m) => ({ default: m.CreateTopicSessionPage })))
const DiagnosticPage = lazy(() => import('../pages/AdaptiveLearning/DiagnosticPage').then((m) => ({ default: m.DiagnosticPage })))
const RoadmapReviewPage = lazy(() => import('../pages/AdaptiveLearning/RoadmapReviewPage').then((m) => ({ default: m.RoadmapReviewPage })))
const LearningSessionPage = lazy(() => import('../pages/AdaptiveLearning/LearningSessionPage').then((m) => ({ default: m.LearningSessionPage })))
const AdaptationReviewPage = lazy(() => import('../pages/AdaptiveLearning/AdaptationReviewPage').then((m) => ({ default: m.AdaptationReviewPage })))

/** A screen-shaped placeholder while a route's chunk is in flight. */
function RouteFallback() {
  return (
    <Box aria-busy="true" sx={{ minHeight: '60dvh' }}>
      <PageSkeleton />
    </Box>
  )
}

/** Each lazy element gets its own boundary so one slow chunk doesn't blank the shell. */
const suspended = (node: ReactNode) => <Suspense fallback={<RouteFallback />}>{node}</Suspense>

/** High-school-only destinations (final exams, daily challenge) stay closed to
 * primary learners, even on a direct URL or an old history link. */
function PrimaryBlocked({ children }: { children: ReactNode }) {
  const { user } = useAuth()
  if (isPrimaryUser(user)) return <Navigate to="/app/home" replace />
  return <>{children}</>
}

/**
 * Routes — the onboarding (auth) flow plus the authenticated app.
 *
 * Everything under `/app/*` (and the notifications screen, which shows the
 * learner's own alerts) sits behind <AuthGuard>: no token means a redirect to
 * /phone carrying the attempted path, so verification returns you where you
 * were going. `/welcome` redirects to the real home so post-login lands there.
 */
export const router = createBrowserRouter([
  {
    element: <AuthLayout />,
    errorElement: <RouteError />,
    children: [
      {
        element: <GuestGuard />,
        children: [
          { path: '/', element: <SplashPage /> },
          { path: '/phone', element: suspended(<PhonePage />) },
          { path: '/otp', element: suspended(<OtpPage />) },
          { path: '/welcome', element: suspended(<WelcomePage />) },
        ],
      },
      {
        element: <ProfileCompletionGuard />,
        children: [
          { path: '/complete-profile', element: suspended(<CompleteProfilePage />) },
        ],
      },
    ],
  },
  // ---- authenticated app ----------------------------------------------------
  {
    element: <AuthGuard />,
    // A page that throws while rendering shows a way out, never a blank screen.
    errorElement: <RouteError />,
    children: [
      {
        element: <AppLayout nav="home" />,
        children: [{ path: '/app/home', element: suspended(<HomePage />) }],
      },
      {
        element: <AppLayout nav="roadmap" />,
        children: [
          { path: '/app/roadmap', element: suspended(<RoadmapPage />) },
          { path: '/app/roadmap/:id', element: suspended(<RoadmapDetailPage />) },
          { path: '/app/roadmap/:id/lesson/:nodeId', element: suspended(<LessonPage />) },
          { path: '/app/learn/new', element: suspended(<CreateTopicSessionPage />) },
          { path: '/app/learn/:id/diagnostic', element: suspended(<DiagnosticPage />) },
          { path: '/app/learn/:id/roadmap-review', element: suspended(<RoadmapReviewPage />) },
          { path: '/app/learn/:id/adaptation', element: suspended(<AdaptationReviewPage />) },
        ],
      },
      {
        // Clears the bottom nav plus the lesson's fixed action bar (24px fade +
        // 48px button + 16px) and 16px of breathing room above it.
        element: <AppLayout nav="roadmap" pb={`calc(${BOTTOM_NAV_OFFSET} + 104px)`} />,
        children: [{ path: '/app/learn/:id', element: suspended(<LearningSessionPage />) }],
      },
      {
        // Clears the fixed composer, which is 127px tall now that it paints a
        // full-bleed background; at 100px the last message sat under the bar.
        element: <AppLayout noNav pb="140px" />,
        children: [{ path: '/app/tutor', element: suspended(<TutorPage />) }],
      },
      {
        element: <AppLayout nav="focus" />,
        children: [{ path: '/app/focus', element: suspended(<FocusPage />) }],
      },
      {
        element: <AppLayout />,
        children: [{ path: '/app/competition', element: suspended(<CompetitionPage />) }],
      },
      {
        element: <AppLayout nav="profile" />,
        children: [
          { path: '/app/profile', element: suspended(<ProfilePage />) },
          { path: '/app/profile/settings', element: suspended(<SettingsPage />) },
          { path: '/app/progress', element: suspended(<ProgressPage />) },
        ],
      },
      {
        element: <AppLayout noNav />,
        children: [
          { path: '/app/profile/personalize', element: suspended(<PersonalizationPage />) },
          { path: '/app/profile/account', element: suspended(<AccountPage />) },
          { path: '/app/profile/achievements', element: suspended(<AchievementsPage />) },
          { path: '/app/profile/invite', element: suspended(<InvitePage />) },
          { path: '/app/profile/support', element: suspended(<SupportPage />) },
          { path: '/app/profile/legal', element: suspended(<LegalPage />) },
          { path: '/app/profile/about', element: suspended(<AboutPage />) },
          { path: '/app/plans', element: suspended(<PlansPage />) },
          { path: '/app/plans/mock-pay', element: suspended(<MockPayPage />) },
          { path: '/app/plans/callback', element: suspended(<CallbackPage />) },
        ],
      },
      // Quiz uses the subtle nav variant (no highlighted tab).
      {
        element: <AppLayout subtle pb="180px" />,
        children: [{ path: '/app/quiz', element: suspended(<QuizPage />) }],
      },
      // Daily Challenge is its own destination, not a nav-tab screen.
      {
        element: <AppLayout subtle pb="180px" />,
        children: [{ path: '/app/daily-challenge', element: suspended(<PrimaryBlocked><DailyChallengePage /></PrimaryBlocked>) }],
      },
      // Final exam bank: its own destination, like the daily challenge.
      {
        element: <AppLayout noNav pb="32px" />,
        children: [{ path: '/app/final-exams', element: suspended(<PrimaryBlocked><FinalExamsPage /></PrimaryBlocked>) }],
      },
      // Sitting, grading and going over an exam: full screen, each with its
      // own sticky header and footer, so no bottom nav and no extra padding.
      {
        element: <AppLayout noNav pb="0" />,
        children: [
          { path: '/app/final-exams/attempts/:id', element: suspended(<PrimaryBlocked><FinalExamAttemptPage /></PrimaryBlocked>) },
          { path: '/app/final-exams/attempts/:id/chat', element: suspended(<PrimaryBlocked><ExamChatPage /></PrimaryBlocked>) },
          { path: '/app/final-exams/attempts/:id/chat/:questionId', element: suspended(<PrimaryBlocked><ExamChatPage /></PrimaryBlocked>) },
        ],
      },
      // Result hides the bottom nav entirely.
      {
        element: <AppLayout noNav />,
        children: [{ path: '/app/result', element: suspended(<ResultPage />) }],
      },
      // Lock-screen notifications — standalone, full-bleed, but still the
      // learner's own data, so it stays behind the guard.
      { path: '/notifications', element: suspended(<NotificationsPage />) },
    ],
  },
  { path: '*', element: <Navigate to="/app/home" replace /> },
])
