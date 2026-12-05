import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { BatchList } from './BatchList';
import { BatchReport } from './BatchReport';
import { Button, Icon } from './controls';
import { orderedNames, useBatchOrder } from './order';
import { batchLabel, loadProject, sampleLink, type WorkspaceProject } from './project';
import { SampleGallery } from './SampleGallery';

function Workspace({ project }: { project: WorkspaceProject }) {
  const ordering = useBatchOrder(project.key, project.batches);
  const names = useMemo(() => orderedNames(project.batches, ordering.order), [project.batches, ordering.order]);
  const preferredBatch = () => project.initialSample?.batch
    ?? names.find(name => project.batches.get(name)?.firstRecheck !== undefined)
    ?? names.find(name => project.batches.get(name)?.firstUnmarked !== undefined)
    ?? names[0];
  const [choice, setSelected] = useState(preferredBatch);
  const selected = project.batches.has(choice) ? choice : preferredBatch();
  const detail = useRef<HTMLHeadingElement>(null);
  const positions = useRef(new Map<string, number>());
  const focusDetails = useRef(false);
  const batch = project.batches.get(selected);

  useLayoutEffect(() => {
    if (focusDetails.current) {
      detail.current?.focus();
      focusDetails.current = false;
    }
  }, [selected]);

  const select = useCallback((name: string, focus = false) => {
    if (focus || matchMedia('(max-width: 800px)').matches) {
      if (detail.current?.dataset.batch === name) detail.current.focus();
      else focusDetails.current = true;
    }
    setSelected(name);
  }, []);

  return (
    <>
      <div className="workspace-heading">
        <h1 id="workspace-title" tabIndex={-1}>整理队列与批次</h1>
        <dl className="project-summary">
          <div><dt>批次</dt><dd>{project.batches.size}</dd></div>
          <div><dt>样片</dt><dd>{project.total}</dd></div>
          <div><dt>已标</dt><dd>{project.marked}</dd></div>
        </dl>
      </div>
      {batch ? (
        <div className="workspace-grid grid grid-cols-1 items-start gap-3 wide:grid-cols-[minmax(300px,.36fr)_minmax(0,1fr)] wide:gap-4">
          <BatchList names={names} batches={project.batches} selected={selected} onSelect={select} ordering={ordering} />
          <section className="batch-detail" id="batch-detail" aria-labelledby="detail-title">
            <header className="detail-heading">
              <h2 id="detail-title" tabIndex={-1} ref={detail} data-batch={batch.name}>{batchLabel(batch.name)}</h2>
              <p>已标 <strong>{batch.samples.length - batch.counts.unmarked - batch.counts.recheck} / {batch.samples.length}</strong></p>
            </header>
            <a className="mobile-order-link inline-flex items-center wide:hidden" href="#order-title">返回批次顺序</a>
            <BatchReport batch={batch} />
            <SampleGallery batch={batch} entry={project.initialSample} positions={positions} />
          </section>
        </div>
      ) : <p className="workspace-message" role="status">这个项目还没有样片。</p>}
    </>
  );
}

interface Load { project: WorkspaceProject | null; failed: boolean; retrying: boolean }

function App() {
  const [load, setLoad] = useState<Load>({ project: null, failed: false, retrying: false });
  const retry = useRef<HTMLButtonElement>(null);
  const restoreFocus = useRef(false);
  const request = useRef<AbortController>(null);
  const refresh = useCallback(() => {
    request.current?.abort();
    const current = new AbortController();
    request.current = current;
    setLoad(previous => previous.failed ? { ...previous, retrying: true } : previous);
    loadProject(current.signal).then(project => {
      if (current.signal.aborted) return;
      request.current = null;
      restoreFocus.current = document.activeElement === retry.current;
      setLoad(previous => previous.project === project && !previous.failed ? previous : { project, failed: false, retrying: false });
    }, () => {
      if (current.signal.aborted) return;
      request.current = null;
      setLoad(previous => ({ ...previous, failed: true, retrying: false }));
    });
  }, []);

  useEffect(() => {
    let away = document.hidden;
    function leave() { away = true; }
    function resume() {
      if (!away || document.hidden) return;
      away = false;
      refresh();
    }
    function visibility() { if (document.hidden) leave(); else resume(); }
    function restore(event: PageTransitionEvent) {
      if (event.persisted) { leave(); resume(); }
    }
    refresh();
    document.addEventListener('visibilitychange', visibility);
    window.addEventListener('blur', leave);
    window.addEventListener('focus', resume);
    window.addEventListener('pageshow', restore);
    return () => {
      request.current?.abort();
      document.removeEventListener('visibilitychange', visibility);
      window.removeEventListener('blur', leave);
      window.removeEventListener('focus', resume);
      window.removeEventListener('pageshow', restore);
    };
  }, [refresh]);

  useLayoutEffect(() => {
    if (load.project && !load.failed && restoreFocus.current) {
      restoreFocus.current = false;
      document.getElementById('workspace-title')?.focus();
    }
  }, [load.project, load.failed]);

  const { project, failed, retrying } = load;
  const id = project ? project.initialSample?.id : new URLSearchParams(location.search).get('item');
  const retryButton = <Button ref={retry} aria-disabled={retrying} onClick={() => { if (!retrying) refresh(); }}>重试</Button>;
  return (
    <>
      <a className="workspace-skip" href="#workspace-main">跳到批次工作台</a>
      <header className="workspace-bar">
        <nav aria-label="工作台">
          <Button asChild variant="ghost"><a href={id ? `${sampleLink(id)}&from=batches` : '/'}><Icon name="chevron-left" />返回评审台</a></Button>
        </nav>
        {project?.title && <span className="project-name truncate" title={project.title}>{project.title}</span>}
      </header>
      <main className="workspace-main" id="workspace-main" tabIndex={-1}>
        {project ? <>
          <div className="workspace-refresh" data-failed={failed}>
            <p role="status">{failed ? retrying ? '正在更新批次…' : '未能更新批次，当前显示上次载入的数据。' : ''}</p>
            {failed && retryButton}
          </div>
          <Workspace key={project.key} project={project} />
        </> : (
          <>
            <h1>整理队列与批次</h1>
            <div className="workspace-message">
              <p role="status">{failed && !retrying ? '项目未能载入。确认本地服务仍在运行后，请重试。' : '正在读取项目…'}</p>
              {failed && retryButton}
            </div>
          </>
        )}
      </main>
    </>
  );
}

createRoot(document.getElementById('batch-root')!).render(<App />);
