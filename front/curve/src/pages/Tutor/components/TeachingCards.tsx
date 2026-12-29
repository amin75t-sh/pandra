import { useEffect, useRef, useState } from 'react'
import { BookOpen, CheckCircle2, ChevronDown, ChevronLeft, PencilLine } from 'lucide-react'
import { MarkdownText } from '../../../shared/components/MarkdownText'
import { prepareTutorAnswer } from '../../../shared/markdown/tutorReadability'
import { trackEvent } from '../../../shared/api/analyticsApi'
import { useBambooPrice } from '../../../shared/hooks/useBambooBalance'
import { witnessStep } from '../../../shared/entry/visit'
import type { ChatMessage } from '../../../shared/api/tutorApi'
import type { StepRef } from '../../../shared/api/turnApi'
import { toFa } from '../../../utils/faDigits'
import { initialCards, reduceCards } from '../teachingState'
import s from './TeachingCards.module.css'

interface Props {
  message: ChatMessage
  fresh: boolean
  disabled: boolean
  onSources: () => void
  onAsk: (text: string, focus: StepRef) => void
  onCorrect: (text: string, messageId: string) => void
}

export function TeachingCards({ message, fresh, disabled, onSources, onAsk, onCorrect }: Props) {
  const { cards, reading } = message.teaching!
  const [visible, setVisible] = useState(() => initialCards(cards))
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState(reading ?? '')
  const price = useBambooPrice('tutor.message')
  const sources = message.evidence?.sources ?? []
  const message_id = message.id!
  const root = useRef<HTMLDivElement>(null)
  const complete = cards.every((c) => Object.hasOwn(visible, c.id) && visible[c.id] >= c.steps.length)

  useEffect(() => {
    const status = message.answer_meta?.grounding_status
    if (!fresh || !root.current || !message_id || status === 'unsupported' || status === 'insufficient')
      return
    const observer = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting || entry.intersectionRect.height < 12 || document.hidden) continue
        const { question, step } = (entry.target as HTMLElement).dataset
        if (question && step) {
          witnessStep(message_id, question, step)
          observer.disconnect()
          break
        }
      }
    })
    function watch() {
      observer.disconnect()
      root.current?.querySelectorAll('[data-step]').forEach((node) => observer.observe(node))
    }
    watch()
    document.addEventListener('visibilitychange', watch)
    return () => {
      observer.disconnect()
      document.removeEventListener('visibilitychange', watch)
    }
  }, [fresh, message_id, visible, message.answer_meta?.grounding_status])

  function show(action: Parameters<typeof reduceCards>[2]) {
    const id = action.type === 'all' ? null : action.id
    if (action.type !== 'toggle' || !Object.hasOwn(visible, action.id)) {
      trackEvent(
        action.type === 'toggle' ? 'card_opened' : action.type === 'next' ? 'step_opened' : 'solution_opened',
        { message_id, meta: { question_id: id, mode: action.type } },
      )
    }
    setVisible((prev) => reduceCards(prev, cards, action))
  }
  function rich(body: string) {
    return (
      <MarkdownText
        dir="rtl"
        citations
        color="inherit"
        sx={{ fontSize: 14.5, lineHeight: 2, '& p': { mb: 0 } }}
      >
        {prepareTutorAnswer(body, sources.length)}
      </MarkdownText>
    )
  }

  return (
    <div
      ref={root}
      className={s.wrap}
      onClick={(e) => {
        if ((e.target as Element).closest('.ta-cite')) onSources()
      }}
    >
      {reading && (
        <div className={s.reading}>
          <div className={s.bar}>
            <strong>از روی عکس خوندم</strong>
            {!editing && (
              <button onClick={() => setEditing(true)}>
                <PencilLine size={15} />
                اصلاح متن
              </button>
            )}
          </div>
          {editing ? (
            <>
              <textarea
                aria-label="اصلاح متن عکس"
                value={text}
                onChange={(e) => setText(e.target.value)}
                rows={4}
              />
              <small>
                {price == null ? 'در انتظار قیمت پیام…' : 'ارسال اصلاح ' + toFa(price) + ' بامبو هزینه داره.'}
              </small>
              <div className={s.actions}>
                <button
                  className={s.next}
                  disabled={disabled || price == null || !text.trim() || text.trim() === reading.trim()}
                  onClick={() => onCorrect(text.trim(), message_id)}
                >
                  ارسال اصلاح
                </button>
                <button
                  onClick={() => {
                    setEditing(false)
                    setText(reading)
                  }}
                >
                  انصراف
                </button>
              </div>
            </>
          ) : (
            rich(reading)
          )}
        </div>
      )}
      {cards.length > 1 && (
        <div className={s.bar}>
          <strong>{toFa(cards.length)} سؤال</strong>
          {!complete && <button onClick={() => show({ type: 'all' })}>نمایش همهٔ جواب‌ها</button>}
        </div>
      )}
      {cards.map((card) => {
        const id = card.id
        const count = Object.hasOwn(visible, id) ? visible[id] : 0
        const solved = card.status === 'solved'
        const full = count >= card.steps.length
        const focus = { message_id, question_id: id }
        return (
          <section key={id} className={s.card}>
            <button
              className={s.title}
              aria-expanded={count > 0}
              onClick={() => show({ type: 'toggle', id })}
            >
              <span>{toFa(card.number)}</span>
              {card.title}
              {count ? <ChevronDown size={18} /> : <ChevronLeft size={18} />}
            </button>
            {count > 0 && (
              <div className={s.body}>
                {!solved ? (
                  <p>{card.guidance || 'این بخش رو واضح‌تر بنویس یا عکس تازه بفرست.'}</p>
                ) : (
                  <>
                    {card.steps.slice(0, count).map((step, i) => {
                      const indices = step.source_indices.filter((index) => sources[index - 1])
                      return (
                        <div
                          key={step.id}
                          className={s.step}
                          data-question={id}
                          data-step={indices.length ? step.id : undefined}
                        >
                          <div className={s.bar}>
                            <strong>
                              قدم {toFa(i + 1)} از {toFa(card.steps.length)}
                            </strong>
                            {indices.length > 0 && (
                              <button aria-label="منابع قدم" onClick={onSources}>
                                <BookOpen size={15} />
                                {indices.map((index) => toFa(index)).join('، ')}
                              </button>
                            )}
                          </div>
                          {rich(step.body)}
                          <button
                            className={s.more}
                            disabled={disabled}
                            onClick={() =>
                              onAsk('این مرحله رو بیشتر توضیح بده', { ...focus, step_id: step.id })
                            }
                          >
                            این مرحله رو بیشتر توضیح بده
                          </button>
                        </div>
                      )
                    })}
                    {full && card.final ? (
                      <div className={s.final}>
                        <strong>
                          <CheckCircle2 size={17} />
                          جواب نهایی
                        </strong>
                        {rich(card.final)}
                      </div>
                    ) : (
                      <div className={s.actions}>
                        <button className={s.next} onClick={() => show({ type: 'next', id })}>
                          قدم بعدی <ChevronLeft size={16} />
                        </button>
                        <button onClick={() => show({ type: 'full', id })}>راه‌حل کامل</button>
                      </div>
                    )}
                  </>
                )}
                {full && (
                  <div className={s.suggestions}>
                    {card.suggestions?.slice(0, 3).map((a) => (
                      <button key={a.prompt} disabled={disabled} onClick={() => onAsk(a.prompt, focus)}>
                        {a.label}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}
          </section>
        )
      })}
    </div>
  )
}
