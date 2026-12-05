import { useCallback, useEffect, useRef, useState } from 'react';
import { arrayMove } from '@dnd-kit/sortable';
import { batchLabel, type Batch } from './project';

type Order = string[] | null;
interface Change { before: Order; after: Order }
interface Notice { text: string; error?: boolean }
interface OrderState {
  order: Order;
  change: Change | null;
  revision: number;
  notice?: Notice;
}

function isOrder(value: unknown): value is Order {
  return value === null || (Array.isArray(value) && value.every(name => typeof name === 'string'));
}

function parseOrder(raw: string | null): Order {
  try {
    const value: unknown = raw && JSON.parse(raw);
    return isOrder(value) ? value : null;
  } catch { return null; }
}

function readUndo(key: string, order: Order): Change | null {
  try {
    const value = JSON.parse(sessionStorage.getItem(key) || 'null');
    return value && isOrder(value.before) && isOrder(value.after) && !equal(value.before, value.after)
      && equal(value.after, order) ? value : null;
  } catch { return null; }
}

function storeUndo(key: string, change: Change | null) {
  try {
    sessionStorage.removeItem(key);
    if (change) sessionStorage.setItem(key, JSON.stringify(change));
  } catch { /* Undo is still available in this page. */ }
}

function equal(first: Order, second: Order) {
  return first === second || (first !== null && second !== null && first.length === second.length && first.every((name, i) => name === second[i]));
}

export function orderedNames(batches: Map<string, Batch>, order: Order) {
  const names = new Set(order?.filter(name => batches.has(name)));
  for (const name of batches.keys()) names.add(name);
  return [...names];
}

export function useBatchOrder(projectKey: string, batches: Map<string, Batch>) {
  const key = `review-batch-order:${projectKey}`;
  const undoKey = `review-batch-undo:${projectKey}`;
  const [state, setState] = useState<OrderState>(() => {
    const order = parseOrder(window.StudioUI.read(key));
    return { order, change: readUndo(undoKey, order), revision: 0 };
  });
  const latest = useRef(state);

  const publish = useCallback((next: OrderState) => {
    latest.current = next;
    setState(next);
  }, []);

  const notice = useCallback((text: string) => publish({ ...latest.current, notice: { text } }), [publish]);

  const sync = useCallback((order: Order) => {
    storeUndo(undoKey, null);
    publish({ order, change: null, revision: latest.current.revision + 1, notice: { text: '已同步另一页面保存的批次顺序。' } });
  }, [publish, undoKey]);

  useEffect(() => {
    function changed(event: StorageEvent) {
      if (event.storageArea === localStorage && (event.key === null || event.key === key)) {
        const order = parseOrder(window.StudioUI.read(key));
        if (!equal(latest.current.order, order) || event.oldValue !== event.newValue || event.key === null) sync(order);
      }
    }
    window.addEventListener('storage', changed);
    return () => window.removeEventListener('storage', changed);
  }, [key, sync]);

  const write = useCallback((next: Order, change: Change | null, text: string) => {
    const current = latest.current;
    try {
      const saved = parseOrder(localStorage.getItem(key));
      if (!equal(saved, current.order)) {
        sync(saved);
        return;
      }
      if (next === null) localStorage.removeItem(key);
      else localStorage.setItem(key, JSON.stringify(next));
    } catch {
      publish({ ...current, notice: { text: '未能保存批次顺序。允许浏览器使用本地存储后，请重试。', error: true } });
      return;
    }
    storeUndo(undoKey, change);
    publish({ order: next, change, revision: current.revision + 1, notice: { text } });
  }, [key, publish, sync, undoKey]);

  const move = useCallback((name: string, destination: string | number, pickupRevision?: number) => {
    const { order, revision } = latest.current;
    if (pickupRevision !== undefined && pickupRevision !== revision) {
      notice('批次顺序已更改，请重新拖动。');
      return;
    }
    const names = orderedNames(batches, order);
    const from = names.indexOf(name);
    const to = typeof destination === 'number' ? from + destination : names.indexOf(destination);
    if (from < 0 || to < 0 || to >= names.length || from === to) {
      if (pickupRevision !== undefined) notice('批次顺序未更改。');
      return;
    }
    const next = arrayMove(names, from, to);
    write(next, { before: order, after: next }, `“${batchLabel(name)}”已移至第 ${to + 1} 位。`);
  }, [batches, notice, write]);

  const undo = useCallback(() => {
    const { change } = latest.current;
    if (change) write(change.before, null, '已撤销上一次排序。');
  }, [write]);

  const reset = useCallback(() => {
    const { order } = latest.current;
    if (order !== null) write(null, { before: order, after: null }, '已恢复导入顺序。');
  }, [write]);

  return { order: state.order, revision: state.revision, notice: state.notice, canUndo: !!state.change, move, undo, reset, announce: notice };
}
