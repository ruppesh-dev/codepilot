import { Coins, Cpu, Gauge, Info, Users, Zap } from 'lucide-react'
import { Alert, Card, Loading, PageHeader, Progress, Table, formatNumber, useAsync } from '@/components/ui/ui'
import { api } from '@/services/api'
import './Platform.css'
import './PlatformAnalytics.css'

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

/** Dependency-free SVG area chart for the daily managed-token trend. */
function TrendChart({ points }) {
  if (!points?.length) {
    return <div className="an-chart-empty">No managed AI usage recorded this month yet.</div>
  }
  const W = 760
  const H = 200
  const P = 10
  const max = Math.max(...points.map((p) => p.tokens), 1)
  const n = points.length
  const x = (i) => (n > 1 ? P + (i * (W - 2 * P)) / (n - 1) : W / 2)
  const y = (v) => H - P - (v / max) * (H - 2 * P)
  const line = points.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)} ${y(p.tokens).toFixed(1)}`).join(' ')
  const area = `${line} L${x(n - 1).toFixed(1)} ${H - P} L${x(0).toFixed(1)} ${H - P} Z`
  const peak = points.reduce((a, b) => (b.tokens > a.tokens ? b : a), points[0])
  return (
    <>
      <svg className="an-chart" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" role="img" aria-label="Daily managed token usage">
        <defs>
          <linearGradient id="anFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="var(--hx-electric-blue)" stopOpacity="0.35" />
            <stop offset="100%" stopColor="var(--hx-electric-blue)" stopOpacity="0" />
          </linearGradient>
        </defs>
        <path d={area} fill="url(#anFill)" />
        <path d={line} fill="none" stroke="var(--hx-blue)" strokeWidth="2.5" strokeLinejoin="round" strokeLinecap="round" />
        {points.map((p, i) => (
          <circle key={p.day} cx={x(i)} cy={y(p.tokens)} r={n > 40 ? 0 : 3} fill="var(--hx-blue)" />
        ))}
      </svg>
      <div className="an-chart-foot">
        <span>{points[0].day}</span>
        <span>Peak {formatNumber(peak.tokens)} tokens · {peak.day}</span>
        <span>{points[points.length - 1].day}</span>
      </div>
    </>
  )
}

function Bars({ rows, nameKey, valueKey, pctKey, format = formatNumber }) {
  const max = Math.max(...rows.map((r) => r[valueKey]), 1)
  return (
    <div className="an-bars">
      {rows.map((r) => (
        <div key={r[nameKey]}>
          <div className="an-bar__top">
            <span className="an-bar__name">{r[nameKey]}</span>
            <span className="an-bar__val">
              {format(r[valueKey])}
              {pctKey != null && <span className="subtle"> · {r[pctKey]}%</span>}
            </span>
          </div>
          <div className="an-bar__track">
            <div className="an-bar__fill" style={{ width: `${Math.max(2, (r[valueKey] / max) * 100)}%` }} />
          </div>
        </div>
      ))}
    </div>
  )
}

const PURPOSE_LABEL = {
  CANDIDATE_CHAT: 'Candidate chat',
  JUDGE: 'Rubric judge',
  SUMMARY: 'Context summary',
  APPLICATION_HELP: 'In-app help',
  CONNECTION_TEST: 'Connection test',
  VALIDATION: 'Challenge validation',
  CHALLENGE_AUTHOR: 'Admin · challenge create',
  CHALLENGE_FIX: 'Admin · challenge AI fix',
  OTHER: 'Other',
}

function PlatformAnalytics() {
  const data = useAsync(() => api.get('/platform/analytics/managed'))
  const a = data.data

  return (
    <>
      <PageHeader
        eyebrow="Hexaware · Managed AI"
        title="AI analytics"
        lead="Company-wise usage of Hexaware AI: candidates and org admins creating challenges. BYOM organisations use their own model and appear only on their admin analytics page."
      />
      {data.error && <Alert tone="danger">{data.error.detail || 'Could not load analytics.'}</Alert>}
      {data.loading && <Loading />}
      {a && (
        <>
          <div className="an-legend-note">
            <Info strokeWidth={1.5} size={16} />
            {a.summary.managed_orgs} managed organization{a.summary.managed_orgs === 1 ? '' : 's'} metered ·{' '}
            {a.summary.byom_orgs} BYOM organization{a.summary.byom_orgs === 1 ? '' : 's'} excluded (customer-paid) · {a.window}
          </div>

          <div className="an-tiles">
            <Tile label="Tokens this month" value={formatNumber(a.summary.tokens_month)} variant="bright" icon={Cpu}
              hint={`${formatNumber(a.summary.requests)} AI requests (orgs + platform)`} />
            <Tile label="Billable AI cost" value={`$${a.summary.cost_month_usd.toFixed(4)}`} variant="honey" icon={Coins}
              hint="Managed usage billed to Hexaware" />
            <Tile label="Candidates served" value={formatNumber(a.summary.candidates_served)} variant="teal" icon={Users}
              hint={`${formatNumber(a.summary.avg_tokens_per_candidate)} tokens / candidate avg`} />
            <Tile label="Org quota used" value={`${a.summary.quota_used_pct}%`} icon={Gauge}
              hint="Across managed org quotas (excludes Super Admin)" />
            <Tile label="Tokens saved" value={formatNumber(a.summary.tokens_saved)} variant="teal" icon={Zap}
              hint="Via context reduction" />
          </div>

          <div className="an-grid-2">
            <Card title="Managed token usage — this month">
              <TrendChart points={a.daily} />
            </Card>
            <Card title="Where org tokens go">
              {a.by_purpose.length === 0 ? (
                <p className="subtle">No org usage yet.</p>
              ) : (
                <Bars
                  rows={a.by_purpose.map((p) => ({ ...p, label: PURPOSE_LABEL[p.purpose] ?? p.purpose }))}
                  nameKey="label"
                  valueKey="tokens"
                  pctKey="share_pct"
                />
              )}
            </Card>
          </div>

          <Card title="Hexaware Super Admin AI" className="mt">
            <p className="subtle" style={{ marginTop: 0 }}>
              Tokens used when Super Admin creates or AI-fixes platform challenges (and connection tests).
            </p>
            {a.platform_usage ? (
              <>
                <div className="row" style={{ gap: 24, flexWrap: 'wrap', marginBottom: 12 }}>
                  <span><strong>{formatNumber(a.platform_usage.tokens)}</strong> <span className="subtle">tokens</span></span>
                  <span><strong>{formatNumber(a.platform_usage.requests)}</strong> <span className="subtle">requests</span></span>
                  <span><strong>${a.platform_usage.cost_usd.toFixed(4)}</strong> <span className="subtle">cost</span></span>
                </div>
                {a.platform_usage.by_purpose?.length > 0 ? (
                  <Bars
                    rows={a.platform_usage.by_purpose.map((p) => ({ ...p, label: PURPOSE_LABEL[p.purpose] ?? p.purpose }))}
                    nameKey="label"
                    valueKey="tokens"
                    pctKey="share_pct"
                  />
                ) : (
                  <p className="subtle">No Super Admin challenge AI usage this month.</p>
                )}
              </>
            ) : (
              <p className="subtle">No Super Admin challenge AI usage this month.</p>
            )}
          </Card>

          <Card title="Managed organizations" className="mt">
            <p className="subtle" style={{ marginTop: 0 }}>
              Candidate + admin challenge AI both count against each company’s Hexaware quota.
            </p>
            <Table
              rowKey={(r) => r.org_id}
              rows={a.by_org}
              empty="No organizations are on Hexaware-managed AI yet."
              columns={[
                { key: 'name', label: 'Organization', render: (r) => <strong>{r.name}</strong> },
                { key: 'tokens', label: 'Total tokens', align: 'right', render: (r) => formatNumber(r.tokens) },
                { key: 'candidate_tokens', label: 'Candidates', align: 'right', render: (r) => formatNumber(r.candidate_tokens ?? 0) },
                { key: 'admin_tokens', label: 'Admin AI', align: 'right', render: (r) => formatNumber(r.admin_tokens ?? 0) },
                { key: 'cost_usd', label: 'Cost', align: 'right', render: (r) => `$${r.cost_usd.toFixed(4)}` },
                { key: 'candidates_served', label: 'People', align: 'right' },
                {
                  key: 'quota',
                  label: 'Quota used',
                  width: 200,
                  render: (r) => (
                    <div className="row">
                      <Progress value={r.quota_used_pct} tone={r.quota_used_pct > 85 ? 'danger' : r.quota_used_pct > 60 ? 'warning' : 'accent'} />
                      <span className="subtle">{r.quota_used_pct}%</span>
                    </div>
                  ),
                },
                { key: 'avg_score', label: 'Avg score', align: 'right', render: (r) => (r.avg_score == null ? '—' : r.avg_score) },
              ]}
            />
          </Card>

        </>
      )}
    </>
  )
}

export default PlatformAnalytics
