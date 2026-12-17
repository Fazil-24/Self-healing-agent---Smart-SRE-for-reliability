import { useEffect, useRef, useState } from "react";

export function Badge({ tone = "neutral", children, className = "" }) {
  const tones = {
    neutral: "bg-surface-2 text-fg-2 border-line",
    accent: "bg-accent/10 text-accent border-accent/25",
    ok: "bg-ok/10 text-ok border-ok/25",
    warn: "bg-warn/10 text-warn border-warn/30",
    bad: "bg-bad/10 text-bad border-bad/25",
    learn: "bg-learn/10 text-learn border-learn/25",
  };
  return (
    <span className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium ${tones[tone]} ${className}`}>
      {children}
    </span>
  );
}

export function Dot({ tone = "neutral", pulse = false }) {
  const bg = { neutral: "bg-fg-3", accent: "bg-accent", ok: "bg-ok", warn: "bg-warn", bad: "bg-bad", learn: "bg-learn" }[tone];
  return (
    <span className="relative inline-flex h-2 w-2 shrink-0">
      {pulse && <span className={`absolute inline-flex h-full w-full animate-ping rounded-full opacity-50 ${bg}`} />}
      <span className={`relative inline-flex h-2 w-2 rounded-full ${bg}`} />
    </span>
  );
}

export function Stat({ label, value, tone = "fg", sub }) {
  const color = { fg: "text-fg", ok: "text-ok", bad: "text-bad", warn: "text-warn", accent: "text-accent" }[tone];
  return (
    <div className="rounded-xl bg-surface-2 px-4 py-3">
      <div className="text-xs text-fg-3">{label}</div>
      <div className={`mt-0.5 text-lg font-semibold tabular-nums ${color}`}>{value}</div>
      {sub && <div className="text-xs text-fg-3">{sub}</div>}
    </div>
  );
}

export function useCountUp(target, duration = 900) {
  const [value, setValue] = useState(0);
  const from = useRef(0);
  useEffect(() => {
    const start = performance.now();
    const origin = from.current;
    let raf;
    const tick = (now) => {
      const p = Math.min(1, (now - start) / duration);
      const v = origin + (target - origin) * (1 - Math.pow(1 - p, 3));
      setValue(v);
      from.current = v;
      if (p < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [target, duration]);
  return value;
}

export function Sparkline({ values = [], width = 160, height = 40, className = "text-ok" }) {
  if (values.length < 2) return null;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const pts = values.map((v, i) => [(i / (values.length - 1)) * width, height - ((v - min) / span) * (height - 6) - 3]);
  const line = pts.map((p) => p.join(",")).join(" ");
  return (
    <svg width={width} height={height} className={`overflow-visible ${className}`}>
      <polyline points={`0,${height} ${line} ${width},${height}`} fill="currentColor" opacity="0.08" />
      <polyline points={line} fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />
      <circle cx={pts.at(-1)[0]} cy={pts.at(-1)[1]} r="3" fill="currentColor" />
    </svg>
  );
}

export function fmtMetric(v, unit) {
  if (v === undefined || v === null) return "—";
  if (unit === "ratio") return `${(v * 100).toFixed(v > 0 && v < 0.01 ? 2 : 1)}%`;
  if (unit === "%") return `${v}%`;
  if (unit === "ms") return v >= 1000 ? `${(v / 1000).toFixed(1)}s` : `${v}ms`;
  if (unit === "s") return `${v}s`;
  return `${v}`;
}

export function prettyMetric(name) {
  return name
    .replace(/_/g, " ")
    .replace(/\bpct\b/, "%")
    .replace(/\bp99 ms\b/, "p99")
    .replace(/\b15m\b/, "(15m)")
    .replace(/^\w/, (c) => c.toUpperCase());
}

const TOKEN = /('[^']*'|"[^"]*"|&&|\|\||\$\([^)]*\)|\s+|[^\s]+)/g;

export function CommandBlock({ command, title }) {
  let expectBin = true;
  const parts = (command.match(TOKEN) ?? []).map((tok, i) => {
    let cls = "text-slate-200";
    if (/^\s+$/.test(tok)) return <span key={i}>{tok}</span>;
    if (tok === "&&" || tok === "||") {
      cls = "text-rose-300";
      expectBin = true;
    } else if (expectBin) {
      cls = "text-cyan-300 font-semibold";
      expectBin = false;
    } else if (/^['"]/.test(tok)) cls = "text-emerald-300";
    else if (tok.startsWith("$(")) cls = "text-fuchsia-300";
    else if (tok.startsWith("-")) cls = "text-amber-300";
    else if (/^[A-Z_][A-Z0-9_]*=/.test(tok)) cls = "text-violet-300";
    return (
      <span key={i} className={cls}>
        {tok}
      </span>
    );
  });
  return (
    <div className="overflow-hidden rounded-xl bg-code">
      {title && <div className="border-b border-white/5 px-4 py-2 font-mono text-[11px] text-slate-500">{title}</div>}
      <pre className="scroll-thin max-h-48 overflow-auto whitespace-pre-wrap break-all px-4 py-3 font-mono text-[12.5px] leading-relaxed">
        <span className="select-none text-slate-600">$ </span>
        {parts}
      </pre>
    </div>
  );
}

export function EmptyHint({ icon: Icon, title, children }) {
  return (
    <div className="flex flex-col items-center justify-center py-16 text-center">
      {Icon && <Icon className="h-8 w-8 text-fg-3" strokeWidth={1.5} />}
      <div className="mt-3 text-sm font-medium text-fg-2">{title}</div>
      {children && <div className="mt-1 max-w-sm text-sm text-fg-3">{children}</div>}
    </div>
  );
}
