import { memo, useEffect, useLayoutEffect, useRef, useState, type RefObject } from 'react';
import useEmblaCarousel from 'embla-carousel-react';
import { Button, Icon } from './controls';
import { prefersReducedMotion, revealPreviews, useReducedMotion } from './motion';
import { sampleLink, type Batch, type Sample, type WorkspaceProject } from './project';

const PAGE_SIZE = 12;
const carouselOptions = { align: 'start' as const, watchSlides: false };

const Preview = memo(function Preview({ sample, current, position, total, visible }: {
  sample: Sample; current: boolean; position: number; total: number; visible: boolean;
}) {
  const [failure, setFailure] = useState<'failed' | 'retrying' | null>(null);
  const [attempt, setAttempt] = useState(0);
  const retry = useRef<HTMLButtonElement>(null);
  const link = useRef<HTMLAnchorElement>(null);
  const thumbnail = `/thumb/${encodeURIComponent(sample.id)}/output`;
  return (
    <div className="preview" role="group" inert={!visible} aria-label={`第 ${position} 张，共 ${total} 张`}>
      <div className="preview-image" data-current={current}>
        <img src={attempt ? `${thumbnail}?retry=${attempt}` : thumbnail} hidden={failure !== null} alt="" width={320} height={240}
          loading={attempt ? 'eager' : 'lazy'} decoding="async" draggable={false}
          onError={() => setFailure('failed')} onLoad={() => {
            if (document.activeElement === retry.current) link.current?.focus({ preventScroll: true });
            setFailure(null);
          }} />
        {failure && <div className="preview-failure">
          <span>{failure === 'failed' ? '缩略图不可用' : '正在载入缩略图…'}</span>
          <Button ref={retry} aria-label={`重试缩略图：${sample.title}`} aria-disabled={failure === 'retrying'} onClick={() => {
            if (failure === 'retrying') return;
            setFailure('retrying');
            setAttempt(value => value + 1);
          }}>重试缩略图</Button>
        </div>}
      </div>
      <div className="preview-meta">
        <span className="clipped-title truncate" title={sample.title}>{sample.title}</span>
        {(sample.role || current || sample.recheck) && <small>
          {[sample.role, current && '当前样片', sample.recheck && '待复核'].filter(Boolean).join(' · ')}
        </small>}
        <Button asChild variant="ghost" className="open-preview">
          <a ref={link} href={sampleLink(sample.id)} aria-label={`打开样片：${sample.title}`} aria-current={current ? 'true' : undefined}>打开样片<Icon name="chevron-right" /></a>
        </Button>
      </div>
    </div>
  );
});

interface GalleryProps {
  batch: Batch;
  entry: WorkspaceProject['initialSample'];
  positions: RefObject<Map<string, number>>;
}

