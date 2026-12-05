import { Bar, BarChart, CartesianGrid, LabelList, Rectangle, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import type { JudgmentPoint } from './BatchReport';

export default function BatchChart({ data, total }: { data: JudgmentPoint[]; total: number }) {
  return (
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
              return <div className="chart-tooltip" role="status"><strong>{point.label}</strong> {point.count} 张 · {point.percent}</div>;
            }} />
          <Bar dataKey="count" name="样片" maxBarSize={68} radius={[5, 5, 0, 0]} isAnimationActive={false} shape={<Rectangle />}>
            <LabelList dataKey="count" position="top" fill="var(--ink)" fontSize={12} offset={6} />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
