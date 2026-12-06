import { useLayoutEffect, useRef, type ElementType } from 'react'
import { Box } from '@mui/material'
import type { SxProps, Theme } from '@mui/material/styles'
import ReactMarkdown from 'react-markdown'
import rehypeKatex from 'rehype-katex'
import remarkGfm from 'remark-gfm'
import remarkMath from 'remark-math'
import { repairLatexEscapes } from '../markdown/repairLatexEscapes'
import { remarkCitations } from '../markdown/remarkCitations'
import { remarkUnderline } from '../markdown/remarkUnderline'
// The stylesheet must come from the same KaTeX that rehype-katex renders with
// (it depends on katex ^0.16). 0.18 renamed `.sizing` to `.katex-sizing`, so a
// mismatched pair drops every sub/superscript and fraction size and the parts
// of a formula pile on top of each other. Bump both together.
import 'katex/dist/katex.min.css'
import { FONT_STACK } from '../../theme/theme'
import { tokens } from '../../theme/tokens'

export type MarkdownTextVariant = 'body' | 'compact' | 'heading' | 'inline'

export interface MarkdownTextProps {
  children: string
  variant?: MarkdownTextVariant
  color?: string
  component?: ElementType
  sx?: SxProps<Theme>
  /** Render the tutor's «[منبع N]» markers as small superscript numbers. */
  citations?: boolean
  /** Base direction. `auto` (default) follows the first strong letter, which
   *  flips Persian text LTR when it opens with a Latin symbol («$A = Z+N$
   *  (A: عدد جرمی)»); pass `rtl` when the text is known to be Persian. */
  dir?: 'auto' | 'rtl' | 'ltr'
}

// Block structure an `inline` render flattens away. A denylist rather than an
// allowlist, because KaTeX emits dozens of span/MathML/SVG elements and an
// allowlist that misses them unwraps each formula into three runs of raw text.
const BLOCK_ELEMENTS = [
  'p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'ul', 'ol', 'li', 'blockquote', 'pre',
  'table', 'thead', 'tbody', 'tr', 'th', 'td', 'hr', 'img', 'input', 'section',
]

// A display equation's size, and the smallest fraction of it a too-wide one
// may be shrunk to before it scrolls instead (below this it stops being legible).
const DISPLAY_FONT_EM = 1.15
const MIN_DISPLAY_SCALE = 0.72

const KATEX_OPTIONS = {
  // A malformed formula must never blank the answer: KaTeX renders the
  // offending source in red instead of throwing.
  throwOnError: false,
  errorColor: tokens.error,
  // The corpus is Persian chemistry/maths; \text{} inside a formula has
  // to accept Persian letters, which are outside KaTeX's default set.
  strict: false,
  // An in-line \frac is set at script size — on a phone n/V shrinks to two
  // unreadable specks. Full-size fractions cost line height but stay legible.
  // Only in text/display style: inside an exponent or a limit (a^{\frac{m}{n}})
  // a full-size fraction would balloon, so script styles keep the stock size.
  macros: {
    '\\frac': '\\mathchoice{\\dfrac{#1}{#2}}{\\dfrac{#1}{#2}}{\\genfrac{}{}{}{}{#1}{#2}}{\\genfrac{}{}{}{}{#1}{#2}}',
  },
}

/**
 * The model writes a standalone equation as `$$…$$` on one line (that is what
 * ai/config/prompts.yaml asks for), but remark-math only treats `$$` as display
 * math when the fences sit on their own lines — otherwise it is in-line math,
 * neither centered nor scrollable, and too tall for the line it lands in.
 * Moves the fences of any line that is nothing but one `$$…$$` onto lines of
 * their own. Code fences are left untouched.
 */
