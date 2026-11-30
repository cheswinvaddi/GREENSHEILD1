"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Panel } from "@/components/ui/panel";

export interface DistributionDatum {
  label: string;
  area_km2: number;
  color: string;
}

export function DistributionChart({
  title,
  description,
  data,
  rotateLabels = false,
}: {
  title: string;
  description: string;
  data: DistributionDatum[];
  rotateLabels?: boolean;
}) {
  return (
    <Panel title={title} description={description}>
      {data.length === 0 ? (
        <p className="py-12 text-center text-sm text-slate-500">
          Distribution values are not available from the API.
        </p>
      ) : (
        <div className="h-[280px] w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data} margin={{ top: 8, right: 12, bottom: 4, left: 0 }}>
              <CartesianGrid stroke="#e8eeea" strokeDasharray="3 4" vertical={false} />
              <XAxis
                angle={rotateLabels ? -38 : 0}
                axisLine={false}
                dataKey="label"
                interval={0}
                height={rotateLabels ? 76 : 30}
                textAnchor={rotateLabels ? "end" : "middle"}
                tickMargin={rotateLabels ? 16 : 6}
                tick={{ fill: "#64748b", fontSize: 11 }}
                tickLine={false}
              />
              <YAxis
                axisLine={false}
                tick={{ fill: "#64748b", fontSize: 11 }}
                tickLine={false}
                width={48}
              />
              <Tooltip
                formatter={(value) => [
                  `${Number(value).toLocaleString("en-IN", {
                    maximumFractionDigits: 2,
                  })} km²`,
                  "Area",
                ]}
                contentStyle={{
                  border: "1px solid #dce5df",
                  borderRadius: 12,
                  boxShadow: "0 8px 24px rgba(15,23,42,.08)",
                }}
              />
              <Bar dataKey="area_km2" radius={[6, 6, 0, 0]}>
                {data.map((entry) => (
                  <Cell fill={entry.color} key={entry.label} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </Panel>
  );
}

export function TrendChart({
  title,
  description,
  data,
  dataKey,
  color,
  unit,
}: {
  title: string;
  description: string;
  data: Array<{ date: string; value: number }>;
  dataKey: string;
  color: string;
  unit: string;
}) {
  return (
    <Panel title={title} description={description}>
      {data.length === 0 ? (
        <p className="py-12 text-center text-sm text-slate-500">
          No scene values are available.
        </p>
      ) : (
        <div className="h-[250px] w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={data} margin={{ top: 8, right: 8, bottom: 4, left: 0 }}>
              <CartesianGrid stroke="#e8eeea" strokeDasharray="3 4" vertical={false} />
              <XAxis
                axisLine={false}
                dataKey="date"
                tick={{ fill: "#64748b", fontSize: 11 }}
                tickLine={false}
              />
              <YAxis
                axisLine={false}
                tick={{ fill: "#64748b", fontSize: 11 }}
                tickLine={false}
                width={48}
              />
              <Tooltip
                formatter={(value) => [`${Number(value).toFixed(2)} ${unit}`, dataKey]}
                contentStyle={{
                  border: "1px solid #dce5df",
                  borderRadius: 12,
                }}
              />
              <Bar dataKey="value" fill={color} radius={[6, 6, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      )}
    </Panel>
  );
}
