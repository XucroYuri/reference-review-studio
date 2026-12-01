import { useEffect, useMemo, useState, type RefObject } from 'react';
import useEmblaCarousel from 'embla-carousel-react';
import { useReducedMotion } from 'motion/react';
import { Button, Icon } from './controls';
import { sampleLink, type Batch, type Sample } from './project';

const PAGE_SIZE = 12;

function Preview({ sample, current, position, total }: { sample: Sample; current: boolean; position: number; total: number }) {
  const [broken, setBroken] = useState(false);
  return (
    <div className="preview" role="group" aria-label={`第 ${position} 张，共 ${total} 张`}>
      <div className="preview-image" data-current={current}>
        {broken ? <span><Icon name="image" />缩略图不可用</span> :
          <img src={`/thumb/${encodeURIComponent(sample.id)}/output`} alt="" loading="lazy" decoding="async" draggable={false} onError={() => setBroken(true)} />}
      </div>
      <div className="preview-meta">
        <span className="clipped-title truncate" title={sample.title}>{sample.title}</span>
        {(sample.role || current || sample.recheck) && <small>
          {[sample.role, current && '当前样片', sample.recheck && '待复核'].filter(Boolean).join(' · ')}
        </small>}
        <Button asChild variant="ghost" className="open-preview">
          <a href={sampleLink(sample.id)} aria-label={`打开样片：${sample.title}`} aria-current={current ? 'true' : undefined}>打开样片<Icon name="chevron-right" /></a>
        </Button>
      </div>
    </div>
  );
}

interface GalleryProps {
  batch: Batch;
  entryId?: string;
  initialIndex: number;
  positions: RefObject<Map<string, number>>;
}

export function SampleGallery({ batch, entryId, initialIndex, positions }: GalleryProps) {
  const reduced = useReducedMotion();
  const [firstIndex] = useState(initialIndex);
  const [page, setPage] = useState(Math.floor(firstIndex / PAGE_SIZE));
  const start = page * PAGE_SIZE;
  const total = batch.samples.length;
  const pageCount = Math.ceil(total / PAGE_SIZE);
  const samples = useMemo(() => batch.samples.slice(start, start + PAGE_SIZE), [batch, start]);
  const [nav, setNav] = useState({ prev: false, next: false });
  const options = useMemo(() => ({ align: 'start' as const, startIndex: firstIndex % PAGE_SIZE }), [firstIndex]);
  const [viewport, embla] = useEmblaCarousel(options);

  useEffect(() => {
    if (!embla) return;
    const update = () => {
      setNav({ prev: embla.canScrollPrev(), next: embla.canScrollNext() });
      positions.current.set(batch.name, start + embla.selectedScrollSnap());
    };
    const settleImmediately = () => { if (reduced) embla.scrollTo(embla.selectedScrollSnap(), true); };
    embla.on('select', update).on('reInit', update).on('pointerUp', settleImmediately);
    update();
    return () => {
      embla.off('select', update).off('reInit', update).off('pointerUp', settleImmediately);
    };
  }, [embla, batch.name, start, positions, reduced]);

  function pageBy(delta: number) {
    const next = page + delta;
    if (next < 0 || next >= pageCount) return;
    embla?.scrollTo(0, true);
    setPage(next);
  }

  return (
    <section className="sample-gallery" aria-labelledby="gallery-title">
      <div className="panel-heading gallery-heading">
        <div className="gallery-label"><h3 id="gallery-title">样片预览</h3>
          <span role="status" className="gallery-count">{pageCount === 1 ? `${total} 张` : `${start + 1}–${start + samples.length} / ${total} 张`}</span>
        </div>
        {(nav.prev || nav.next) && <div className="gallery-controls" role="group" aria-label="滑动预览">
          <Button size="icon" aria-label="向左浏览样片" aria-disabled={!nav.prev} onClick={() => embla?.scrollPrev(!!reduced)}><Icon name="chevron-left" /></Button>
          <Button size="icon" aria-label="向右浏览样片" aria-disabled={!nav.next} onClick={() => embla?.scrollNext(!!reduced)}><Icon name="chevron-right" /></Button>
        </div>}
      </div>
      <div className="gallery-viewport" ref={viewport}>
        <div className="gallery-track">
          {samples.map((sample, index) => <Preview key={sample.id} sample={sample} current={sample.id === entryId}
            position={start + index + 1} total={total} />)}
        </div>
      </div>
      {pageCount > 1 && <div className="gallery-pages" role="group" aria-label="样片预览分页">
        <Button variant="ghost" aria-disabled={page === 0} onClick={() => pageBy(-1)}>上一页</Button>
        <span>第 {page + 1} / {pageCount} 页</span>
        <Button variant="ghost" aria-disabled={page + 1 === pageCount} onClick={() => pageBy(1)}>下一页</Button>
      </div>}
    </section>
  );
}