function normalizeDisplayMath(markdown: string): string {
  let inCode = false
  return markdown
    .split('\n')
    .map((line) => {
      if (/^\s*(```|~~~)/.test(line)) inCode = !inCode
      if (inCode) return line
      const m = /^\s*\$\$(?!\$)(.+?)\$\$\s*$/.exec(line)
      return m && !m[1].includes('$$') ? `\n$$\n${m[1].trim()}\n$$\n` : line
    })
    .join('\n')
}

/**
 * Safe rendering boundary for student-visible text produced by an LLM.
 * ReactMarkdown does not execute raw HTML unless rehype-raw is explicitly
 * enabled, so model output can use Markdown without becoming injectable HTML.
 */
export function MarkdownText({
  children,
  variant = 'body',
  color = tokens.fg,
  component,
  sx,
  citations = false,
  dir = 'auto',
}: MarkdownTextProps) {
  const inline = variant === 'inline'
  const compact = variant === 'compact'
  const heading = variant === 'heading'
  const rootRef = useRef<HTMLElement>(null)

  // Shrink a display equation that is wider than the bubble so it fits a
  // phone screen whole; only past MIN_DISPLAY_SCALE does it fall back to
  // sideways scrolling. KaTeX sizes everything in em, so font-size scales the
  // whole formula proportionally.
  useLayoutEffect(() => {
    const root = rootRef.current
    if (!root || inline) return
    // Only a width change can change what fits; skipping height changes keeps
    // a streaming Tutor reply from forcing a layout pass per chunk.
    let lastWidth = -1
    const fit = () => {
      if (root.clientWidth === lastWidth) return
      lastWidth = root.clientWidth
      for (const block of root.querySelectorAll<HTMLElement>('.katex-display')) {
        const math = block.firstElementChild as HTMLElement | null
        if (!math) continue
        math.style.fontSize = ''
        const style = getComputedStyle(block)
        const pad = parseFloat(style.paddingLeft) + parseFloat(style.paddingRight)
        const room = block.clientWidth - pad
        const needed = math.scrollWidth
        if (needed > room && needed > 0) {
          const scale = Math.max(MIN_DISPLAY_SCALE, (room / needed) * 0.98)
          math.style.fontSize = `${scale * DISPLAY_FONT_EM}em`
        }
      }
    }
    fit()
    // Widths change once the KaTeX webfonts land and when the phone rotates.
    void document.fonts?.ready.then(() => {
      lastWidth = -1
      fit()
    })
    const observer = new ResizeObserver(fit)
    observer.observe(root)
    return () => observer.disconnect()
  }, [children, inline])

  return (
    <Box
      ref={rootRef}
      component={component ?? (inline ? 'span' : 'div')}
      dir={dir}
      sx={[
        {
          color,
          fontSize: heading ? 17 : compact ? 12.5 : 13.5,
          fontWeight: heading ? 800 : 'inherit',
          lineHeight: heading ? 1.7 : compact ? 1.8 : 2,
          overflowWrap: 'anywhere',
          '& > :first-of-type': { mt: 0 },
          '& > :last-child': { mb: 0 },
          '& p': { m: inline ? 0 : '0 0 0.7em', display: inline ? 'inline' : 'block' },
          '& h1, & h2, & h3, & h4, & h5, & h6': {
            m: inline ? 0 : '0.8em 0 0.35em',
            display: inline ? 'inline' : 'block',
            fontSize: heading ? 'inherit' : '1.08em',
            fontWeight: 800,
            lineHeight: 1.7,
          },
          '& ul, & ol': {
            m: inline ? 0 : '0.45em 0',
            paddingInlineStart: inline ? 0 : '1.5em',
          },
          '& li': { mb: inline ? 0 : '0.2em' },
          '& blockquote': {
            m: inline ? 0 : '0.7em 0',
            paddingInlineStart: inline ? 0 : '0.85em',
            borderInlineStart: inline ? 'none' : `3px solid ${tokens.border}`,
            color: tokens.navySoft,
          },
          '& code': {
            px: '0.3em',
            py: '0.08em',
            borderRadius: '5px',
            backgroundColor: tokens.aquaPale,
            fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace',
            unicodeBidi: 'isolate',
          },
          '& pre': {
            m: inline ? 0 : '0.7em 0',
            p: inline ? 0 : '10px 12px',
            overflowX: 'auto',
            borderRadius: '10px',
            backgroundColor: tokens.aquaPale,
            textAlign: 'start',
            '& code': { p: 0, backgroundColor: 'transparent' },
          },
          // KaTeX lays out left-to-right. Inside an RTL bubble the surrounding
          // bidi context would otherwise reorder a formula's parts, so each one
          // is isolated as its own LTR island — the same treatment `code` and
          // `pre` already get below.
          // `white-space: nowrap` keeps a formula whole: without it $H_2O$ wraps
          // between the H and the subscript, which reads as two broken tokens.
          // `@noflip` is load-bearing: the app's Emotion cache runs
          // stylis-plugin-rtl, which otherwise rewrites `ltr` to `rtl` and
          // mirrors every formula — subscripts, fractions and roots collide.
          '& .katex': {
            direction: 'ltr /* @noflip */',
            unicodeBidi: 'isolate',
            fontSize: '1.1em',
            whiteSpace: 'nowrap',
            // A hair of air so a formula doesn't sit glued to the Persian
            // words around it.
            marginInline: '0.12em',
          },
          // A $$…$$ equation is a block of its own: centered on a soft panel
          // so it reads as separate from the prose, and scrollable on a narrow
          // phone rather than overflowing the bubble.
          '& .katex-display': {
            direction: 'ltr /* @noflip */',
            unicodeBidi: 'isolate',
            display: 'block',
            m: inline ? 0 : '0.9em 0',
            px: inline ? 0 : '12px',
            py: inline ? 0 : '10px',
            borderRadius: '12px',
            // A tint of the text colour, not a fixed token: MarkdownText also
            // renders white-on-accent (the lesson's final answer), where a pale
            // panel would swallow the white formula. Browsers without
            // color-mix() drop the rule and show no panel.
            backgroundColor: inline ? 'transparent' : 'color-mix(in srgb, currentColor 6%, transparent)',
            textAlign: 'center',
            overflowX: 'auto',
            overflowY: 'hidden',
            '& > .katex': { whiteSpace: 'nowrap', fontSize: `${DISPLAY_FONT_EM}em`, m: 0 },
          },
          // Persian text inside \text{} must not fall back to a Latin face.
          // Named explicitly: `inherit` would resolve to `.katex`'s own
          // KaTeX_Main/Times stack, not the bubble's Vazirmatn.
          '& .katex .mord.text, & .katex .text': { fontFamily: FONT_STACK },
          '& a': { color: tokens.accent, textDecorationThickness: '1px' },
          // A source marker: a small raised number, tappable where the page
          // wires it (the tutor opens that answer's sources).
          '& sup.ta-cite': {
            fontSize: '0.68em',
            fontWeight: 700,
            color: tokens.accent,
            px: '2px',
            cursor: 'pointer',
            lineHeight: 0,
          },
          '& table': {
            width: '100%',
            my: inline ? 0 : '0.7em',
            borderCollapse: 'collapse',
            fontSize: '0.92em',
          },
          '& th, & td': { p: '6px 8px', border: `1px solid ${tokens.border}`, textAlign: 'start' },
          '& hr': { my: inline ? 0 : '0.8em', border: 0, borderTop: `1px solid ${tokens.border}` },
        },
        ...(Array.isArray(sx) ? sx : sx ? [sx] : []),
      ]}
    >
      <ReactMarkdown
        remarkPlugins={citations ? [remarkGfm, remarkMath, remarkUnderline, remarkCitations] : [remarkGfm, remarkMath, remarkUnderline]}
        rehypePlugins={[[rehypeKatex, KATEX_OPTIONS]]}
        disallowedElements={inline ? BLOCK_ELEMENTS : undefined}
        unwrapDisallowed={inline}
        components={{
          a: ({ children: linkChildren, ...props }) => (
            <a {...props} target="_blank" rel="noreferrer">
              {linkChildren}
            </a>
          ),
          code: ({ children: codeChildren, ...props }) => <code {...props} dir="ltr">{codeChildren}</code>,
          pre: ({ children: preChildren, ...props }) => <pre {...props} dir="ltr">{preChildren}</pre>,
          // Textbook figures: the caption rides as the Markdown alt (the backend
          // builds it), so render it visibly and cap the crop to the bubble —
          // a page crop at its intrinsic width overflows a phone.
          img: ({ src, alt }) => {
            const caption = (alt ?? '').trim()
            return (
              <Box component="figure" sx={{ m: '0.9em 0', p: 0 }}>
                <Box
                  component="img"
                  src={src}
                  alt={caption}
                  loading="lazy"
                  decoding="async"
                  sx={{
                    display: 'block',
                    maxWidth: '100%',
                    height: 'auto',
                    mx: 'auto',
                    borderRadius: '12px',
                    border: `1px solid ${tokens.border}`,
                    backgroundColor: '#fff',
                  }}
                />
                {caption ? (
                  <Box
                    component="figcaption"
                    sx={{ mt: '6px', fontSize: '0.85em', lineHeight: 1.7,
                          color: tokens.navySoft, textAlign: 'center' }}
                  >
                    {caption}
                  </Box>
                ) : null}
              </Box>
            )
          },
        }}
      >
        {inline ? repairLatexEscapes(children) : normalizeDisplayMath(repairLatexEscapes(children))}
      </ReactMarkdown>
    </Box>
  )
}
