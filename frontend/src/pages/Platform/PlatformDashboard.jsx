import { useState } from 'react'
import { Activity } from 'lucide-react'
import Button from '@/components/Button/Button'
import { Alert, Badge, Card, Loading, PageHeader, Progress, STATUS_TONE, StatTile, Table, formatDate, formatNumber, useAsync } from '@/components/ui/ui'
import { api } from '@/services/api'
import './Platform.css'

// Plain-language meaning of each scoring area, in the order candidates experience them.
const RUBRIC = [
  {
    key: 'prompt_quality',
    code: 'PQ',
    name: 'Prompt Quality',
    desc: 'AI-scored clarity, input/output constraints, edge cases and conciseness of the candidate’s prompts.',
  },
  {
    key: 'prompt_improvement',
    code: 'PI',
    name: 'Prompt Improvement',
    desc: 'Improvement in public-test results after follow-up prompts, targeted refinements and how quickly all public tests pass.',
  },
  {
    key: 'test_cases',
    code: 'TC',
    name: 'Test Cases',
    desc: 'How many of the visible and hidden tests their final code passes.',
  },
  {
    key: 'debug_test_cases',
    code: 'DT',
    name: 'Debug Test Cases',
    desc: 'Debug tests passed, time to fix the planted bug and size of the code change. The debug round is completed without coding AI.',
  },
]

function RubricExplainer({ rubric }) {
  const total = RUBRIC.reduce((sum, r) => sum + (rubric?.[r.key] ?? 0), 0) || 100
  return (
    <div className="rubric">
      <div className="rubric__head">
        <span className="rubric__title">Default scoring rubric</span>
        <span className="subtle">out of {total}</span>
      </div>
      <p className="rubric__intro">Every candidate is scored out of {total} points, split across these four areas. Points show how much each one counts.</p>
      <Table
        rowKey={(r) => r.key}
        rows={RUBRIC}
        columns={[
          { key: 'code', label: 'Code', width: 60, render: (r) => <abbr title={r.name}>{r.code}</abbr> },
          { key: 'name', label: 'Full name', width: 140, render: (r) => <strong>{r.name}</strong> },
          { key: 'points', label: 'Max points', width: 90, align: 'right', render: (r) => <span className="rubric__pts">{rubric?.[r.key] ?? 0}</span> },
          { key: 'desc', label: 'What it measures', render: (r) => <span className="rubric__desc">{r.desc}</span> },
        ]}
      />
    </div>
  )
}

