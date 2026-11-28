import { useEffect, useState } from 'react'
import { Activity, Unplug } from 'lucide-react'
import Button from '@/components/Button/Button'
import { Alert, Badge, Card, Field, Input, Loading, PageHeader, STATUS_TONE, Select, formatDate, formatNumber, useAsync } from '@/components/ui/ui'
import { useAuth } from '@/hooks/useAuth'
import { api } from '@/services/api'
import './Org.css'

const EMPTY = {
  endpoint: '',
  deployment: '',
  api_key: '',
  api_version: '',
  api_mode: 'responses',
  subscription_id: '',
  price_in_per_1m: 0,
  price_out_per_1m: 0,
}

function OrgAiSettings() {
  const { user } = useAuth()
  const conn = useAsync(() => api.get('/org/ai-connection'))
  const [form, setForm] = useState({ ...EMPTY })
  const [limit, setLimit] = useState(30000)
  const [error, setError] = useState(null)
  const [msg, setMsg] = useState(null)
  const [busy, setBusy] = useState(null)
  const d = conn.data

  useEffect(() => {
    if (!d) return
    setLimit(d.max_tokens_per_session || 30000)
    if (d.configured && d.ai_mode === 'BYOM') {
      setForm((f) => ({
        ...f,
        endpoint: d.endpoint || '',
        deployment: d.deployment || '',
        api_key: '',
        api_version: d.api_version || '',
        api_mode: d.api_mode || 'responses',
        subscription_id: d.subscription_id || '',
        price_in_per_1m: d.price_in_per_1m || 0,
        price_out_per_1m: d.price_out_per_1m || 0,
      }))
    }
  }, [d])

  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }))
  const setNum = (k) => (e) => setForm((f) => ({ ...f, [k]: Number(e.target.value) }))

  async function saveConnection(e) {
    e.preventDefault()
    setBusy('save')
    setError(null)
    try {
      await api.put('/org/ai-connection', form)
      setMsg({ tone: 'success', text: 'AI model saved. Run Test connection to verify.' })
      setForm((f) => ({ ...f, api_key: '' }))
      conn.reload()
    } catch (err) {
      setError(err.detail)
    } finally {
      setBusy(null)
    }
  }

  async function testConnection() {
    setBusy('test')
    setError(null)
    try {
      const r = await api.post('/org/ai-connection/test')
      const ok = r.last_test_result?.ok
      setMsg({
        tone: ok ? 'success' : 'danger',
        text: ok
          ? `Connection OK · ${r.deployment} · ${r.last_test_result?.latency_ms ?? '?'} ms`
          : `Connection failed: ${r.last_test_result?.error || 'unknown error'}`,
      })
      conn.reload()
    } catch (err) {
      setError(err.detail)
    } finally {
      setBusy(null)
    }
  }

  async function disconnect() {
    if (!window.confirm('Disconnect your AI model? Candidates will not get AI help until you configure it again.')) return
    setBusy('disconnect')
    setError(null)
    try {
      await api.delete('/org/ai-connection')
      setMsg({ tone: 'info', text: 'AI model disconnected.' })
      setForm({ ...EMPTY })
      conn.reload()
    } catch (err) {
      setError(err.detail)
    } finally {
      setBusy(null)
    }
  }

  async function saveLimit(e) {
    e.preventDefault()
    setBusy('limit')
    setError(null)
    try {
      await api.put('/org/candidate-token-limit', { max_tokens_per_session: Number(limit) })
      setMsg({ tone: 'success', text: 'Candidate session token limit updated.' })
      conn.reload()
    } catch (err) {
      setError(err.detail)
    } finally {
      setBusy(null)
    }
  }

  if (conn.loading) return <Loading />
  if (conn.error) return <Alert tone="danger">{conn.error.detail}</Alert>

  if (d?.ai_mode !== 'BYOM') {
    return (
      <>
        <PageHeader
          eyebrow={user?.org_name}
          title="AI settings"
          lead="Your organisation uses Hexaware-managed AI. Model keys and monthly quota are managed by CodePilot Super Admin."
        />
        <Card title="Hexaware managed AI">
          <p className="subtle" style={{ margin: 0 }}>
            Candidates and challenge AI use the Hexaware Foundry model. Open <strong>AI analytics</strong> for usage against your monthly quota.
          </p>
        </Card>
      </>
    )
  }

  return (
    <>
      <PageHeader
        eyebrow={user?.org_name}
        title="AI settings"
        lead="Configure your organisation’s own Azure AI Foundry model. Hexaware does not hold your keys or set a monthly quota — you control usage on your Azure bill."
      />
      {msg && (
        <Alert tone={msg.tone} onClose={() => setMsg(null)}>
          {msg.text}
        </Alert>
      )}
      {error && <Alert tone="danger">{error}</Alert>}

      <Card
        title={
          <span className="row">
            Your AI model{' '}
            <Badge tone={d.configured ? (STATUS_TONE[d.status] || 'success') : 'warning'}>
              {d.configured ? d.status : 'Not configured'}
            </Badge>
          </span>
        }
        actions={
          d.configured ? (
            <>
              <Button size="sm" variant="secondary" onClick={testConnection} disabled={!!busy}>
                <Activity strokeWidth={1.5} /> {busy === 'test' ? 'Testing…' : 'Test connection'}
              </Button>
              <Button size="sm" variant="ghost" onClick={disconnect} disabled={!!busy}>
                <Unplug strokeWidth={1.5} /> Disconnect
              </Button>
            </>
          ) : null
        }
      >
        {d.configured && (
          <dl className="kv" style={{ marginBottom: 'var(--space-3)' }}>
            <dt>Deployment</dt>
            <dd className="mono">{d.deployment}</dd>
            <dt>Endpoint</dt>
            <dd className="mono">{d.endpoint_masked}</dd>
            <dt>API key</dt>
            <dd>····{d.api_key_hint}</dd>
            <dt>Last tested</dt>
            <dd>{d.last_tested_at ? formatDate(d.last_tested_at) : '—'}</dd>
          </dl>
        )}
        <form onSubmit={saveConnection} className="stack">
          <Alert tone="info">
            Enter your Azure AI Foundry details. The API key is encrypted at rest and never shown again. You must configure this before inviting candidates.
          </Alert>
          <div className="form-grid">
            <Field label="Foundry endpoint">
              <Input value={form.endpoint} onChange={set('endpoint')} placeholder="https://<resource>.services.ai.azure.com" required className="input mono" />
            </Field>
            <Field label="Deployment">
              <Input value={form.deployment} onChange={set('deployment')} placeholder="gpt-4.1-mini" required className="input mono" />
            </Field>
            <Field label="API key" hint={d.configured ? 'Leave blank to keep the current key.' : undefined}>
              <Input
                type="password"
                value={form.api_key}
                onChange={set('api_key')}
                placeholder={d.configured ? '•••• keep current key' : 'Azure AI Foundry key'}
                required={!d.configured}
                autoComplete="new-password"
              />
            </Field>
            <Field label="Subscription ID" hint="Optional, for your records.">
              <Input value={form.subscription_id} onChange={set('subscription_id')} className="input mono" />
            </Field>
            <Field label="API version" hint="Leave blank for the Foundry v1 route.">
              <Input value={form.api_version} onChange={set('api_version')} placeholder="2024-10-21" className="input mono" />
            </Field>
            <Field label="API mode">
              <Select value={form.api_mode} onChange={set('api_mode')}>
                <option value="responses">Responses</option>
                <option value="chat">Chat Completions</option>
              </Select>
            </Field>
            <Field label="Price in / 1M tokens" hint="Optional, for your cost analytics.">
              <Input type="number" min={0} step="0.01" value={form.price_in_per_1m} onChange={setNum('price_in_per_1m')} />
            </Field>
            <Field label="Price out / 1M tokens" hint="Optional, for your cost analytics.">
              <Input type="number" min={0} step="0.01" value={form.price_out_per_1m} onChange={setNum('price_out_per_1m')} />
            </Field>
          </div>
          <div className="form-actions">
            <Button type="submit" disabled={!!busy}>{busy === 'save' ? 'Saving…' : d.configured ? 'Update model' : 'Save model'}</Button>
          </div>
        </form>
      </Card>

      <Card title="Candidate session limit" className="mt">
        <p className="subtle">
          Cap how many AI tokens each candidate may use in a session. This is your own limit — not a Hexaware quota.
          Current default: <strong>{formatNumber(d.max_tokens_per_session)}</strong> tokens.
        </p>
        <form onSubmit={saveLimit} className="stack" style={{ maxWidth: 360 }}>
          <Field label="Max tokens per candidate session">
            <Input type="number" min={1} max={500000} value={limit} onChange={(e) => setLimit(e.target.value)} required />
          </Field>
          <div className="form-actions">
            <Button type="submit" disabled={!!busy}>{busy === 'limit' ? 'Saving…' : 'Save limit'}</Button>
          </div>
        </form>
      </Card>
    </>
  )
}

export default OrgAiSettings
