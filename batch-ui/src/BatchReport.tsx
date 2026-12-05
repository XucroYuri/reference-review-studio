import { lazy, memo, Suspense, useEffect, useId, useRef, useState } from 'react';
import * as Tabs from '@radix-ui/react-tabs';
import { Icon } from './controls';
import { judgments, type Batch } from './project';

// Table-only sessions never fetch Recharts. A missing chunk leaves the data accessible.
const Chart = lazy(() => import('./BatchChart').catch(() => ({ default: () => (
  <p className="chart-unavailable" role="status">图表未能载入。可切换到数据表，或<a href={location.href}>重新加载页面</a>。</p>
) })));

const explanation = '已标待定包含可选样片。未判断表示尚无总体标记。待复核样片将在复核完成后计入对应类别。';

function ReportHelp() {
  const id = useId();
  const root = useRef<HTMLDetailsElement>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const details = root.current;
    if (!open || !details) return;
    const trigger = details.querySelector('summary')!;
    const panel = details.querySelector('p')!;
    let active = true;
    let release: (() => void) | undefined;
    import('./positionHelp').then(({ positionHelp }) => {
      if (active) release = positionHelp(trigger, panel);
    }).catch(() => { /* The native disclosure remains readable with CSS positioning. */ });
    function dismiss(event: Event) {
      if (!details!.contains(event.target as Node)) details!.open = false;
    }
    function escape(event: KeyboardEvent) {
      if (event.key !== 'Escape') return;
      details!.open = false;
      trigger.focus({ preventScroll: true });
    }
    document.addEventListener('pointerdown', dismiss);
    document.addEventListener('focusin', dismiss);
    details.addEventListener('keydown', escape);
    return () => {
      active = false;
      release?.();
      document.removeEventListener('pointerdown', dismiss);
      document.removeEventListener('focusin', dismiss);
      details.removeEventListener('keydown', escape);
    };
  }, [open]);
  return <details className="report-help" ref={root} onToggle={event => setOpen(event.currentTarget.open)}>
    <summary className="button quiet batch-icon" aria-label="判断类别说明" aria-controls={id} aria-describedby={open ? id : undefined}>
      <Icon name="info" />
    </summary>
    <p id={id} className="report-explanation">{explanation}</p>
  </details>;
}
export interface JudgmentPoint { label: string; count: number; fill: string; percent: string }

export const BatchReport = memo(function BatchReport({ batch }: { batch: Batch }) {
  const [view, setView] = useState<string | null>(null);
  const total = batch.samples.length;
  const data = judgments.filter(({ key }) => key !== 'recheck' || batch.counts.recheck > 0)
    .map(({ key, color, label }) => ({ label, count: batch.counts[key], fill: color,
      percent: `${Math.round(batch.counts[key] * 1000 / total) / 10}%` }));
  const mode = view ?? (data.filter(point => point.count > 0).length > 1 ? 'chart' : 'table');
  return (
    <Tabs.Root className="report" role="group" value={mode} onValueChange={setView} aria-labelledby="report-title">
      <div className="panel-heading report-heading">
        <div className="report-label">
          <h3 id="report-title">判断分布</h3>
          <ReportHelp />
        </div>
        <Tabs.List className="report-tabs" aria-label="判断分布显示方式">
          <Tabs.Trigger value="chart" onClick={() => setView('chart')}>图表</Tabs.Trigger>
          <Tabs.Trigger value="table" onClick={() => setView('table')}>数据表</Tabs.Trigger>
        </Tabs.List>
      </div>
      <Tabs.Content value="chart" className="report-content">
        <Suspense fallback={<p role="status" className="chart-loading">正在载入图表…</p>}><Chart data={data} total={total} /></Suspense>
      </Tabs.Content>
      <Tabs.Content value="table" className="report-content">
        <table className="report-table">
          <caption className="sr-only">{explanation}</caption>
          <thead><tr><th scope="col">判断</th><th scope="col">样片数</th><th scope="col">占比</th></tr></thead>
          <tbody>{data.map(({ label, count, percent }) => <tr key={label}><th scope="row">{label}</th><td>{count}</td><td>{percent}</td></tr>)}</tbody>
        </table>
      </Tabs.Content>
    </Tabs.Root>
  );
});
