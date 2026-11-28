import { useState } from 'react'
import { Download, Trash2, Upload } from 'lucide-react'
import Button from '@/components/Button/Button'
import { Alert, Card, Field, Input, Loading, Modal, PageHeader, Table, formatDate, useAsync } from '@/components/ui/ui'
import { api } from '@/services/api'
import './Org.css'

function OrgCandidates() {
  const batches = useAsync(() => api.get('/org/batches'))
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [file, setFile] = useState(null)
  const [error, setError] = useState(null)
  const [msg, setMsg] = useState(null)
  const [busy, setBusy] = useState(false)
  const [detailId, setDetailId] = useState(null)
  const detail = useAsync(() => (detailId ? api.get(`/org/batches/${detailId}`) : Promise.resolve(null)), [detailId])

  async function onFileChange(e) {
    const input = e.target
    const next = e.target.files?.[0] || null
    setFile(null)
    if (!next) return
    const lower = (next.name || '').toLowerCase()
    if (!lower.endsWith('.xlsx')) {
      input.value = ''
      setError('Only Excel files (.xlsx) are accepted. CSV, PDF, images and older .xls files are not supported.')
      return
    }
    try {
      const signature = new Uint8Array(await next.slice(0, 4).arrayBuffer())
      if (input.files?.[0] !== next) return
      if (signature[0] !== 0x50 || signature[1] !== 0x4b || signature[2] !== 0x03 || signature[3] !== 0x04) {
        input.value = ''
        setError('That file is not a valid .xlsx Excel workbook. Save it as Excel Workbook (.xlsx) and try again.')
        return
      }
    } catch {
      if (input.files?.[0] !== next) return
      input.value = ''
      setError('Could not read this file. Select the Excel workbook again.')
      return
    }
    setError(null)
    setFile(next)
  }

  async function upload(e) {
    e.preventDefault()
    if (!file) return setError('Choose an Excel file (.xlsx).')
    const lower = (file.name || '').toLowerCase()
    if (!lower.endsWith('.xlsx')) {
      return setError('Only Excel files (.xlsx) are accepted. CSV, PDF, images and older .xls files are not supported.')
    }
    if (name.trim().length < 2) return setError('Give this batch a name (e.g. Campus Drive – Dec 2026).')
    setBusy(true)
    setError(null)
    try {
      const body = new FormData()
      body.append('name', name.trim())
      body.append('file', file)
      await api.upload('/org/batches/upload', body)
      setOpen(false)
      setName('')
      setFile(null)
      setMsg({ tone: 'success', text: 'Candidate batch uploaded.' })
      batches.reload()
    } catch (err) {
      const extra = err.errors?.errors?.join?.('\n')
      setError(extra || err.detail || 'Upload failed.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <PageHeader
        eyebrow="Talent pool"
        title="Candidates"
        lead="Upload email IDs in the first column of an Excel workbook, name the batch, then invite that batch to an assessment."
        actions={
          <>
            <Button variant="secondary" to="/candidate_batch_sample.xlsx" download reloadDocument>
              <Download strokeWidth={1.5} /> Sample Excel
            </Button>
            <Button onClick={() => { setOpen(true); setError(null) }}>
              <Upload strokeWidth={1.5} /> Upload batch
            </Button>
          </>
        }
      />
      {msg && (
        <Alert tone={msg.tone} onClose={() => setMsg(null)}>
          {msg.text}
        </Alert>
      )}
      <Card>
        {batches.loading && <Loading />}
        {batches.data && (
          <Table
            rowKey={(r) => r.id}
            rows={batches.data}
            empty="No batches yet. Download the sample Excel, add email IDs in column A, then upload."
            columns={[
              { key: 'name', label: 'Batch', render: (r) => <strong>{r.name}</strong> },
              { key: 'member_count', label: 'Candidates', align: 'right' },
              { key: 'created_at', label: 'Created', render: (r) => formatDate(r.created_at) },
              {
                key: 'actions',
                label: '',
                align: 'right',
                render: (r) => (
                  <span className="row" style={{ justifyContent: 'flex-end' }}>
                    <Button size="sm" variant="ghost" onClick={() => setDetailId(r.id)}>
                      View
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={async () => {
                        if (!window.confirm(`Delete batch “${r.name}? Candidates stay in the org.`)) return
                        await api.delete(`/org/batches/${r.id}`)
                        batches.reload()
                      }}
                    >
                      <Trash2 strokeWidth={1.5} />
                    </Button>
                  </span>
                ),
              },
            ]}
          />
        )}
      </Card>

      <Modal open={open} title="Upload candidate batch" onClose={() => !busy && setOpen(false)}>
        <form onSubmit={upload} className="stack">
          {error && <Alert tone="danger">{error}</Alert>}
          <Alert tone="info">
            Put <code>email</code> in cell A1, then one email ID per row below it.
            Only column A on the first sheet is read; other columns and sheets are ignored.
          </Alert>
          <Button variant="secondary" size="sm" to="/candidate_batch_sample.xlsx" download reloadDocument>
            <Download strokeWidth={1.5} /> Download sample Excel
          </Button>
          <Field label="Batch name">
            <Input value={name} onChange={(e) => setName(e.target.value)} required minLength={2} placeholder="e.g. TCS Campus Drive – Batch A" />
          </Field>
          <Field label="Excel file (.xlsx)" hint="Only .xlsx is accepted — not CSV, PDF, images, or .xls.">
            <input
              type="file"
              accept=".xlsx"
              onChange={onFileChange}
              required
            />
          </Field>
          <div className="form-actions">
            <Button type="button" variant="ghost" disabled={busy} onClick={() => setOpen(false)}>Cancel</Button>
            <Button type="submit" disabled={busy}>{busy ? 'Uploading…' : 'Create batch'}</Button>
          </div>
        </form>
      </Modal>

      <Modal open={!!detailId} title={detail.data?.name || 'Batch'} onClose={() => setDetailId(null)} wide>
        {detail.loading && <Loading />}
        {detail.data && (
          <Table
            rowKey={(r) => r.candidate_id}
            rows={detail.data.members}
            empty="No members."
            columns={[
              { key: 'name', label: 'Name' },
              { key: 'email', label: 'Email' },
              { key: 'mobile', label: 'Mobile', render: (r) => r.mobile || '—' },
            ]}
          />
        )}
      </Modal>
    </>
  )
}

export default OrgCandidates
