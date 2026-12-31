import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './look'
import { serverSource } from './review/api'
import { ReviewPage } from './review/ReviewPage'

createRoot(document.getElementById('root')!).render(<StrictMode><ReviewPage source={serverSource()} /></StrictMode>)