function PlatformDashboard() {
  const analytics = useAsync(() => api.get('/platform/analytics'))
  const conn = useAsync(() => api.get('/platform/ai-connection'))
  const [testing, setTesting] = useState(false)
  const [msg, setMsg] = useState(null)

  async function testConnection() {
    setTesting(true)
    setMsg(null)
    try {
      const r = await api.post('/platform/ai-connection/test')
      conn.setData(r)
      setMsg({ tone: r.status === 'OK' ? 'success' : 'danger', text: r.status === 'OK' ? `Connection OK via ${r.last_test_result?.provider} in ${r.last_test_result?.latency_ms} ms.` : `Connection failed: ${r.last_test_result?.error}` })
    } catch (e) {
      setMsg({ tone: 'danger', text: e.detail })
    } finally {
      setTesting(false)
    }
  }

  const a = analytics.data
  const c = conn.data
  return (
    <>
      <PageHeader eyebrow="Hexaware · Platform" title="Platform overview" lead="Cross-tenant usage, AI cost and the single AI deployment every call goes through." />
      {analytics.error && <Alert tone="danger">{analytics.error.detail}</Alert>}
      {a && (
        <div className="stat-grid" style={{ marginBottom: 'var(--space-4)' }}>
          <StatTile label="Organizations" value={a.organizations} />
          <StatTile label="Active assessments" value={a.active_assessments} />
          <StatTile label="Tokens this month" value={formatNumber(a.tokens_month)} />
          <StatTile label="AI cost this month" value={`$${a.cost_month_usd.toFixed(4)}`} tone="warning" />
        </div>
      )}
      <div className="grid-2 dash-grid">
        <Card
          title="AI connection"
          actions={
            <Button size="sm" variant="secondary" onClick={testConnection} disabled={testing}>
              <Activity strokeWidth={1.5} /> {testing ? 'Testing…' : 'Test connection'}
            </Button>
          }
        >
          {msg && (
            <Alert tone={msg.tone} onClose={() => setMsg(null)}>
              {msg.text}
            </Alert>
          )}
          {conn.loading && <Loading />}
          {c && (
            <dl className="kv">
              <dt>Provider</dt>
              <dd>
                {c.configured ? 'Azure AI Foundry' : 'Mock (no key configured)'} <Badge tone={c.configured ? 'success' : 'warning'}>{c.configured ? 'configured' : 'fallback'}</Badge>
              </dd>
              <dt>Deployment</dt>
              <dd className="mono">{c.deployment}</dd>
              <dt>Endpoint</dt>
              <dd className="mono">{c.endpoint_masked || '—'}</dd>
              <dt>API mode</dt>
              <dd>{c.api_mode}</dd>
              <dt>Status</dt>
              <dd>
                <Badge tone={STATUS_TONE[c.status] ?? 'neutral'}>{c.status}</Badge> <span className="subtle">{c.last_tested_at ? `tested ${formatDate(c.last_tested_at)}` : 'never tested'}</span>
              </dd>
            </dl>
          )}
        </Card>
        <Card title="Platform policy (caps every organization)">
          {a && (
            <dl className="kv">
              <dt>Max tokens / session</dt>
              <dd>{formatNumber(a.policy.max_tokens_per_session)}</dd>
              <dt>Max output / request</dt>
              <dd>{formatNumber(a.policy.max_output_tokens_per_request)} tokens</dd>
            </dl>
          )}
          {a && <RubricExplainer rubric={a.policy.default_rubric} />}
        </Card>
      </div>
      <Card title="Usage by organization" className="mt">
        {analytics.loading && <Loading />}
        {a && (
          <Table
            rowKey={(r) => r.org_id}
            rows={a.by_org}
            columns={[
              { key: 'name', label: 'Organization', render: (r) => <strong>{r.name}</strong> },
              { key: 'ai_mode', label: 'AI mode', render: (r) => <Badge tone={STATUS_TONE[r.ai_mode]}>{r.ai_mode === 'MANAGED' ? 'Hexaware managed' : 'Bring your own model'}</Badge> },
              { key: 'status', label: 'Status', render: (r) => <Badge tone={STATUS_TONE[r.status]}>{r.status}</Badge> },
              { key: 'tokens', label: 'Tokens (month)', align: 'right', render: (r) => (r.ai_mode === 'MANAGED' ? formatNumber(r.managed_tokens ?? r.tokens) : <span className="subtle">org analytics only</span>) },
              { key: 'cost_usd', label: 'AI cost', align: 'right', render: (r) => (r.ai_mode === 'MANAGED' ? `$${r.cost_usd.toFixed(4)} billable` : <span className="subtle">customer-paid</span>) },
              { key: 'quota', label: 'Quota used', width: 200, render: (r) => (r.ai_mode === 'MANAGED' ? <div className="row"><Progress value={r.quota_used_pct} tone={r.quota_used_pct > 85 ? 'danger' : r.quota_used_pct > 60 ? 'warning' : 'accent'} /><span className="subtle">{r.quota_used_pct}%</span></div> : <span className="subtle">n/a</span>) },
              { key: 'candidates', label: 'Candidates', align: 'right' },
              { key: 'assessments', label: 'Assessments', align: 'right' },
              { key: 'avg_score', label: 'Avg score', align: 'right', render: (r) => (r.avg_score == null ? '—' : r.avg_score) },
            ]}
          />
        )}
      </Card>
    </>
  )
}

export default PlatformDashboard
