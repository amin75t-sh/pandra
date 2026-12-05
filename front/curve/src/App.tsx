import { useEffect } from 'react'
import { RouterProvider } from 'react-router-dom'
import { AppProviders } from './app/providers'
import { router } from './app/router'
import { consumeWinbackParam } from './shared/api/accountApi'

export function App() {
  useEffect(() => {
    consumeWinbackParam()
  }, [])

  return (
    <AppProviders>
      <RouterProvider router={router} />
    </AppProviders>
  )
}

export default App
