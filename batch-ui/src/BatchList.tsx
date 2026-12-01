import { useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { closestCenter, DndContext, KeyboardSensor, PointerSensor, useSensor, useSensors, type Announcements } from '@dnd-kit/core';
import { SortableContext, sortableKeyboardCoordinates, useSortable, verticalListSortingStrategy } from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import * as Dialog from '@radix-ui/react-dialog';
import { Command } from 'cmdk';
import { useReducedMotion } from 'motion/react';
import { BorderBeam } from './BorderBeam';
import { Button, Icon } from './controls';
import { batchLabel, type Batch } from './project';
import type { useBatchOrder } from './order';

const FINDER_THRESHOLD = 8;
const dragId = (name: string) => `batch:${name}`; // The canonical empty batch also needs a nonempty sensor ID.
const dragName = (id: string | number) => String(id).slice('batch:'.length);
const instructions = { draggable: '按空格或回车拿起批次。按上下方向键调整位置，再按空格或回车放下。按 Esc 取消，也可使用上移或下移按钮。' };

interface RowProps {
  batch: Batch;
  position: number;
  total: number;
  selected: boolean;
  onSelect: (name: string) => void;
  onMove: (from: number, to: number) => void;
  transitionMs: number;
}

function BatchRow({ batch, position, total, selected, onSelect, onMove, transitionMs }: RowProps) {
  const label = batchLabel(batch.name);
  const { attributes, listeners, setNodeRef, setActivatorNodeRef, transform, transition, isDragging } = useSortable({
    id: dragId(batch.name), disabled: total === 1,
    transition: transitionMs ? { duration: transitionMs, easing: 'ease-out' } : null,
  });
  const style: CSSProperties = { transform: CSS.Translate.toString(transform), transition };
  return (
    <li ref={setNodeRef} style={style} className="batch-row" data-selected={selected} data-dragging={isDragging} data-batch={batch.name}>
      {total > 1 && (
        <Button variant="ghost" size="icon" className="drag-handle" ref={setActivatorNodeRef} {...attributes} {...listeners}
          aria-roledescription="可排序批次" aria-label={`拖动排序：${label}`} title={`拖动排序：${label}`}>
          <span className="grip" aria-hidden="true" />
        </Button>
      )}
      <button className="choose-batch" aria-pressed={selected} title={label} onClick={() => onSelect(batch.name)}>
        <span className="batch-name truncate"><span className="sr-only">查看批次：</span>{label}</span>
        <span className="batch-count">{batch.samples.length} 张<span> · </span>已标 {batch.samples.length - batch.counts.unmarked}</span>
      </button>
      {total > 1 && <div className="order-buttons">
        <Button variant="ghost" size="icon" aria-label={`上移：${label}`} title="上移" aria-disabled={position === 0}
          onClick={() => onMove(position, position - 1)}><Icon name="chevron-right" rotate="up" /></Button>
        <Button variant="ghost" size="icon" aria-label={`下移：${label}`} title="下移" aria-disabled={position === total - 1}
          onClick={() => onMove(position, position + 1)}><Icon name="chevron-right" rotate="down" /></Button>
      </div>}
      {isDragging && <BorderBeam />}
    </li>
  );
}

function BatchFinder({ names, onSelect }: { names: string[]; onSelect: RowProps['onSelect'] }) {
  const [open, setOpen] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        if (!event.repeat) setOpen(value => !value);
      }
    }
    window.addEventListener('keydown', shortcut);
    return () => window.removeEventListener('keydown', shortcut);
  }, []);
  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger asChild><Button variant="ghost" aria-keyshortcuts="Control+k Meta+k">查找批次</Button></Dialog.Trigger>
      <Dialog.Portal>
        <div className="finder-scrim" aria-hidden="true" />
        <Dialog.Content className="finder" aria-describedby={undefined} onOpenAutoFocus={event => {
          event.preventDefault();
          input.current?.focus();
        }}>
          <div className="finder-heading"><Dialog.Title>查找批次</Dialog.Title>
            <Dialog.Close asChild><Button size="icon" variant="ghost" aria-label="关闭查找"><Icon name="x" /></Button></Dialog.Close>
          </div>
          <Command label="查找批次" loop>
            <Command.Input ref={input} aria-label="批次名称" placeholder="输入批次名称…" autoComplete="off" />
            <Command.List label="匹配的批次">
              <Command.Empty>没有匹配的批次。</Command.Empty>
              {names.map((name, index) => <Command.Item key={name} value={`batch-${index}`} keywords={[batchLabel(name)]}
                onSelect={() => { setOpen(false); onSelect(name); }}>{batchLabel(name)}</Command.Item>)}
            </Command.List>
          </Command>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

interface ListProps {
  names: string[];
  batches: Map<string, Batch>;
  selected: string;
  onSelect: RowProps['onSelect'];
  ordering: ReturnType<typeof useBatchOrder>;
}

export function BatchList({ names, batches, selected, onSelect, ordering }: ListProps) {
  const heading = useRef<HTMLHeadingElement>(null);
  const reduced = useReducedMotion();
  const transitionMs = useMemo(() => reduced ? 0 : parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--duration-feedback')), [reduced]);
  const ids = useMemo(() => names.map(dragId), [names]);
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 5 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates, scrollBehavior: 'auto' }));
  const announcements = useMemo<Announcements>(() => {
    function positionOf(id: string | number) { return names.indexOf(dragName(id)) + 1; }
    return {
      onDragStart: ({ active }) => `已拿起${batchLabel(dragName(active.id))}，第 ${positionOf(active.id)} 个，共 ${names.length} 个批次。`,
      onDragOver: ({ over }) => over ? `目标位置，第 ${positionOf(over.id)} 个。` : '已离开批次列表。',
      onDragEnd: ({ active, over }) => over ? `${batchLabel(dragName(active.id))}已放在第 ${positionOf(over.id)} 个位置。` : '顺序未更改。',
      onDragCancel: () => '已取消移动。',
    };
  }, [names]);
  const move = (from: number, to: number) => ordering.move(names, from, to);
  return (
    <section className="order-pane" aria-labelledby="order-title">
      <header className="panel-heading"><h2 id="order-title" tabIndex={-1} ref={heading}>批次顺序</h2>{names.length >= FINDER_THRESHOLD && <BatchFinder names={names} onSelect={onSelect} />}</header>
      {names.length > 1 && ordering.order === null && <p className="order-hint">批次默认按首次出现排列。拖动手柄或点箭头可为评审队列分组排序，顺序保存在当前浏览器。</p>}
      <DndContext sensors={sensors} collisionDetection={closestCenter} accessibility={{ announcements, screenReaderInstructions: instructions }}
        onDragEnd={({ active, over }) => { if (over) move(names.indexOf(dragName(active.id)), names.indexOf(dragName(over.id))); }}>
        <SortableContext items={ids} strategy={verticalListSortingStrategy}>
          <ol className="batch-list" aria-label="批次顺序">
            {names.map((name, index) => <BatchRow key={name} batch={batches.get(name)!} position={index} total={names.length}
              selected={selected === name} onSelect={onSelect} onMove={move} transitionMs={transitionMs} />)}
          </ol>
        </SortableContext>
      </DndContext>
      {(ordering.showUndo || ordering.order !== null) && <div className="order-footer">
        {ordering.showUndo && <Button onClick={() => { ordering.undo(); heading.current?.focus(); }}><Icon name="rotate-ccw" />撤销排序</Button>}
        {ordering.order !== null && <Button variant="ghost" onClick={() => { ordering.reset(); heading.current?.focus(); }}>恢复导入顺序</Button>}
      </div>}
    </section>
  );
}
