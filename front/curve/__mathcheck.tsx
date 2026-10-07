import { createRoot } from 'react-dom/client'
import { CacheProvider } from '@emotion/react'
import '@fontsource-variable/vazirmatn'
import './src/index.css'
import { rtlCache } from './src/theme/rtlCache'
import { ThemeProvider, CssBaseline } from '@mui/material'
import { theme } from './src/theme/theme'
import { ThemeVars } from './src/theme/ThemeVars'
import { MarkdownText } from './src/shared/components/MarkdownText'

const md = String.raw`غلظت مولار برابر است با $C = \frac{n}{V}$ و فرمول آب $H_2O$ است.

اگر $x^2 + y^2 = r^2$ و $\sqrt{a+b}$ باشد آنگاه:

$$\Delta H = \sum n_p H_p - \sum n_r H_r \quad \text{(گرمای واکنش)}$$

ثابت تعادل این واکنش:

$$2H_2 + O_2 \rightleftharpoons 2H_2O \qquad K_c = \frac{[H_2O]^2}{[H_2]^2[O_2]}$$

$$x = \frac{-b \pm \sqrt{b^2-4ac}}{2a}$$
`
const powers = String.raw`توان کسری: $a^{\frac{m}{n}}$ و $x^{-\frac{1}{2}}$ و $e^{\frac{-E_a}{RT}}$ و حد $\lim_{x\to\frac{\pi}{2}} f(x)$`
const option = String.raw`$K_c = \frac{[NO_2]^2}{[N_2O_4]}$ و واحد آن $mol \cdot L^{-1}$`

const card = { background: '#fff', border: '1px solid #e3e7e6', borderRadius: 16, padding: 16 } as const
const h = (bg: string) => ({ margin: '0 0 12px', fontSize: 15, padding: '4px 10px', borderRadius: 8, background: bg, display: 'inline-block' })

createRoot(document.getElementById('root')!).render(
  <CacheProvider value={rtlCache}>
   <ThemeProvider theme={theme}><CssBaseline /><ThemeVars />
    <div style={{ padding: 16, display: 'flex', flexDirection: 'column', gap: 16, maxWidth: 480, margin: '0 auto' }}>
      <div style={card}>
        <h3 style={h('#dcf3e6')}>بعد — متن درس / پاسخ همدرس</h3>
        <MarkdownText>{md}</MarkdownText>
        <MarkdownText>{powers}</MarkdownText>
      </div>
      <div style={card}>
        <h3 style={h('#dcf3e6')}>بعد — گزینهٔ آزمون (variant=inline)</h3>
        <div style={{ border: '1px solid #cfdcd8', borderRadius: 12, padding: '10px 14px' }}>
          <MarkdownText component="span" variant="inline" color="inherit" sx={{ fontSize: 15 }}>{option}</MarkdownText>
        </div>
      </div>
      <div style={card}>
        <h3 style={h('#dcf3e6')}>گزینهٔ انتخاب‌شده + پاسخ نهایی</h3>
        <div style={{ border: '1.5px solid #4D8678', borderRadius: 12, padding: '8px 12px', background: '#eef4f2', marginBottom: 12 }}>
          <MarkdownText variant="compact" color="inherit" sx={{ fontSize: 14 }}>{String.raw`$$v = \frac{\Delta x}{\Delta t} = \frac{120\,m}{8\,s} = 15\,\frac{m}{s}$$`}</MarkdownText>
        </div>
        <div style={{ padding: '12px 16px', background: '#4D8678', borderRadius: 12 }}>
          <MarkdownText color="#FFFFFF" sx={{ fontSize: 15, fontWeight: 700 }}>{String.raw`پاسخ: $$K_c = \frac{(0.2)^2}{(0.1)^2(0.05)} = 80$$`}</MarkdownText>
        </div>
        <div style={{ padding: '12px 16px', background: '#4D8678', borderRadius: 12, marginTop: 12 }}>
          <MarkdownText component="span" variant="inline" color="#FFFFFF" sx={{ fontSize: 14, fontWeight: 800, lineHeight: 1.45 }}>{String.raw`درس ۳: سرعت متوسط $\bar v = \frac{\Delta x}{\Delta t}$`}</MarkdownText>
        </div>
      </div>
    </div>
   </ThemeProvider>
  </CacheProvider>,
)
