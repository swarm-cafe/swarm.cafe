import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './look'
import { App } from './app/App'

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)
