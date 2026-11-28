import { Link } from 'react-router'
import Button from '@/components/Button/Button'
import { Alert, Badge, Card, Loading, PageHeader, Progress, STATUS_TONE, StatTile, Table, formatDate, formatNumber, useAsync } from '@/components/ui/ui'
import { useAuth } from '@/hooks/useAuth'
import { api } from '@/services/api'
import './Org.css'

function OrgDashboard() {
  const { user } = useAuth()
  const analytics = useAsync(() => api.get('/org/analytics'))
  const limits = useAsync(() => api.get('/org/limits'))
  const assessments = useAsync(() => api.get('/org/assessments'))
  const admins = useAsync(() => api.get('/org/admins'))
  const a = analytics.data
  const l = limits.data
  const quotaPct = l && l.monthly_token_quota ? Math.round((100 * l.tokens_used_month) / l.monthly_token_quota) : 0
  const adminNames = (admins.data || []).map((x) => x.name).filter(Boolean)

  return (
    <>
      <PageHeader
        eyebrow={user?.org_name}
        title={`Welcome, ${user?.name?.split(' ')[0]}`}
        lead={
          adminNames.length
            ? `Organisation admins: ${adminNames.join(', ')}. Shared dashboard — each person signs in with their own password.`
            : 'Schedule AI-assisted coding drives, invite candidates and review explainable scorecards.'
        }
        actions={
          <>
            <Button variant="secondary" to="/org/analytics">AI analytics</Button>
            <Button to="/org/assessments">New assessment</Button>
          </>
        }
      />
      {analytics.error && <Alert tone="danger">{analytics.error.detail}</Alert>}
      {a && (
        <div className="stat-grid" style={{ marginBottom: 'var(--space-4)' }}>
          <StatTile label="Assessments" value={a.assessments} />
          <StatTile label="Candidates invited" value={a.candidates_invited} />
          <StatTile label="Submitted" value={a.sessions_submitted} />
          <StatTile label="Average score" value={a.avg_score ?? '—'} tone="success" />
        </div>
      )}
      <Card title="Your plan limits">
        {limits.loading && <Loading />}
        {l && (
          <>
            <dl className="kv">
              <dt>AI mode</dt>
              <dd>
                <Badge tone={STATUS_TONE[l.ai_mode]}>{l.ai_mode === 'MANAGED' ? 'Hexaware managed AI' : 'Bring your own model'}</Badge>
              </dd>
              <dt>Max tokens / candidate</dt>
              <dd>{formatNumber(l.max_tokens_per_session)}</dd>
            </dl>
            {l.ai_mode === 'MANAGED' && (
              <div style={{ marginTop: 'var(--space-3)' }}>
                <div className="row" style={{ justifyContent: 'space-between' }}>
                  <span className="field__label">Monthly token quota</span>
                  <span className="subtle">
                    {formatNumber(l.tokens_used_month)} / {formatNumber(l.monthly_token_quota)} ({quotaPct}%)
                  </span>
                </div>
                <Progress value={quotaPct} tone={quotaPct > 85 ? 'danger' : quotaPct > 60 ? 'warning' : 'accent'} />
                <p className="subtle" style={{ marginTop: 8 }}>
                  See <Link to="/org/analytics">AI analytics</Link> for candidate and admin usage detail.
                </p>
              </div>
            )}
            {l.ai_mode === 'BYOM' && (
              <div style={{ marginTop: 'var(--space-3)' }}>
                {!l.byom_configured ? (
                  <Alert tone="warning">
                    Configure your Azure AI model under <Link to="/org/ai-settings">AI settings</Link> before inviting candidates.
                  </Alert>
                ) : (
                  <p className="subtle" style={{ margin: 0 }}>
                    Your organisation uses its own AI model. Manage keys in <Link to="/org/ai-settings">AI settings</Link>
                    {' '}· usage in <Link to="/org/analytics">AI analytics</Link>.
                  </p>
                )}
              </div>
            )}
          </>
        )}
      </Card>
      <Card title="Assessments" className="mt" actions={<Link to="/org/assessments">Manage</Link>}>
        {assessments.loading && <Loading />}
        {assessments.data && (
          <Table
            rowKey={(r) => r.id}
            rows={assessments.data}
            empty="No assessments yet. Create one from the Assessments page."
            columns={[
              { key: 'name', label: 'Name', render: (r) => <Link to={`/org/assessments/${r.id}`}>{r.name}</Link> },
              { key: 'challenge_title', label: 'Challenge' },
              { key: 'window_start', label: 'Window', render: (r) => `${formatDate(r.window_start)} → ${formatDate(r.window_end)}` },
              { key: 'duration_min', label: 'Duration', render: (r) => `${r.duration_min} min` },
              { key: 'token_budget', label: 'Budget', align: 'right', render: (r) => formatNumber(r.token_budget) },
              { key: 'invited', label: 'Invited / Submitted', align: 'right', render: (r) => `${r.invited} / ${r.submitted}` },
            ]}
          />
        )}
      </Card>
    </>
  )
}

export default OrgDashboard
