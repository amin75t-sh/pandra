import { Drawer } from '@mui/material'
import { X } from 'lucide-react'
import { sheetPaper } from '../../../shared/entry/sheetPaper'
import s from '../../../shared/entry/Sheet.module.css'
import type { useTurn } from '../turnController'

export function TurnPrompt({ turn }: { turn: ReturnType<typeof useTurn> }) {
  if (turn.unresolved)
    return (
      <button className={s.primary} type="button" disabled={turn.busy} onClick={turn.check}>
        {turn.busy ? 'دارم بررسی می‌کنم…' : 'بررسی وضعیت پیام قبلی'}
      </button>
    )
  const wait = turn.waiting
  if (!wait) return null
  return (
    <Drawer
      anchor="bottom"
      open
      onClose={turn.cancel}
      slotProps={{ paper: { sx: sheetPaper, role: 'dialog', 'aria-labelledby': 'turn-title' } }}
    >
      <div className={s.sheet}>
        <div className={s.handle} />
        <header>
          <h2 id="turn-title">
            {wait.status === 'mismatch' ? 'درس رو عوض کنیم؟' : 'این سؤال برای کدوم درسه؟'}
          </h2>
          <button type="button" disabled={turn.busy} onClick={turn.cancel} aria-label="بستن">
            <X />
          </button>
        </header>
        {wait.current && (
          <div>این سؤال به درس «{wait.current}» نمی‌خوره. با انتخاب درس، همین گفت‌وگو رو ادامه می‌دیم.</div>
        )}
        <div className={s.grades}>
          {wait.choices.map((name) => (
            <button key={name} disabled={turn.busy} onClick={() => void turn.choose(name)}>
              {name}
            </button>
          ))}
        </div>
        <button className={s.link} disabled={turn.busy} onClick={turn.cancel}>
          برگشت به سؤال
        </button>
      </div>
    </Drawer>
  )
}
