import type { ReactNode } from "react";
import { Area, CartesianGrid, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { BAND_COLOR, BAND_LABEL, SEV_COLOR, useOps } from "./store";

/** Page heading with the use-case code of the AMNEX techno-functional spec (V1 ... A3). */
export function PageHead({ code, title, sub, right }: { code: string; title: string; sub?: string; right?: ReactNode }) {
  return (
    <div className="ops-head">
      <div className="row spread">
        <h2 className="page-title">
          <span className="uc-code">{code}</span> {title}
        </h2>
        {right}
      </div>
      {sub && <div className="muted small">{sub}</div>}
    </div>
  );
}

export function SimNote({ children }: { children: ReactNode }) {
  return (
    <div className="sim-note">
      <b>SIM</b> {children}
    </div>
  );
}

export function BandChip({ band, text }: { band: string; text?: string }) {
  return (
    <span className="band-chip" style={{ background: BAND_COLOR[band] ?? BAND_COLOR.unknown }}>
      {text ?? BAND_LABEL[band] ?? band}
    </span>
  );
}

export function SevChip({ sev }: { sev: string }) {
  return (
    <span className="band-chip" style={{ background: SEV_COLOR[sev] ?? "#64748b" }}>
      {sev}
    </span>
  );
}

export function StatusChip({ s }: { s: string }) {
  return <span className={`ops-status s-${s}`}>{s.replace(/_/g, " ")}</span>;
}

export function ZoneSelect({ value, onChange, level = "area", allowEmpty }: { value: string | null; onChange: (v: string) => void; level?: "area" | "all"; allowEmpty?: string }) {
  const live = useOps((s) => s.live);
  const zones: any[] = live?.zones ?? [];
  const list = zones.filter((z) => level === "all" || z.level === "area").sort((a, b) => a.name.localeCompare(b.name));
  return (
    <select value={value ?? ""} onChange={(e) => onChange(e.target.value)}>
      {allowEmpty !== undefined && <option value="">{allowEmpty}</option>}
      {list.map((z) => (
        <option key={z.zone_id} value={z.zone_id}>
          {z.name}
        </option>
      ))}
    </select>
  );
}

/**
 * Density trend of one zone: measured series, optional forecast path with its 80 % band, and the
 * Crowded / Critical threshold lines of the zone's kind.
 */
export function DensityChart({ series, path, limits, height = 170 }: { series: any[]; path?: any[]; limits?: { crowded: number; critical: number }; height?: number }) {
  const rows: any[] = series.map((p) => ({ t: p.t, clock: p.clock, density: p.density }));
  if (path?.length) {
    const last = rows[rows.length - 1];
    if (last) Object.assign(last, { f: last.density, band: [last.density, last.density] });
    const t0 = last?.t ?? 0;
    for (const p of path) rows.push({ t: t0 + p.min * 60, clock: hhmm(t0 + p.min * 60), f: p.value, band: [p.low, p.high] });
  }
  return (
    <ResponsiveContainer width="100%" height={height}>
      <ComposedChart data={rows} margin={{ top: 6, right: 8, bottom: 0, left: -18 }}>
        <CartesianGrid stroke="#eef1f5" />
        <XAxis dataKey="clock" tick={{ fontSize: 10 }} minTickGap={28} />
        <YAxis tick={{ fontSize: 10 }} unit="" />
        <Tooltip formatter={(v: any) => (Array.isArray(v) ? `${v[0]?.toFixed(2)}–${v[1]?.toFixed(2)}` : Number(v).toFixed(2)) + " p/m²"} />
        {path?.length ? <Area dataKey="band" stroke="none" fill="#93c5fd" fillOpacity={0.35} isAnimationActive={false} name="80 % band" /> : null}
        <Line dataKey="density" stroke="#1d5fd6" dot={false} strokeWidth={2} isAnimationActive={false} name="measured (VA)" />
        {path?.length ? <Line dataKey="f" stroke="#7c3aed" strokeDasharray="5 3" dot={false} strokeWidth={2} isAnimationActive={false} name="forecast" /> : null}
        {limits && <ReferenceLine y={limits.crowded} stroke={BAND_COLOR.crowded} strokeDasharray="4 3" />}
        {limits && <ReferenceLine y={limits.critical} stroke={BAND_COLOR.critical} strokeDasharray="4 3" />}
      </ComposedChart>
    </ResponsiveContainer>
  );
}

export function Legend() {
  return (
    <div className="row wrap small">
      {(["normal", "crowded", "critical", "unknown"] as const).map((b) => (
        <span key={b} className="row" style={{ gap: 4 }}>
          <i className="swatch" style={{ background: BAND_COLOR[b] }} /> {BAND_LABEL[b]}
        </span>
      ))}
    </div>
  );
}

export function download(url: string) {
  const a = document.createElement("a");
  a.href = url;
  a.download = "";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

export function hhmm(t: number): string {
  const m = Math.floor(t / 60);
  return `${String(Math.floor(m / 60) % 24).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}