export const SampleGallery = memo(function SampleGallery({ batch, entry, positions }: GalleryProps) {
  const reduced = useReducedMotion();
  const [pageChoice, setPageChoice] = useState<{ batch: Batch; page: number }>();
  const preferred = entry?.batch === batch.name ? entry.index : batch.firstRecheck ?? batch.firstUnmarked ?? 0;
  const total = batch.samples.length;
  const pageCount = Math.ceil(total / PAGE_SIZE);
  const resumeIndex = Math.min(total - 1, positions.current.get(batch.name) ?? preferred);
  const page = pageChoice?.batch === batch ? pageChoice.page : Math.floor(resumeIndex / PAGE_SIZE);
  const start = page * PAGE_SIZE;
  const samples = batch.samples.slice(start, start + PAGE_SIZE);
  const slideIds = JSON.stringify(samples.map(sample => sample.id));
  const [nav, setNav] = useState({ prev: false, next: false, visible: [preferred % PAGE_SIZE] });
  const [viewport, embla] = useEmblaCarousel(carouselOptions);
  const track = useRef<HTMLDivElement>(null);
  const layout = useRef<{ batchName: string; start: number; slideIds: string } | null>(null);
  const lastPreview = useRef({ batchName: batch.name, start });

  // The committed page is the source of truth for Embla's slides and snap index.
  useLayoutEffect(() => {
    if (!embla) return;
    const index = Math.min(total - 1, positions.current.get(batch.name) ?? preferred);
    const snap = index >= start && index < start + PAGE_SIZE ? index - start : 0;
    const previous = layout.current;
    layout.current = { batchName: batch.name, start, slideIds };
    if (previous && (previous.slideIds !== slideIds || previous.batchName !== batch.name)) embla.reInit({ startIndex: snap });
    else if (!previous && snap) embla.scrollTo(snap, true);
    if (!positions.current.has(batch.name) || (previous?.batchName === batch.name && previous.start !== start)) {
      positions.current.set(batch.name, start + snap);
    }

    const update = () => {
      const prev = embla.canScrollPrev();
      const next = embla.canScrollNext();
      const inView = embla.slidesInView();
      const visible = inView.length ? inView : [embla.selectedScrollSnap()];
      setNav(old => old.prev === prev && old.next === next && old.visible.length === visible.length
        && old.visible.every((value, i) => value === visible[i]) ? old : { prev, next, visible });
    };
    const remember = () => {
      positions.current.set(batch.name, start + embla.selectedScrollSnap());
      update();
    };
    const settle = () => { if (prefersReducedMotion()) embla.scrollTo(embla.selectedScrollSnap(), true); };
    embla.on('select', remember).on('slidesInView', update).on('reInit', update).on('pointerUp', settle);
    update();
    return () => { embla.off('select', remember).off('slidesInView', update).off('reInit', update).off('pointerUp', settle); };
  }, [embla, batch.name, preferred, positions, slideIds, start, total]);

  useEffect(() => {
    if (reduced && embla) embla.scrollTo(embla.selectedScrollSnap(), true);
  }, [embla, reduced]);

  useEffect(() => {
    const changed = lastPreview.current.batchName !== batch.name || lastPreview.current.start !== start;
    lastPreview.current = { batchName: batch.name, start };
    if (!changed || reduced || !track.current) return;
    const animation = revealPreviews(track.current);
    return () => animation.cancel();
  }, [batch.name, start, reduced]);

  function pageBy(delta: number) {
    setPageChoice(previous => {
      const current = previous?.batch === batch ? previous.page : page;
      const target = Math.max(0, Math.min(pageCount - 1, current + delta));
      return target === current ? previous : { batch, page: target };
    });
  }

  return (
    <section className="sample-gallery" aria-labelledby="gallery-title">
      <div className="panel-heading gallery-heading">
        <div className="gallery-label"><h3 id="gallery-title">样片预览</h3>
          <span role="status" className="gallery-count">{pageCount === 1 ? `${total} 张` : `${start + 1}–${start + samples.length} / ${total} 张`}</span>
        </div>
        {(nav.prev || nav.next) && <div className="gallery-controls" role="group" aria-label="滑动预览">
          <Button size="icon" aria-label="向左浏览样片" aria-disabled={!nav.prev} onClick={() => embla?.scrollPrev(reduced)}><Icon name="chevron-left" /></Button>
          <Button size="icon" aria-label="向右浏览样片" aria-disabled={!nav.next} onClick={() => embla?.scrollNext(reduced)}><Icon name="chevron-right" /></Button>
        </div>}
      </div>
      <div className="gallery-viewport" ref={viewport}>
        <div className="gallery-track" ref={track}>
          {samples.map((sample, index) => <Preview key={sample.id} sample={sample} current={sample.id === entry?.id}
            position={start + index + 1} total={total} visible={nav.visible.includes(index)} />)}
        </div>
      </div>
      {pageCount > 1 && <div className="gallery-pages" role="group" aria-label="样片预览分页">
        <Button variant="ghost" aria-disabled={page === 0} onClick={() => pageBy(-1)}>上一页</Button>
        <span>第 {page + 1} / {pageCount} 页</span>
        <Button variant="ghost" aria-disabled={page + 1 === pageCount} onClick={() => pageBy(1)}>下一页</Button>
      </div>}
    </section>
  );
});
