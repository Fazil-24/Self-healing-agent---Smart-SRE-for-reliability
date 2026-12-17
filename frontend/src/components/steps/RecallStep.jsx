import { motion } from "framer-motion";
import { Ban, CheckCircle2, Search, Sparkles } from "lucide-react";
import { useCountUp } from "../ui.jsx";

function Ring({ pct, tone }) {
  const shown = useCountUp(pct, 1000);
  const r = 54;
  const c = 2 * Math.PI * r;
  return (
    <div className={`relative h-36 w-36 shrink-0 ${tone}`}>
      <svg viewBox="0 0 128 128" className="-rotate-90">
        <circle cx="64" cy="64" r={r} fill="none" stroke="var(--line)" strokeWidth="8" />
        <motion.circle
          cx="64"
          cy="64"
          r={r}
          fill="none"
          stroke="currentColor"
          strokeWidth="8"
          strokeLinecap="round"
          strokeDasharray={c}
          initial={{ strokeDashoffset: c }}
          animate={{ strokeDashoffset: c * (1 - pct / 100) }}
          transition={{ duration: 1, ease: "easeOut" }}
        />
      </svg>
      <div className="absolute inset-0 grid place-items-center">
        <div className="text-center">
          <div className="text-3xl font-semibold tabular-nums text-fg">{Math.round(shown)}%</div>
          <div className="text-[11px] text-fg-3">match</div>
        </div>
      </div>
    </div>
  );
}

export default function RecallStep({ incident }) {
  const m = incident.memory;
  if (!m) {
    return (
      <div className="flex items-center gap-6 py-6">
        <div className="grid h-36 w-36 shrink-0 place-items-center rounded-full border-8 border-line">
          <Search className="h-8 w-8 animate-pulse text-accent" />
        </div>
        <div>
          <div className="eyebrow">Episodic memory</div>
          <h2 className="mt-1 text-2xl font-semibold tracking-tight">Have we seen this before?</h2>
          <div className="mt-1 text-sm text-fg-3">Comparing the symptom signature against every past incident…</div>
        </div>
      </div>
    );
  }

  if (m.novel) {
    const nearest = m.candidates[0];
    return (
      <div>
        <div className="flex items-center gap-6">
          <Ring pct={0} tone="text-learn" />
          <div>
            <div className="eyebrow">Episodic memory</div>
            <h2 className="mt-1 text-2xl font-semibold tracking-tight">Never seen before</h2>
            <p className="mt-1 max-w-xl text-sm text-fg-2">
              No past incident clears the {Math.round(m.threshold * 100)}% similarity bar
              {nearest && (
                <>
                  {" "}
                  (closest is {nearest.incident_id} at {Math.round(nearest.similarity * 100)}%)
                </>
              )}
              . The agent will investigate from first principles.
            </p>
          </div>
        </div>
        <div className="mt-6 flex items-start gap-3 rounded-xl bg-learn/10 p-4 text-[13px] text-fg-2">
          <Sparkles className="mt-0.5 h-4 w-4 shrink-0 text-learn" />
          Whatever fixes this, and anything that fails along the way, becomes a new memory. Next time it will be recognised instantly.
        </div>
      </div>
    );
  }

  const ep = m.episode;
  const fix = ep.winning_fix;
  return (
    <div>
      <div className="flex items-center gap-6">
        <Ring pct={Math.round(m.similarity * 100)} tone="text-accent" />
        <div className="min-w-0">
          <div className="eyebrow">Episodic memory</div>
          <h2 className="mt-1 text-2xl font-semibold tracking-tight">Seen this before</h2>
          <p className="mt-1 text-sm text-fg-2">
            Matches <span className="font-medium text-fg">{ep.incident_id}</span>: {ep.title}
          </p>
          <p className="mt-0.5 text-xs text-fg-3">
            {new Date(ep.timestamp).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" })}
            {ep.occurrences > 1 && ` · seen ${ep.occurrences} times`} · resolved in {Math.max(1, Math.round(ep.resolution_time_sec / 60))} min
          </p>
        </div>
      </div>

      <div className="mt-6 grid gap-4 md:grid-cols-2">
        <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.2 }} className="rounded-xl border border-bad/25 bg-bad/5 p-4">
          <div className="flex items-center gap-2 text-[13px] font-semibold text-bad">
            <Ban className="h-4 w-4" /> Don't repeat
          </div>
          <div className="mt-3 space-y-3">
            {ep.failed_attempts.length === 0 && <div className="text-[13px] text-fg-3">No failed attempts on record.</div>}
            {ep.failed_attempts.map((f) => (
              <div key={f.attempt}>
                <div className="text-[13px] font-medium text-fg">{f.action}</div>
                <div className="text-[13px] leading-snug text-fg-2">{f.reason}</div>
              </div>
            ))}
          </div>
        </motion.div>
        <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.35 }} className="rounded-xl border border-ok/25 bg-ok/5 p-4">
          <div className="flex items-center gap-2 text-[13px] font-semibold text-ok">
            <CheckCircle2 className="h-4 w-4" /> What worked
          </div>
          <div className="mt-3 text-[13px] font-medium text-fg">{fix.action}</div>
          <div className="text-[13px] text-fg-2">Fixed it in {fix.duration_sec}s. The agent will adapt this to the current evidence.</div>
        </motion.div>
      </div>
    </div>
  );
}
