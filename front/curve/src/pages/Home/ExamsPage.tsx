import { useNavigate } from 'react-router-dom'
import { ClipboardCheck, ChevronLeft } from 'lucide-react'
import { useAuth } from '../../shared/hooks/useAuth'
import { useDocumentTitle } from '../../shared/hooks/useDocumentTitle'
import { isPrimaryUser } from '../../shared/primary'
import { DailyChallengeCard } from './components/DailyChallengeCard'
import { FinalExamCard } from './components/FinalExamCard'
import { useHomeData } from './useHomeData'
import panda from '../../assets/mascot/panda-quiz.webp'
import s from './Home.module.css'

export default function ExamsPage() {
  const nav = useNavigate()
  const { user } = useAuth()
  const home = useHomeData()
  useDocumentTitle('آزمون')
  const target =
    home.active && home.continueNode
      ? '/app/quiz?' + new URLSearchParams({ roadmap: home.active.roadmapId, node: home.continueNode.nodeId })
      : null
  return (
    <main className={s.exams}>
      <section className={s.examHero}>
        <img src={panda} alt="" />
        <h1>آزمون‌ها</h1>
        <p>ببین کجاها رو خوب بلدی و چی رو باید مرور کنی.</p>
      </section>
      <button
        className={s.resume}
        disabled={home.status === 'loading'}
        onClick={() => (home.status === 'error' ? home.reload() : nav(target ?? '/app/roadmap'))}
      >
        <ClipboardCheck size={26} />
        <span>
          آزمون مرحله
          <small>
            {home.status === 'loading'
              ? 'در حال بررسی درسنامه‌ها…'
              : home.status === 'error'
                ? 'دریافت درسنامه‌ها ناموفق بود، دوباره بزن'
                : (home.continueNode?.header ?? 'برای شروع، یه درسنامه انتخاب کن')}
          </small>
        </span>
        <ChevronLeft />
      </button>
      {!isPrimaryUser(user) && (
        <>
          <DailyChallengeCard />
          <FinalExamCard />
        </>
      )}
    </main>
  )
}
