/** Resolve the answer key emitted by both current and legacy lesson generators. */
export function resolveQuickCheckCorrectIndex(
  data: Record<string, unknown>,
  options: string[],
): number {
  const numericIndex = data.correct_index
  if (
    typeof numericIndex === 'number'
    && Number.isInteger(numericIndex)
    && numericIndex >= 0
    && numericIndex < options.length
  ) {
    return numericIndex
  }

  return resolveLegacyAnswer(
    options,
    data.correct_option ?? data.correct_answer ?? data.answer,
  )
}

function resolveLegacyAnswer(options: string[], answer: unknown): number {
  if (typeof answer === 'number' && Number.isInteger(answer) && answer >= 0 && answer < options.length) {
    return answer
  }
  if (typeof answer !== 'string') return -1

  const correct = answer.trim()
  const marker = correct.replace(/[^A-Za-z0-9آ-ی]/g, '').charAt(0).toUpperCase()
  if (marker) {
    const byMarker = options.findIndex((option) => {
      const match = option.trim().match(/^([A-Za-zآ-ی0-9])\s*[).:\-–]/)
      return match ? match[1].toUpperCase() === marker : false
    })
    if (byMarker >= 0) return byMarker
  }

  if (correct) {
    const exact = options.findIndex((option) => option.trim() === correct)
    if (exact >= 0) return exact
    const containing = options.findIndex((option) => option.includes(correct))
    if (containing >= 0) return containing
  }
  return -1
}
