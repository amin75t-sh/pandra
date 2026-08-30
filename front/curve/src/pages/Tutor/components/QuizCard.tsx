import { Box, Typography } from '@mui/material'

import type { QuizQuestion } from '../../../shared/api/tutorApi'
import { tokens } from '../../../theme/tokens'
import { toFa } from '../../../utils/faDigits'

interface Props {
  quiz: QuizQuestion
  /** Sends the chosen option as the student's next message. The backend matches
   * it back to an index and grades it — see TutorService._resolve_quiz_answer. */
  onAnswer: (optionText: string) => void
  /** False for every quiz except the newest one. The backend only ever grades
   * the newest question (TutorService._pending_quiz), so an older card must not
   * look answerable: clicking it would post the option text as an ordinary
   * message and the tutor would go searching the textbook for it. */
  live: boolean
  disabled?: boolean
}

/** The four options of a quick-check question.
 *
 * While `status` is `asked` every option is a button. Once answered the buttons
 * become a read-only result: the correct option is always marked, and a wrong
 * pick is marked too, so the student can see both what they chose and what was
 * right without scrolling back.
 */
export function QuizCard({ quiz, onAnswer, live, disabled }: Props) {
  const answered = quiz.status === 'answered'
  // Anything that isn't a live, unanswered question is read-only: an answered
  // one, a skipped one, and any question further up the transcript.
  const readOnly = answered || !live || quiz.status !== 'asked'
  const selected = quiz.selected_index ?? null

  return (
    <Box
      component={answered ? 'div' : 'fieldset'}
      sx={{
        display: 'flex', flexDirection: 'column', gap: '7px',
        m: 0, p: 0, border: 'none', minInlineSize: 0,
      }}
    >
      {!readOnly && (
        <Typography
          component="legend"
          sx={{ p: 0, mb: '2px', fontSize: 11, fontWeight: 700, color: tokens.muted }}
        >
          یک گزینه را انتخاب کن
        </Typography>
      )}
      {quiz.options.map((option, index) => {
        const isCorrect = answered && index === quiz.correct_index
        const isWrongPick = answered && index === selected && index !== quiz.correct_index
        // Untouched options fade once answered so the two marked ones read first.
        const dim = answered && !isCorrect && !isWrongPick

        let borderColor = tokens.border
        let bgcolor = tokens.surface
        let color = tokens.fg
        if (isCorrect) {
          borderColor = tokens.success
          bgcolor = tokens.successSoft
          color = tokens.success
        } else if (isWrongPick) {
          borderColor = tokens.error
          bgcolor = tokens.errorPale
          color = tokens.error
        }

        return (
          <Box
            key={index}
            component="button"
            type="button"
            disabled={readOnly || disabled}
            aria-label={
              isCorrect ? `گزینه ${toFa(index + 1)}: ${option} — پاسخ درست`
              : isWrongPick ? `گزینه ${toFa(index + 1)}: ${option} — پاسخ تو، نادرست`
              : `گزینه ${toFa(index + 1)}: ${option}`
            }
            onClick={() => { if (!readOnly && !disabled) onAnswer(option) }}
            sx={{
              display: 'flex', alignItems: 'flex-start', gap: '9px',
              width: '100%', textAlign: 'start',
              px: '12px', py: '9px',
              border: `1px solid ${borderColor}`,
              borderRadius: '10px',
              bgcolor, color,
              font: 'inherit', fontSize: 12.5, lineHeight: 1.75,
              opacity: dim ? 0.5 : 1,
              cursor: readOnly || disabled ? 'default' : 'pointer',
              transition: 'border-color .15s ease, background-color .15s ease',
              '&:hover': readOnly || disabled ? undefined : {
                borderColor: tokens.accent, bgcolor: tokens.accentPale,
              },
              '&:focus-visible': { outline: `2px solid ${tokens.accent}`, outlineOffset: 2 },
            }}
          >
            <Box
              component="span"
              aria-hidden
              sx={{
                flex: 'none', width: 20, height: 20, mt: '2px',
                display: 'grid', placeItems: 'center',
                borderRadius: '6px', fontSize: 10.5, fontWeight: 800,
                border: `1px solid ${isCorrect || isWrongPick ? borderColor : tokens.border}`,
                bgcolor: isCorrect ? tokens.success
                  : isWrongPick ? tokens.error
                  : tokens.surfaceSunk,
                color: isCorrect || isWrongPick ? tokens.accentOn : tokens.muted,
              }}
            >
              {isCorrect ? '✓' : isWrongPick ? '✕' : toFa(index + 1)}
            </Box>
            <Box component="span" sx={{ minWidth: 0 }}>{option}</Box>
          </Box>
        )
      })}
    </Box>
  )
}
