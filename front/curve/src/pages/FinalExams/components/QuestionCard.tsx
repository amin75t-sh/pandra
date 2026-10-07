import { useState } from 'react'
import { Box, Button, Typography } from '@mui/material'
import { ApiError } from '../../../shared/api/client'
import { reportQuestion, type AttemptQuestion, type ReportReason } from '../../../shared/api/finalExamApi'
import { formatScore, refLabel } from '../../../shared/api/finalExamMappers'
import { MarkdownText } from '../../../shared/components/MarkdownText'
import { tokens, radii } from '../../../theme/tokens'
import { toFa } from '../../../utils/faDigits'
import { AuthedImage } from './AuthedImage'
import { ReportSheet } from './ReportSheet'
import { ScorePicker } from './ScorePicker'

export function QuestionCard({ attemptId, question: q, canReveal, busy, onReveal, onScore }: {
  attemptId: string
  question: AttemptQuestion
  canReveal: boolean
  busy: boolean
  onReveal: () => void
  onScore: (score: number) => void
}) {
  const [reporting, setReporting] = useState(false)
  const [sent, setSent] = useState(false)
  const [sending, setSending] = useState(false)
  const [reportError, setReportError] = useState<string | null>(null)

  if (q.underReview) {
    return (
      <Box component="article" className="ta-card"
        sx={{ minWidth: 0, p: '14px', mb: '12px', backgroundColor: tokens.surface, border: `1px solid ${tokens.border}`, borderRadius: `${radii.md}px` }}>
        <Typography component="h2" sx={{ m: 0, fontSize: 14, fontWeight: 800, color: tokens.fg }}>سؤال {toFa(q.label)}</Typography>
        <Typography sx={{ fontSize: 13, color: tokens.muted, mt: '6px' }}>این سؤال به خاطر گزارش اشتباه در حال بررسی است.</Typography>
      </Box>
    )
  }

  return (
    <Box component="article" className="ta-card"
      sx={{ minWidth: 0, p: '14px', mb: '12px', backgroundColor: tokens.surface, border: `1px solid ${tokens.border}`, borderRadius: `${radii.md}px` }}>
      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: '8px' }}>
        <Typography component="h2" sx={{ m: 0, fontSize: 14, fontWeight: 800, color: tokens.fg }}>
          سؤال {toFa(q.label)}
        </Typography>
        <Typography sx={{ fontSize: 12, color: tokens.muted }}>بارم {toFa(formatScore(q.maxScore))}</Typography>
      </Box>

      <Box sx={{ overflowX: 'auto', maxWidth: '100%' }}><MarkdownText>{q.bodyMd}</MarkdownText></Box>
      {q.figures.map((f, i) => (
        <Box key={f} sx={{ mt: '8px' }}><AuthedImage path={f} alt={`شکل ${toFa(i + 1)} سؤال ${toFa(q.label)}`} /></Box>
      ))}

      {!q.revealed && (
        <Button fullWidth variant="outlined" disabled={!canReveal || busy} onClick={onReveal} sx={{ mt: '12px' }}>
          {canReveal ? 'نمایش جواب' : 'جواب‌ها بعد از پایان امتحان باز می‌شوند'}
        </Button>
      )}

      {q.revealed && q.answer && (
        <Box sx={{ mt: '12px', display: 'grid', gridTemplateColumns: 'minmax(0, 1fr)', gap: '10px' }}>
          <Box sx={{ minWidth: 0, p: '10px 12px', borderRadius: '10px', backgroundColor: tokens.accentPale }}>
            <Typography sx={{ fontSize: 12, fontWeight: 800, color: tokens.accentStrong, mb: '4px' }}>پاسخ رسمی (راهنمای تصحیح)</Typography>
            <Box sx={{ overflowX: 'auto', maxWidth: '100%' }}><MarkdownText variant="compact">{q.answer.officialAnswerMd}</MarkdownText></Box>
          </Box>
          {q.answer.explanationMd && (
            <Box sx={{ minWidth: 0, p: '10px 12px', borderRadius: '10px', backgroundColor: tokens.surfaceSunk }}>
              <Typography sx={{ fontSize: 12, fontWeight: 800, color: tokens.fg, mb: '4px' }}>توضیح قدم‌به‌قدم</Typography>
              <Box sx={{ overflowX: 'auto', maxWidth: '100%' }}><MarkdownText variant="compact">{q.answer.explanationMd}</MarkdownText></Box>
            </Box>
          )}
          {q.answer.textbookRefs.length > 0 && (
            <Typography sx={{ fontSize: 12, color: tokens.muted }}>
              کتاب درسی: {q.answer.textbookRefs.map(refLabel).join(' · ')}
            </Typography>
          )}
          <ScorePicker max={q.maxScore} value={q.selfScore} disabled={busy} onPick={onScore} />
        </Box>
      )}

      <Button size="small" variant="text" disabled={sent} onClick={() => { setReportError(null); setReporting(true) }}
        sx={{ mt: '6px', color: tokens.muted, fontSize: 12 }}>
        {sent ? 'گزارش ثبت شد؛ ممنون' : 'گزارش اشتباه'}
      </Button>
      <ReportSheet open={reporting} busy={sending} error={reportError} onClose={() => setReporting(false)}
        onSubmit={async (reason: ReportReason, note: string) => {
          setSending(true); setReportError(null)
          try { await reportQuestion(attemptId, q.id, reason, note); setSent(true); setReporting(false) }
          catch (e) {
            // 401/402 are handled globally (login / upgrade sheet); anything else is shown in the sheet.
            if (!(e instanceof ApiError && (e.status === 401 || e.status === 402))) {
              const persian = e instanceof ApiError && e.status !== 400 && /[\u0600-\u06FF]/.test(e.message)
              setReportError(persian ? (e as ApiError).message : 'ارسال گزارش ناموفق بود. دوباره تلاش کن.')
            }
          }
          finally { setSending(false) }
        }} />
    </Box>
  )
}
