import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { C, axisProps, gridProps } from "../lib/chartTheme";

// Rows are plain API records; recharts reads fields by key.
type Point = object;

export function ChartTooltip({ active, payload, label, formatter, labelPrefix }: {
  active?: boolean;
  payload?: { name?: string; value?: number; color?: string; dataKey?: string }[];
  label?: string | number;
  formatter: (v: number | null | undefined, key: string) => string;
  labelPrefix?: string;
}) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-md border border-line bg-white px-3 py-2 text-xs shadow-md">
      <div className="mb-1 font-medium text-ink">
        {labelPrefix}
        {label}
      </div>
      {payload.map((p) => (
        <div key={String(p.dataKey)} className="flex items-center gap-2 text-ink2">
          <span className="h-2 w-2 rounded-full" style={{ background: p.color }} />
          <span>{p.name}</span>
          <span className="ml-auto pl-3 font-medium tabular-nums text-ink">{formatter(p.value, String(p.dataKey))}</span>
        </div>
      ))}
    </div>
  );
}

/** Single-measure line over time. One axis, one series. */
export function TrendChart({ data, xKey, yKey, name, format, height = 200, color = C.series1, refY, refLabel }: {
  data: Point[];
  xKey: string;
  yKey: string;
  name: string;
  format: (v: number | null | undefined) => string;
  height?: number;
  color?: string;
  refY?: number | null;
  refLabel?: string;
}) {
  return (
    <div style={{ height }} aria-label={`${name} chart`} role="img">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 8, right: 12, bottom: 0, left: 0 }}>
          <CartesianGrid {...gridProps} />
          <XAxis dataKey={xKey} {...axisProps} minTickGap={24} tickFormatter={(v: string) => String(v).slice(5)} />
          <YAxis {...axisProps} width={56} tickFormatter={(v: number) => format(v)} domain={["auto", "auto"]} />
          <Tooltip content={<ChartTooltip formatter={(v) => format(v)} />} cursor={{ stroke: C.baseline }} />
          {refY != null && (
            <ReferenceLine y={refY} stroke={C.critical} strokeWidth={1}
              label={{ value: refLabel, position: "insideTopRight", fill: C.ink2, fontSize: 11 }} />
          )}
          <Line type="monotone" dataKey={yKey} name={name} stroke={color} strokeWidth={2} dot={false}
            activeDot={{ r: 4, stroke: C.surface, strokeWidth: 2 }} isAnimationActive={false} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

/** Single-series bar chart (one colour for every bar: nominal categories carry no ramp). */
export function SimpleBars({ data, xKey, yKey, name, format, height = 200, layout = "horizontal", color = C.series1 }: {
  data: Point[];
  xKey: string;
  yKey: string;
  name: string;
  format: (v: number | null | undefined) => string;
  height?: number;
  layout?: "horizontal" | "vertical";
  color?: string;
}) {
  const vertical = layout === "vertical";
  return (
    <div style={{ height }} aria-label={`${name} chart`} role="img">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} layout={vertical ? "vertical" : "horizontal"} barCategoryGap={vertical ? 4 : "18%"}
          margin={{ top: 8, right: 16, bottom: 0, left: vertical ? 8 : 0 }}>
          <CartesianGrid {...gridProps} vertical={vertical} horizontal={!vertical} />
          {vertical ? (
            <>
              <XAxis type="number" {...axisProps} tickFormatter={(v: number) => format(v)} />
              <YAxis type="category" dataKey={xKey} {...axisProps} width={150} interval={0} />
            </>
          ) : (
            <>
              <XAxis dataKey={xKey} {...axisProps} interval={0} />
              <YAxis {...axisProps} width={56} tickFormatter={(v: number) => format(v)} />
            </>
          )}
          <Tooltip content={<ChartTooltip formatter={(v) => format(v)} />} cursor={{ fill: "rgba(11,11,11,0.04)" }} />
          <Bar dataKey={yKey} name={name} fill={color} radius={vertical ? [0, 4, 4, 0] : [4, 4, 0, 0]}
            maxBarSize={36} isAnimationActive={false} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
