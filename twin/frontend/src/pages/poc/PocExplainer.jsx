import React from 'react'
import { auth } from '../../api'
import { PageHead } from '../../components/ui'

export default function PocExplainer() {
  const src = `/api/poc/explainer.html?token=${encodeURIComponent(auth.token || '')}`
  return (
    <div className="page">
      <PageHead title="POC Explainer" tag="POC" actions={<button onClick={() => window.open(src, '_blank')}>Open in a new tab</button>} />
      <iframe title="POC Explainer" className="doc-frame" src={src} />
    </div>
  )
}
