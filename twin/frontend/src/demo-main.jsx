// Entry of the offline demo build (one HTML file, no server): recorded data, hash routes, a small demo banner.
import './demo'
import React from 'react'
import { createRoot } from 'react-dom/client'
import { HashRouter } from 'react-router-dom'
import App from './App'
import './styles.css'
import { applyTheme } from './theme'

applyTheme()

function DemoBanner() {
  const [note, setNote] = React.useState(false)
  React.useEffect(() => {
    const h = () => { setNote(true); setTimeout(() => setNote(false), 4000) }
    window.addEventListener('pdt-demo-note', h); return () => window.removeEventListener('pdt-demo-note', h)
  }, [])
  return <div className="demo-banner" role="status">
    <b>Demo</b> · recorded data, works without a server{note ? ' · this action is not saved in the demo' : ''}
  </div>
}

createRoot(document.getElementById('root')).render(
  <HashRouter><App /><DemoBanner /></HashRouter>,
)
