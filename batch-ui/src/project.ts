interface Rating {
  score: number | null;
  state: string;
}

interface ProjectItem {
  id: string;
  title?: string;
  role?: string;
  batch?: string | null;
  recheck?: boolean;
}

interface ProjectPayload {
  title: string;
  project_key: string;
  items: ProjectItem[];
  ratings: Record<string, { preference?: Rating; likeness?: Rating; aesthetic?: Rating }>;
}

export const judgments = [
  { key: 'yes', label: '像', color: 'var(--yes)' },
  { key: 'no', label: '不像', color: 'var(--no)' },
  { key: 'undecided', label: '已标待定', color: 'var(--amber)' },
  { key: 'unmarked', label: '未判断', color: 'var(--muted)' },
  { key: 'recheck', label: '待复核', color: 'var(--accent)' },
] as const;

type Judgment = typeof judgments[number]['key'];

export interface Sample {
  id: string;
  title: string;
  role?: string;
  recheck?: boolean;
}

export interface Batch {
  name: string;
  counts: Record<Judgment, number>;
  samples: Sample[];
  firstRecheck?: number;
  firstUnmarked?: number;
}

export interface WorkspaceProject {
  title: string;
  key: string;
  total: number;
  marked: number;
  batches: Map<string, Batch>;
  initialSample?: { id: string; batch: string; index: number };
}

export function batchLabel(name: string) {
  return name || '未分批';
}

export function sampleLink(id: string) {
  return `/?item=${encodeURIComponent(id)}`;
}

function judgmentOf(rows?: ProjectPayload['ratings'][string]): Judgment {
  const level = window.StudioUI.preferenceLevel(rows?.preference, rows?.likeness, rows?.aesthetic);
  if (level === 1 || level === 2) return 'yes';
  if (level === 4 || level === 5) return 'no';
  return level === 3 ? 'undecided' : 'unmarked';
}

declare global {
  interface Window {
    StudioUI: {
      read(key: string, storage?: Storage): string | null;
      preferenceLevel(preference?: Rating, likeness?: Rating, aesthetic?: Rating): number | null;
    };
  }
}

let snapshot: { body: string; project: WorkspaceProject } | undefined;

export async function loadProject(signal: AbortSignal): Promise<WorkspaceProject> {
  const response = await fetch('/api/project?view=batches', { signal, cache: 'no-store' });
  if (!response.ok) throw new Error('项目读取失败');
  const body = await response.text();
  signal.throwIfAborted();
  if (body === snapshot?.body) return snapshot.project;
  const project: ProjectPayload = JSON.parse(body);
  if (!project.project_key || !Array.isArray(project.items)) throw new Error('项目数据不完整');
  const previous = snapshot?.project.key === project.project_key ? snapshot.project : undefined;
  const queryId = previous ? previous.initialSample?.id : new URLSearchParams(location.search).get('item');
  const cursorKey = `review-cursor:${project.project_key}`;
  const savedId = previous ? null : window.StudioUI.read(cursorKey);
  let tabId: string | null = null;
  if (!previous) {
    try { tabId = window.StudioUI.read(`${cursorKey}:tab`, sessionStorage); } catch { /* Storage access can be restricted. */ }
  }
  const batches = new Map<string, Batch>();
  let fromLink: WorkspaceProject['initialSample'];
  let fromTab: WorkspaceProject['initialSample'];
  let fromCursor: WorkspaceProject['initialSample'];
  let marked = 0;
  for (const item of project.items) {
    const name = item.batch ?? '';
    let batch = batches.get(name);
    if (!batch) {
      batch = { name, counts: { yes: 0, no: 0, undecided: 0, unmarked: 0, recheck: 0 }, samples: [] };
      batches.set(name, batch);
    }
    if (item.id === queryId) fromLink = { id: item.id, batch: name, index: batch.samples.length };
    if (item.id === tabId) fromTab = { id: item.id, batch: name, index: batch.samples.length };
    if (item.id === savedId) fromCursor = { id: item.id, batch: name, index: batch.samples.length };
    const judgment = item.recheck ? 'recheck' : judgmentOf(project.ratings?.[item.id]);
    batch.counts[judgment]++;
    if (judgment === 'recheck') batch.firstRecheck ??= batch.samples.length;
    else if (judgment === 'unmarked') batch.firstUnmarked ??= batch.samples.length;
    else marked++;
    batch.samples.push({ id: item.id, title: item.title || item.id, role: item.role, recheck: item.recheck });
  }
  const workspace = {
    title: project.title,
    key: project.project_key,
    total: project.items.length,
    marked,
    batches,
    initialSample: fromLink ?? fromTab ?? fromCursor,
  };
  snapshot = { body, project: workspace };
  return workspace;
}
