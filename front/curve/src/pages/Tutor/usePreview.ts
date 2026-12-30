import { useEffect, useState } from 'react'

export function usePreview(file?: File) {
  const [preview, setPreview] = useState<string>()
  useEffect(() => {
    if (!file) {
      setPreview(undefined)
      return
    }
    const url = URL.createObjectURL(file)
    setPreview(url)
    return () => URL.revokeObjectURL(url)
  }, [file])
  return file ? preview : undefined
}
