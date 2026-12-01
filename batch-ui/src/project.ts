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
}

export interface WorkspaceProject {
  title: string;
  key: string;
  total: number;
  batches: Map<string, Batch>;
  initialSample?: { id: string; batch: string; index: number };
}

export function batchLabel(name: string) {
  return name || '未分批';
}

export function sampleLink(id: string) {
  return `/?item=${encodeURIComponent(id)}`;
}

function derivedPreference(rows?: ProjectPayload['ratings'][string]): number | null {
  const level = rows?.preference?.score;
  if (level != null && Number.isInteger(level) && level >= 1 && level <= 5) return level;
  const likeness = rows?.likeness;
  if (!likeness || likeness.state === 'pending') return likeness ? 3 : null;
  if (likeness.score === 1) return rows?.aesthetic?.score === 0 ? 2 : 1;
  return rows?.aesthetic?.score === 0 ? 4 : 5;
}

function judgmentOf(rows?: ProjectPayload['ratings'][string]): Judgment {
  const level = derivedPreference(rows);
  if (level === 1 || level === 2) return 'yes';
  if (level === 4 || level === 5) return 'no';
  return level === 3 ? 'undecided' : 'unmarked';
}

declare global {
  interface Window {
    StudioUI: { read(key: string): string | null; theme(): string };
  }
}

export async function loadProject(signal: AbortSignal): Promise<WorkspaceProject> {
  const response = await fetch('/api/project', { signal, cache: 'no-store' });
  if (!response.ok) throw new Error('项目读取失败');
  const project: ProjectPayload = await response.json();
  if (!project.project_key || !Array.isArray(project.items)) throw new Error('项目数据不完整');
  const queryId = new URLSearchParams(location.search).get('item');
  const savedId = window.StudioUI.read(`review-cursor:${project.project_key}`);
  const batches = new Map<string, Batch>();
  let fromLink: WorkspaceProject['initialSample'];
  let fromCursor: WorkspaceProject['initialSample'];
  for (const item of project.items) {
    const name = item.batch ?? '';
    let batch = batches.get(name);
    if (!batch) {
      batch = { name, counts: { yes: 0, no: 0, undecided: 0, unmarked: 0 }, samples: [] };
      batches.set(name, batch);
    }
    if (item.id === queryId) fromLink = { id: item.id, batch: name, index: batch.samples.length };
    if (item.id === savedId) fromCursor = { id: item.id, batch: name, index: batch.samples.length };
    batch.counts[judgmentOf(project.ratings?.[item.id])]++;
    batch.samples.push({ id: item.id, title: item.title || item.id, role: item.role, recheck: item.recheck });
  }
  return {
    title: project.title,
    key: project.project_key,
    total: project.items.length,
    batches,
    initialSample: fromLink ?? fromCursor,
  };
}
