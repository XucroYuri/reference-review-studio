import { useCallback, useEffect, useRef, useState } from 'react';
import { arrayMove } from '@dnd-kit/sortable';
import { toast } from 'sonner';
import type { Batch } from './project';

type Order = string[] | null;
interface Change { before: Order; after: Order }

function isOrder(value: unknown): value is Order {
  return value === null || (Array.isArray(value) && value.every(name => typeof name === 'string'));
}

function readOrder(key: string): Order {
  const raw = window.StudioUI.read(key);
  try {
    const value: unknown = raw && JSON.parse(raw);
    return isOrder(value) ? value : null;
  } catch { return null; }
}

function readUndo(key: string, order: Order): Change | null {
  try {
    const value = JSON.parse(sessionStorage.getItem(key) || 'null');
    return value && isOrder(value.before) && isOrder(value.after) && equal(value.after, order) ? value : null;
  } catch { return null; }
}

function equal(first: Order, second: Order) {
  return first === second || (first !== null && second !== null && first.length === second.length && first.every((name, i) => name === second[i]));
}

export function orderedNames(batches: Map<string, Batch>, order: Order) {
  const names = new Set(order?.filter(name => batches.has(name)));
  for (const name of batches.keys()) names.add(name);
  return [...names];
}

export function useBatchOrder(projectKey: string) {
  const key = `review-batch-order:${projectKey}`;
  const undoKey = `review-batch-undo:${projectKey}`;
  const [order, setOrder] = useState<Order>(() => readOrder(key));
  const [lastChange, setLastChange] = useState(() => readUndo(undoKey, order));
  const [toastUndo, setToastUndo] = useState(false);
  const toastVersion = useRef(0);

  const refresh = useCallback(() => {
    const current = readOrder(key);
    setOrder(current);
    setLastChange(readUndo(undoKey, current));
  }, [key, undoKey]);

  useEffect(() => {
    function changed(event: StorageEvent) {
      if (event.storageArea === localStorage && (event.key === null || event.key === key)) {
        refresh();
        toast.dismiss('batch-order');
        setToastUndo(false);
      }
    }
    window.addEventListener('storage', changed);
    return () => window.removeEventListener('storage', changed);
  }, [key, refresh]);

  function write(expected: Order, next: Order, change: Change | null) {
    if (!equal(readOrder(key), expected)) {
      refresh();
      notify('另一页面已更改批次顺序，请重新选择位置。');
      return false;
    }
    try {
      if (next === null) localStorage.removeItem(key);
      else localStorage.setItem(key, JSON.stringify(next));
    } catch {
      notify('浏览器未能保存顺序，请检查本地存储。');
      return false;
    }
    try {
      if (change) sessionStorage.setItem(undoKey, JSON.stringify(change));
      else sessionStorage.removeItem(undoKey);
    } catch { /* The current page still has its undo record in memory. */ }
    setOrder(next);
    setLastChange(change);
    return true;
  }

  function notify(message: string, change?: Change) {
    const version = ++toastVersion.current;
    setToastUndo(!!change);
    function showUndoButton() { if (toastVersion.current === version) setToastUndo(false); }
    toast(message, {
      id: 'batch-order', onAutoClose: showUndoButton, onDismiss: showUndoButton,
      action: change ? { label: '撤销', onClick: event => { event.preventDefault(); undo(change); } } : undefined,
    });
  }

  function undo(change = lastChange) {
    if (change && write(change.after, change.before, null)) notify('已撤销上一次排序');
  }

  function save(next: Order) {
    if (equal(order, next)) return;
    const change = { before: order, after: next };
    if (write(order, next, change)) {
      notify(next ? '批次顺序已保存' : '已恢复导入顺序', change);
    }
  }

  function move(names: string[], from: number, to: number) {
    if (from === to || from < 0 || to < 0 || from >= names.length || to >= names.length) return;
    save(arrayMove(names, from, to));
  }
  return { order, showUndo: !!lastChange && !toastUndo, move, undo: () => undo(), reset: () => save(null) };
}
