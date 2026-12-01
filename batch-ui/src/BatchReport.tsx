import * as Tabs from '@radix-ui/react-tabs';
import * as InfoTooltip from '@radix-ui/react-tooltip';
import { Bar, BarChart, CartesianGrid, LabelList, Rectangle, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { Button, Icon } from './controls';
import { judgments, type Batch } from './project';

const explanation = '已标待定包含可选样片。未判断表示尚无总体标记。';

export function BatchReport({ batch }: { batch: Batch }) {
  const total = batch.samples.length;
  const data = judgments.map(({ key, color, label }) => ({ label, count: batch.counts[key], fill: color }));
  return (
    <Tabs.Root className="report" role="group" defaultValue="chart" aria-labelledby="report-title">
      <div className="panel-heading report-heading">
        <div className="report-label">
          <h3 id="report-title">判断分布</h3>
          <InfoTooltip.Root>
            <InfoTooltip.Trigger asChild>
              <Button variant="ghost" size="icon" className="report-help" aria-label="判断类别说明"><Icon name="info" /></Button>
            </InfoTooltip.Trigger>
            <InfoTooltip.Portal><InfoTooltip.Content sideOffset={6} collisionPadding={12} className="title-tooltip">{explanation}</InfoTooltip.Content></InfoTooltip.Portal>
          </InfoTooltip.Root>
        </div>
        <Tabs.List className="report-tabs" aria-label="判断分布显示方式">
          <Tabs.Trigger value="chart">图表</Tabs.Trigger><Tabs.Trigger value="table">数据表</Tabs.Trigger>
        </Tabs.List>
      </div>
      <Tabs.Content value="chart" className="report-content">
        <div className="report-chart">
          <ResponsiveContainer width="100%" height="100%" initialDimension={{ width: 320, height: 170 }}>
            <BarChart data={data} margin={{ left: 0, right: 0, top: 19, bottom: 0 }}
              accessibilityLayer title="批次判断分布" desc="用左右方向键浏览每类数量与占比，或切换到数据表。">
              <CartesianGrid vertical={false} stroke="var(--hairline)" strokeDasharray="3 5" />
              <XAxis dataKey="label" tickLine={false} axisLine={false} tickMargin={8} interval={0} tick={{ fill: 'var(--muted)', fontSize: 12 }} />
              <YAxis type="number" domain={[0, total]} ticks={total > 1 ? [0, Math.floor(total / 2), total] : [0, 1]}
                width={Math.max(28, String(total).length * 8 + 9)} tickLine={false} axisLine={false} tick={{ fill: 'var(--muted)', fontSize: 11 }} />
              <Tooltip isAnimationActive={false} cursor={{ fill: 'var(--stage)' }}
                content={({ active, activeIndex }) => {
                  const point = data[Number(activeIndex)];
                  if (!active || !point) return null;
                  return <div className="chart-tooltip" role="status"><strong>{point.label}</strong> {point.count} 张 · {percent(point.count, total)}</div>;
                }} />
              <Bar dataKey="count" name="样片" maxBarSize={68} radius={[5, 5, 0, 0]} isAnimationActive={false} shape={<Rectangle />}>
                <LabelList dataKey="count" position="top" fill="var(--ink)" fontSize={12} offset={6} />
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      </Tabs.Content>
      <Tabs.Content value="table" className="report-content">
        <table className="report-table">
          <caption className="sr-only">{explanation}</caption>
          <thead><tr><th scope="col">判断</th><th scope="col">样片数</th><th scope="col">占比</th></tr></thead>
          <tbody>{data.map(({ label, count }) => <tr key={label}><th scope="row">{label}</th><td>{count}</td><td>{percent(count, total)}</td></tr>)}</tbody>
        </table>
      </Tabs.Content>
    </Tabs.Root>
  );
}

function percent(count: number, total: number) {
  return `${Math.round(count * 1000 / total) / 10}%`;
}
