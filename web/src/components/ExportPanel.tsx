import type { AnalysisStatus } from '../hooks/useTrafficAnalysis'
import type { ExportKind } from '../lib/api'

interface ExportPanelProps {
  eventCount: number
  /** Events that have a saved evidence crop. */
  cropCount: number
  status: AnalysisStatus
  exportUrl(kind: ExportKind): string
}

const fileExports: { kind: ExportKind; label: string; note: string }[] = [
  { kind: 'events.csv', label: 'Events', note: 'One row per counted vehicle' },
  { kind: 'summary.csv', label: 'Summary', note: 'Totals per zone, direction and class' },
  { kind: 'session.json', label: 'Session', note: 'Everything, including settings and speed' },
]

const cropExport = { kind: 'crops.zip', label: 'Crops', note: 'Uncertain car/truck vehicles to review' } as const

const PARTIAL_NOTES: Partial<Record<AnalysisStatus, string>> = {
  loading: 'Analysis in progress: exports are a partial snapshot.',
  running: 'Analysis in progress: exports are a partial snapshot.',
  paused: 'Analysis paused: exports are a partial snapshot.',
  stopped: 'Analysis was stopped: counts cover only part of the video.',
  error: 'Analysis failed: counts cover only part of the video.',
}

export function ExportPanel({ eventCount, cropCount, status, exportUrl }: ExportPanelProps) {
  const exports = cropCount > 0 ? [...fileExports, cropExport] : fileExports
  const finished = status === 'complete' || status === 'stopped' || status === 'error'
  const inProgress = status === 'loading' || status === 'running' || status === 'paused'
  // A finished run with zero vehicles is a valid result and can be exported.
  const available = finished || (inProgress && eventCount > 0)
  const partialNote = available ? PARTIAL_NOTES[status] : undefined
  return (
    <section className="panel" aria-label="Export">
      <header className="panel-head">
        <h2>Export</h2>
        <span className="panel-meta">
          {eventCount} {eventCount === 1 ? 'event' : 'events'}
        </span>
      </header>
      {partialNote && (
        <p className="export-warning" role="status">
          {partialNote} Every file records the run status.
        </p>
      )}
      <ul className="export-list">
        {exports.map((item) => (
          <li key={item.kind}>
            <a
              className={available ? 'export-link' : 'export-link is-disabled'}
              href={available ? exportUrl(item.kind) : undefined}
              aria-disabled={!available}
              download
            >
              <span className="export-label">{item.label}</span>
              <span className="export-note">{item.note}</span>
              <span className="export-format">{item.kind.split('.')[1].toUpperCase()}</span>
            </a>
          </li>
        ))}
      </ul>
    </section>
  )
}
