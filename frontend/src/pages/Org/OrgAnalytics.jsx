import { Coins, Cpu, Gauge, Sparkles, Users } from 'lucide-react'
import { Alert, Badge, Card, Loading, PageHeader, Progress, Table, formatNumber, useAsync } from '@/components/ui/ui'
import { useAuth } from '@/hooks/useAuth'
import { api } from '@/services/api'
import '@/pages/Platform/PlatformAnalytics.css'

const PURPOSE_LABEL = {
  CANDIDATE_CHAT: 'Candidate chat',
  JUDGE: 'Rubric judge',
  SUMMARY: 'Context summary',
  APPLICATION_HELP: 'In-app help',
  CHALLENGE_AUTHOR: 'Admin · challenge create',
  CHALLENGE_FIX: 'Admin · challenge AI fix',
  CONNECTION_TEST: 'Connection test',
  VALIDATION: 'Validation',
  OTHER: 'Other',
}

function Tile({ label, value, hint, variant, icon: Icon }) {
  return (
    <div className={`an-tile ${variant ? `an-tile--${variant}` : ''}`}>
      {Icon && <Icon className="an-tile__icon" strokeWidth={1.5} size={26} />}
      <span className="an-tile__label">{label}</span>
      <span className="an-tile__value">{value}</span>
      {hint && <span className="an-tile__hint">{hint}</span>}
    </div>
  )
}

function Bars({ rows }) {
  const max = Math.max(...rows.map((r) => r.tokens), 1)
  return (
    <div className="an-bars">
      {rows.map((r) => (
        <div key={r.purpose}>
          <div className="an-bar__top">
            <span className="an-bar__name">{PURPOSE_LABEL[r.purpose] || r.purpose}</span>
            <span className="an-bar__val">{formatNumber(r.tokens)}</span>
          </div>
          <div className="an-bar__track">
            <div className="an-bar__fill" style={{ width: `${Math.max(2, (r.tokens / max) * 100)}%` }} />
          </div>
        </div>
      ))}
    </div>
  )
}

