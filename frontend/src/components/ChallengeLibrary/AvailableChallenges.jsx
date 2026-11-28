import { useEffect, useState } from 'react'
import { Eye } from 'lucide-react'
import Button from '@/components/Button/Button'
import { Alert, Badge, Card, Input, Loading, Modal, Select, Table, useAsync } from '@/components/ui/ui'
import { api } from '@/services/api'
import { languageLabel } from '@/utils/challengeLanguages'
import './ChallengeLibrary.css'

const PAGE_SIZE = 25
const DIFFICULTY_TONE = { EASY: 'success', MEDIUM: 'warning', HARD: 'danger' }

function useDebounced(value, delay = 300) {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const t = setTimeout(() => setDebounced(value), delay)
    return () => clearTimeout(t)
  }, [value, delay])
  return debounced
}

function ChallengeDetail({ id }) {
  const detail = useAsync(() => api.get(`/library/available/${id}`), [id])
  const d = detail.data
  if (detail.loading) return <Loading />
  if (detail.error) return <Alert tone="danger">{detail.error.detail || 'Could not load the challenge.'}</Alert>
  if (!d) return null
  return (
    <div className="challenge-preview">
      <header className="challenge-preview__head">
        <div className="challenge-preview__meta">
          <Badge tone={DIFFICULTY_TONE[d.difficulty] ?? 'neutral'}>{d.difficulty}</Badge>
          <Badge tone="neutral">{languageLabel(d.language, { short: true })}</Badge>
          <span className="subtle">LeetCode #{d.question_id}</span>
        </div>
        {d.tags?.length > 0 && (
          <span className="lib-tags">
            {d.tags.map((t) => (
              <Badge key={t} tone="info">{t}</Badge>
            ))}
          </span>
        )}
      </header>
      <dl className="lib-facts challenge-preview__facts">
        <dt>Entry point</dt>
        <dd className="mono">{d.entrypoint}</dd>
        <dt>Tests</dt>
        <dd>
          {d.tests.length} ({d.tests.filter((t) => t.kind === 'PUBLIC').length} public ·{' '}
          {d.tests.filter((t) => t.kind === 'HIDDEN').length} hidden)
        </dd>
      </dl>
      <section className="challenge-preview__section">
        <h4>Problem</h4>
        <pre className="lib-statement challenge-preview__statement">{d.statement}</pre>
      </section>
      <section className="challenge-preview__section">
        <h4>Starter code</h4>
        <pre className="code-block">{d.starter_code}</pre>
      </section>
      <section className="challenge-preview__section">
        <h4>Tests</h4>
        <div className="lib-tests-scroll">
          <Table
            rowKey={(r) => r.name}
            rows={d.tests}
            columns={[
              { key: 'kind', label: 'Kind', render: (r) => <Badge tone={r.kind === 'PUBLIC' ? 'info' : 'neutral'}>{r.kind}</Badge> },
              { key: 'name', label: 'Name', render: (r) => <span className="mono">{r.name}</span> },
              { key: 'input', label: 'Input', render: (r) => <span className="mono lib-cell-text">{r.input}</span> },
              { key: 'output', label: 'Expected output', render: (r) => <span className="mono lib-cell-text">{r.output}</span> },
            ]}
          />
        </div>
      </section>
    </div>
  )
}

/** Read-only browser for the generally available challenges (seed dataset). Used by both admin roles. */
function AvailableChallenges() {
  const [search, setSearch] = useState('')
  const [difficulty, setDifficulty] = useState('')
  const [tag, setTag] = useState('')
  const [offset, setOffset] = useState(0)
  const [openId, setOpenId] = useState(null)
  const term = useDebounced(search.trim())

  const filters = useAsync(() => api.get('/library/available/filters'))
  const list = useAsync(() => {
    const qs = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) })
    if (term) qs.set('search', term)
    if (difficulty) qs.set('difficulty', difficulty)
    if (tag) qs.set('tag', tag)
    return api.get(`/library/available?${qs}`)
  }, [term, difficulty, tag, offset])

  const resetPage = (setter) => (e) => {
    setter(e.target.value)
    setOffset(0)
  }
  const page = list.data
  const from = page && page.total ? page.offset + 1 : 0
  const to = page ? Math.min(page.offset + page.limit, page.total) : 0

  return (
    <Card>
      <p className="subtle" style={{ marginTop: 0 }}>
        Ready-made challenges available to everyone
        {filters.data ? ` (${filters.data.total.toLocaleString()} in total)` : ''}. Open one to see its statement, starter code and tests.
      </p>
      <div className="lib-toolbar">
        <Input
          placeholder="Search by name or LeetCode number"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value)
            setOffset(0)
          }}
          aria-label="Search challenges"
        />
        <Select value={difficulty} onChange={resetPage(setDifficulty)} aria-label="Difficulty">
          <option value="">All difficulties</option>
          {filters.data?.difficulties.map((d) => (
            <option key={d} value={d}>{d}</option>
          ))}
        </Select>
        <Select value={tag} onChange={resetPage(setTag)} aria-label="Topic">
          <option value="">All topics</option>
          {filters.data?.tags.map((t) => (
            <option key={t.tag} value={t.tag}>{t.tag} ({t.count})</option>
          ))}
        </Select>
      </div>
      {list.error && <Alert tone="danger">{list.error.detail || 'Could not load challenges.'}</Alert>}
      {list.loading && !page && <Loading />}
      {page && (
        <>
          <Table
            rowKey={(r) => r.id}
            rows={page.items}
            empty="No challenges match these filters."
            onRowClick={(r) => setOpenId(r.id)}
            columns={[
              { key: 'question_id', label: '#', width: 64 },
              { key: 'title', label: 'Challenge', render: (r) => <strong>{r.title}</strong> },
              { key: 'difficulty', label: 'Difficulty', render: (r) => <Badge tone={DIFFICULTY_TONE[r.difficulty] ?? 'neutral'}>{r.difficulty}</Badge> },
              {
                key: 'tags',
                label: 'Topics',
                render: (r) => (
                  <span className="lib-tags">
                    {r.tags.slice(0, 3).map((t) => (
                      <Badge key={t} tone="neutral">{t}</Badge>
                    ))}
                    {r.tags.length > 3 && <span className="subtle">+{r.tags.length - 3}</span>}
                  </span>
                ),
              },
              { key: 'entrypoint', label: 'Entry point', render: (r) => <span className="mono">{r.entrypoint}</span> },
              { key: 'test_count', label: 'Tests', align: 'right' },
              {
                key: 'actions',
                label: '',
                align: 'right',
                render: (r) => (
                  <Button size="sm" variant="ghost" onClick={(e) => { e.stopPropagation(); setOpenId(r.id) }}>
                    <Eye strokeWidth={1.5} /> Open
                  </Button>
                ),
              },
            ]}
          />
          <div className="lib-pager">
            <span>{from.toLocaleString()}–{to.toLocaleString()} of {page.total.toLocaleString()}</span>
            <Button size="sm" variant="secondary" disabled={offset === 0 || list.loading} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>
              Previous
            </Button>
            <Button size="sm" variant="secondary" disabled={to >= page.total || list.loading} onClick={() => setOffset(offset + PAGE_SIZE)}>
              Next
            </Button>
          </div>
        </>
      )}
      <Modal open={!!openId} wide title="Challenge" onClose={() => setOpenId(null)}>
        {openId && <ChallengeDetail id={openId} />}
      </Modal>
    </Card>
  )
}

export default AvailableChallenges
