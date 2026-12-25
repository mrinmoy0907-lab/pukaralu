import React, { useState } from 'react'
import { auth } from '../../api'
import { PageHead, Tabs } from '../../components/ui'

const DOCS = [{ id: 'journey', label: 'Click by click – baseline day, ghat flood, shuttle incident' }, { id: 'frs', label: 'FRS & department journeys' }]

export default function PocJourney() {
  const [doc, setDoc] = useState('journey')
  const src = `/api/poc/doc/${doc}.html?token=${encodeURIComponent(auth.token || '')}`
  return (
    <div className="page">
      <PageHead title="User Journeys" tag="POC" actions={<button onClick={() => window.open(src, '_blank')}>Open in a new tab</button>} />
      <Tabs value={doc} onChange={setDoc} tabs={DOCS} />
      <iframe key={doc} title="User journeys" className="doc-frame" src={src} />
    </div>
  )
}
