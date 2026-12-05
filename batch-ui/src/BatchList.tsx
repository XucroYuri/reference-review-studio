import { lazy, memo, Suspense, useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { closestCenter, DndContext, KeyboardCode, KeyboardSensor, PointerSensor, useSensor, useSensors,
  type Announcements, type CollisionDetection } from '@dnd-kit/core';
import { SortableContext, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import * as Dialog from '@radix-ui/react-dialog';
import { Command, defaultFilter } from 'cmdk';
import { Button, Icon } from './controls';
import { motionTiming, useReducedMotion } from './motion';
import { batchLabel, type Batch } from './project';
import type { useBatchOrder } from './order';

const FINDER_THRESHOLD = 8;
const OffscreenNotice = lazy(() => import('./OffscreenNotice').catch(() => ({ default: () => <></> })));
const dragId = (name: string) => `batch:${name}`; // The canonical empty batch also needs a nonempty sensor ID.
const dragName = (id: string | number) => String(id).slice('batch:'.length);
const instructions = { draggable: '按空格或回车拿起批次。按上下方向键调整位置，再按空格或回车放下。按 Esc 或 Tab 取消，也可使用上移或下移按钮。' };
const keyboardCodes = { start: [KeyboardCode.Space, KeyboardCode.Enter], end: [KeyboardCode.Space, KeyboardCode.Enter],
  cancel: [KeyboardCode.Esc, KeyboardCode.Tab] };
const pointerOptions = { activationConstraint: { distance: 5 } };
const keyboardOptions = { keyboardCodes, coordinateGetter: sortableKeyboardCoordinates, scrollBehavior: 'auto' as const };
const filterBatches: typeof defaultFilter = (_id, search, keywords) => defaultFilter(keywords?.[0] ?? '', search);

function outsideList(x: number, y: number, bounds?: DOMRect) {
  return bounds && (x < bounds.left || x > bounds.right || y < bounds.top || y > bounds.bottom);
}

type SelectBatch = (name: string, focusDetails?: boolean) => void;
type Ordering = ReturnType<typeof useBatchOrder>;
interface RowActionsProps {
  batch: Batch;
  first: boolean;
  last: boolean;
  selected: boolean;
  onSelect: SelectBatch;
  onMove: Ordering['move'];
}

const RowActions = memo(function RowActions({ batch, first, last, selected, onSelect, onMove }: RowActionsProps) {
  const { name, samples, counts } = batch;
  const label = batchLabel(name);
  return (
    <>
      <button className="choose-batch" aria-pressed={selected} aria-controls="batch-detail" title={label} onClick={() => onSelect(name)}>
        <span className="batch-name truncate"><span className="sr-only">查看批次：</span>{label}</span>
        <span className="batch-count">{samples.length} 张，已标 {samples.length - counts.unmarked - counts.recheck}</span>
      </button>
      {!(first && last) && <div className="order-buttons">
        <Button variant="ghost" size="icon" aria-label={`上移：${label}`} title="上移" aria-disabled={first}
          onClick={() => onMove(name, -1)}><Icon name="chevron-right" rotate="up" /></Button>
        <Button variant="ghost" size="icon" aria-label={`下移：${label}`} title="下移" aria-disabled={last}
          onClick={() => onMove(name, 1)}><Icon name="chevron-right" rotate="down" /></Button>
      </div>}
    </>
  );
});

interface RowProps extends RowActionsProps { transitionMs: number }

const BatchRow = memo(function BatchRow({ transitionMs, ...actions }: RowProps) {
  const { batch, first, last, selected } = actions;
  const label = batchLabel(batch.name);
  const sortable = !(first && last);
  const { attributes, listeners, setNodeRef, setActivatorNodeRef, transform, transition, isDragging, over } = useSortable({
    id: dragId(batch.name), disabled: !sortable,
    transition: transitionMs ? { duration: transitionMs, easing: 'var(--ease-standard)' } : null,
  });
  const style: CSSProperties = { transform: CSS.Translate.toString(transform), transition };
  return (
    <li ref={setNodeRef} style={style} className="batch-row" data-selected={selected} data-dragging={isDragging} data-batch={batch.name}>
      {sortable && <Button variant="ghost" size="icon" className="drag-handle" ref={setActivatorNodeRef} {...attributes} {...listeners}
        aria-roledescription="可排序批次" aria-label={`拖动排序：${label}`} title={`拖动排序：${label}`}>
        <span className="grip" aria-hidden="true" />
      </Button>}
      <RowActions {...actions} />
      {isDragging && <span className="border-beam" aria-hidden="true" data-can-drop={!!over} />}
    </li>
  );
});

const BatchFinder = memo(function BatchFinder({ names, disabled, onSelect }: { names: string[]; disabled: boolean; onSelect: SelectBatch }) {
  const [open, setOpen] = useState(false);
  const choice = useRef<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      if (disabled || event.defaultPrevented || event.isComposing) return;
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        if (!event.repeat) setOpen(value => !value);
      }
    }
    window.addEventListener('keydown', shortcut);
    return () => window.removeEventListener('keydown', shortcut);
  }, [disabled]);
  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger asChild><Button variant="ghost" disabled={disabled} aria-keyshortcuts="Control+k Meta+k">查找批次</Button></Dialog.Trigger>
      <Dialog.Portal forceMount>
        <div className="finder-scrim" data-state={open ? 'open' : 'closed'} aria-hidden="true" />
      </Dialog.Portal>
      <Dialog.Portal>
        <Dialog.Content className="finder" aria-describedby={undefined} onOpenAutoFocus={event => {
          event.preventDefault();
          input.current?.focus();
        }} onCloseAutoFocus={event => {
          if (choice.current === null) return;
          event.preventDefault();
          onSelect(choice.current, true);
          choice.current = null;
        }}>
          <div className="finder-heading"><Dialog.Title>查找批次</Dialog.Title>
            <Dialog.Close asChild><Button size="icon" variant="ghost" aria-label="关闭查找"><Icon name="x" /></Button></Dialog.Close>
          </div>
          <Command label="查找批次" filter={filterBatches} loop>
            <Command.Input ref={input} name="batch-query" aria-label="批次名称" placeholder="输入批次名称…" autoComplete="off" />
            <Command.List label="匹配的批次">
              <Command.Empty>没有匹配的批次。</Command.Empty>
              {names.map((name, index) => <Command.Item key={name} value={`batch-${index}`} keywords={[batchLabel(name)]}
                onSelect={() => { choice.current = name; setOpen(false); }}>{batchLabel(name)}</Command.Item>)}
            </Command.List>
          </Command>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
});

