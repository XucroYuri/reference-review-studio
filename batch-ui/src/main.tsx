import { useEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import * as Tooltip from '@radix-ui/react-tooltip';
import { LazyMotion, domAnimation, m, useReducedMotion } from 'motion/react';
import { Toaster } from 'sonner';
import { BatchList } from './BatchList';
import { BatchReport } from './BatchReport';
import { Button, Icon } from './controls';
import { orderedNames, useBatchOrder } from './order';
import { batchLabel, loadProject, sampleLink, type WorkspaceProject } from './project';
import { SampleGallery } from './SampleGallery';

function Workspace({ project }: { project: WorkspaceProject }) {
  const ordering = useBatchOrder(project.key);
  const names = useMemo(() => orderedNames(project.batches, ordering.order), [project.batches, ordering.order]);
  const [selected, setSelected] = useState(() => project.initialSample?.batch ?? names[0]);
  const detail = useRef<HTMLHeadingElement>(null);
  const positions = useRef(new Map<string, number>());
  const focusDetails = useRef(false);
  const reduced = useReducedMotion();
  const batch = project.batches.get(selected);
  const totalMarked = useMemo(() => project.total - [...project.batches.values()].reduce((sum, group) => sum + group.counts.unmarked, 0), [project]);
  const duration = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--duration-feedback')) / 1000;

  useEffect(() => {
    if (focusDetails.current) {
      detail.current?.focus();
      focusDetails.current = false;
    }
  }, [selected]);

  function select(name: string) {
    if (name === selected) return;
    focusDetails.current = matchMedia('(max-width: 800px)').matches;
    setSelected(name);
  }

  return (
    <>
      <div className="workspace-heading">
        <h1>整理队列与批次</h1>
        <dl className="project-summary">
          <div><dt>批次</dt><dd>{project.batches.size}</dd></div>
          <div><dt>样片</dt><dd>{project.total}</dd></div>
          <div><dt>已标</dt><dd>{totalMarked}</dd></div>
        </dl>
      </div>
      {batch ? (
        <div className="workspace-grid">
          <BatchList names={names} batches={project.batches} selected={selected} onSelect={select} ordering={ordering} />
          <section className="batch-detail" aria-labelledby="detail-title">
            <m.header className="detail-heading" key={batch.name} initial={reduced ? false : { opacity: 0.65 }}
              animate={{ opacity: 1 }} transition={{ duration: reduced ? 0 : duration }}>
              <h2 id="detail-title" tabIndex={-1} ref={detail}>{batchLabel(batch.name)}</h2>
              <p>已标 <strong>{batch.samples.length - batch.counts.unmarked} / {batch.samples.length}</strong></p>
            </m.header>
            <BatchReport batch={batch} />
            <SampleGallery key={`gallery:${batch.name}`} batch={batch} entryId={project.initialSample?.id} positions={positions}
              initialIndex={positions.current.get(batch.name) ?? (project.initialSample?.batch === batch.name ? project.initialSample.index : 0)} />
          </section>
        </div>
      ) : <p className="workspace-message" role="status">这个项目还没有样片。</p>}
    </>
  );
}

function App() {
  const [project, setProject] = useState<WorkspaceProject | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, retry] = useState(0);
  useEffect(() => {
    const request = new AbortController();
    setFailed(false);
    loadProject(request.signal).then(setProject, () => { if (!request.signal.aborted) setFailed(true); });
    return () => request.abort();
  }, [attempt]);

  const id = project?.initialSample?.id;
  return (
    <LazyMotion features={domAnimation}>
      <Tooltip.Provider delayDuration={360}>
        <header className="workspace-bar">
          <nav aria-label="工作台">
            <Button asChild variant="ghost"><a href={id ? sampleLink(id) : '/'}><Icon name="chevron-left" />返回评审台</a></Button>
          </nav>
          {project?.title && <span className="project-name truncate" title={project.title}>{project.title}</span>}
        </header>
        <main className="workspace-main">
          {project ? <Workspace key={project.key} project={project} /> : (
            <>
              <h1>整理队列与批次</h1>
              <div className="workspace-message">
                <p role="status">{failed ? '项目没能打开，请确认本地服务仍在运行。' : '正在读取项目…'}</p>
                {failed && <Button onClick={() => retry(value => value + 1)}>重试</Button>}
              </div>
            </>
          )}
        </main>
        <Toaster position="bottom-right" visibleToasts={1} duration={6500} containerAriaLabel="批次排序通知"
          toastOptions={{ className: 'order-toast' }} />
      </Tooltip.Provider>
    </LazyMotion>
  );
}

createRoot(document.getElementById('batch-root')!).render(<App />);