function OrgAnalytics() {
  const { user } = useAuth()
  const data = useAsync(() => api.get('/org/analytics'))
  const a = data.data
  const managed = a?.ai_mode === 'MANAGED'

  return (
    <>
      <PageHeader
        eyebrow={user?.org_name}
        title="AI analytics"
        lead={
          managed
            ? 'Tokens used by candidates and by admins creating challenges — counted against your Hexaware monthly quota.'
            : 'Usage of your organisation’s own AI model (BYOM). Candidate and admin challenge-creation usage are shown here; Hexaware does not meter this.'
        }
      />
      {data.error && <Alert tone="danger">{data.error.detail || 'Could not load analytics.'}</Alert>}
      {data.loading && <Loading />}
      {a && (
        <>
          <div className="an-tiles">
            <Tile
              label="Tokens this month"
              value={formatNumber(a.tokens_month)}
              variant="bright"
              icon={Cpu}
              hint={`${formatNumber(a.candidate_tokens)} candidate · ${formatNumber(a.admin_tokens)} admin`}
            />
            <Tile
              label="Admin AI"
              value={formatNumber(a.admin_tokens)}
              variant="honey"
              icon={Sparkles}
              hint="Challenge create / fix · connection test"
            />
            <Tile
              label="Candidate AI"
              value={formatNumber(a.candidate_tokens)}
              variant="teal"
              icon={Users}
              hint={`${a.by_candidate?.length || 0} candidates with usage`}
            />
            {managed ? (
              <Tile
                label="Quota used"
                value={`${a.quota_used_pct}%`}
                icon={Gauge}
                hint={`${formatNumber(a.tokens_month)} / ${formatNumber(a.monthly_token_quota)}`}
              />
            ) : (
              <Tile label="AI mode" value="BYOM" icon={Coins} hint="Own model · not billed to Hexaware" />
            )}
          </div>

          {managed && (
            <Card title="Monthly Hexaware quota" className="mt">
              <div className="row" style={{ justifyContent: 'space-between', marginBottom: 8 }}>
                <span className="subtle">Includes candidate chat and admin challenge AI</span>
                <span className="subtle">
                  {formatNumber(a.tokens_month)} / {formatNumber(a.monthly_token_quota)} ({a.quota_used_pct}%)
                </span>
              </div>
              <Progress
                value={a.quota_used_pct}
                tone={a.quota_used_pct > 85 ? 'danger' : a.quota_used_pct > 60 ? 'warning' : 'accent'}
              />
            </Card>
          )}

          <div className="an-grid-2" style={{ marginTop: 'var(--space-4)' }}>
            <Card title="Where tokens go">
              {!a.by_purpose?.length ? (
                <p className="subtle">No AI usage recorded this month yet.</p>
              ) : (
                <Bars rows={[...a.by_purpose].sort((x, y) => y.tokens - x.tokens)} />
              )}
            </Card>
            <Card title="Admin challenge AI">
              {!a.admin_by_purpose?.length ? (
                <p className="subtle">No challenge create/fix usage yet.</p>
              ) : (
                <Table
                  rowKey={(r) => r.purpose}
                  rows={a.admin_by_purpose}
                  columns={[
                    { key: 'purpose', label: 'Activity', render: (r) => PURPOSE_LABEL[r.purpose] || r.purpose },
                    { key: 'tokens', label: 'Tokens', align: 'right', render: (r) => formatNumber(r.tokens) },
                    { key: 'requests', label: 'Requests', align: 'right' },
                  ]}
                />
              )}
              <p className="subtle" style={{ marginTop: 12 }}>
                Estimated cost this month: ${Number(a.cost_month_usd || 0).toFixed(4)}
              </p>
            </Card>
          </div>

          <Card title="Per candidate" className="mt">
            <Table
              rowKey={(r) => `${r.email || r.candidate}-${r.tokens}`}
              rows={a.by_candidate || []}
              empty="No candidate AI usage this month."
              columns={[
                { key: 'candidate', label: 'Candidate', render: (r) => <strong>{r.candidate}</strong> },
                {
                  key: 'email',
                  label: 'Email',
                  render: (r) => <span className="subtle">{r.email || '—'}</span>,
                },
                { key: 'tokens', label: 'Tokens', align: 'right', render: (r) => formatNumber(r.tokens) },
                { key: 'sessions', label: 'Sessions', align: 'right' },
                { key: 'requests', label: 'AI requests', align: 'right' },
                {
                  key: 'cost_usd',
                  label: 'Cost',
                  align: 'right',
                  render: (r) => `$${Number(r.cost_usd || 0).toFixed(4)}`,
                },
              ]}
            />
          </Card>

          <Card title="Correctness vs AI usage" className="mt">
            {!a.efficiency?.length ? (
              <p className="subtle">Scored candidates will appear here.</p>
            ) : (
              <Table
                rows={[...a.efficiency].sort((x, y) => y.score - x.score)}
                rowKey={(r) => r.candidate + r.tokens}
                columns={[
                  { key: 'candidate', label: 'Candidate' },
                  { key: 'score', label: 'Score', align: 'right' },
                  { key: 'tokens', label: 'Tokens', align: 'right', render: (r) => formatNumber(r.tokens) },
                  {
                    key: 'eff',
                    label: 'Score / 1k tokens',
                    align: 'right',
                    render: (r) => (r.tokens ? (r.score / (r.tokens / 1000)).toFixed(1) : '—'),
                  },
                ]}
              />
            )}
          </Card>

          <p className="subtle" style={{ marginTop: 'var(--space-3)' }}>
            AI mode: <Badge tone={managed ? 'info' : 'neutral'}>{managed ? 'Hexaware managed' : 'Bring your own model'}</Badge>
          </p>
        </>
      )}
    </>
  )
}

export default OrgAnalytics