function OrderStatus({ notice }: { notice: Ordering['notice'] }) {
  const status = useRef<HTMLParagraphElement>(null);
  const [offscreen, setOffscreen] = useState<Ordering['notice']>();
  const close = useCallback(() => setOffscreen(undefined), []);
  useEffect(() => {
    const node = status.current;
    if (!node || !notice) return;
    const rect = node.getBoundingClientRect();
    if (document.hidden || (rect.bottom > 0 && rect.top < window.innerHeight)) {
      close();
      return;
    }
    setOffscreen(notice);
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) { close(); observer.disconnect(); }
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, [notice, close]);
  return <>
    <p ref={status} role="status" className="order-status" data-error={notice?.error}>{notice?.text}</p>
    {offscreen && offscreen === notice && <Suspense fallback={null}><OffscreenNotice text={offscreen.text} onClose={close} /></Suspense>}
  </>;
}

interface ListProps {
  names: string[];
  batches: Map<string, Batch>;
  selected: string;
  onSelect: SelectBatch;
  ordering: Ordering;
}

export function BatchList({ names, batches, selected, onSelect, ordering }: ListProps) {
  const list = useRef<HTMLOListElement>(null);
  const drag = useRef<{ keyboard: boolean; revision: number; bounds?: DOMRect; releasedOutside?: boolean } | null>(null);
  const [dragging, setDragging] = useState(false);
  const reduced = useReducedMotion();
  const transitionMs = reduced ? 0 : motionTiming().feedbackMs;
  const ids = useMemo(() => names.map(dragId), [names]);
  const sensors = useSensors(useSensor(PointerSensor, pointerOptions), useSensor(KeyboardSensor, keyboardOptions));
  const announcements = useMemo<Announcements>(() => {
    const positions = new Map(ids.map((id, index) => [id, index + 1]));
    return {
      onDragStart: ({ active }) => `已拿起${batchLabel(dragName(active.id))}，第 ${positions.get(String(active.id))} 个，共 ${names.length} 个批次。`,
      onDragOver: ({ over }) => over ? `目标位置，第 ${positions.get(String(over.id))} 个。` : '已离开批次列表。',
      onDragEnd: () => undefined, // Saving the order can fail. The status region reports the actual result.
      onDragCancel: () => '已取消移动。',
    };
  }, [ids, names.length]);
  const detectDrop = useCallback<CollisionDetection>(args => {
    const point = args.pointerCoordinates;
    if (!drag.current?.keyboard && point && outsideList(point.x, point.y, drag.current?.bounds)) return [];
    return closestCenter(args);
  }, []);

  useEffect(() => {
    if (!dragging || drag.current?.keyboard) return;
    function movedViewport(event: Event) {
      if (drag.current && event.target !== list.current) drag.current.bounds = list.current?.getBoundingClientRect();
    }
    function released(event: PointerEvent) {
      if (drag.current) drag.current.releasedOutside = outsideList(event.clientX, event.clientY, list.current?.getBoundingClientRect());
    }
    window.addEventListener('scroll', movedViewport, { capture: true, passive: true });
    window.addEventListener('pointerup', released, true);
    return () => {
      window.removeEventListener('scroll', movedViewport, true);
      window.removeEventListener('pointerup', released, true);
    };
  }, [dragging]);

  function endDrag() {
    const pickup = drag.current;
    drag.current = null;
    setDragging(false);
    return pickup;
  }

  return (
    <section className="order-pane" aria-labelledby="order-title" onKeyDown={event => {
      if (dragging || !ordering.canUndo || !event.currentTarget.contains(event.target as Node)) return;
      if ((event.ctrlKey || event.metaKey) && !event.shiftKey && !event.altKey && event.key.toLowerCase() === 'z') {
        event.preventDefault();
        if (!event.repeat) ordering.undo();
      }
    }}>
      <header className="panel-heading"><h2 id="order-title" tabIndex={-1}>批次顺序</h2>{names.length >= FINDER_THRESHOLD &&
        <BatchFinder names={names} disabled={dragging} onSelect={onSelect} />}</header>
      {names.length > 1 && <p className="order-hint">拖动手柄或使用上移、下移。顺序保存在当前浏览器。</p>}
      <DndContext sensors={sensors} collisionDetection={detectDrop} accessibility={{ announcements, screenReaderInstructions: instructions }}
        onDragStart={({ activatorEvent }) => {
          drag.current = { keyboard: activatorEvent.type === 'keydown', revision: ordering.revision, bounds: list.current?.getBoundingClientRect() };
          setDragging(true);
        }} onDragEnd={({ active, over }) => {
          const pickup = endDrag();
          if (over && pickup && !pickup.releasedOutside) ordering.move(dragName(active.id), dragName(over.id), pickup.revision);
          else ordering.announce('批次顺序未更改。');
        }} onDragCancel={endDrag}>
        <SortableContext items={ids} strategy={verticalListSortingStrategy}>
          <ol ref={list} className="batch-list" aria-label="批次顺序" data-dragging={dragging}>
            {names.map((name, index) => <BatchRow key={name} batch={batches.get(name)!} first={index === 0} last={index === names.length - 1}
              selected={selected === name} onSelect={onSelect} onMove={ordering.move} transitionMs={transitionMs} />)}
          </ol>
        </SortableContext>
      </DndContext>
      {(names.length > 1 || ordering.order !== null || ordering.canUndo) && <footer className="order-footer">
        <div className="order-footer-actions">
          <Button onClick={dragging ? undefined : ordering.undo} aria-disabled={dragging || !ordering.canUndo} aria-keyshortcuts="Control+z Meta+z">
            <Icon name="rotate-ccw" />撤销排序
          </Button>
          <Button variant="ghost" onClick={dragging ? undefined : ordering.reset} aria-disabled={dragging || ordering.order === null}>恢复导入顺序</Button>
        </div>
        <OrderStatus notice={ordering.notice} />
      </footer>}
    </section>
  );
}
