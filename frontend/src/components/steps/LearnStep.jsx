import { motion } from "framer-motion";
import { ArrowRight, BrainCircuit, CircleX, Loader2, Repeat, Sparkles } from "lucide-react";
import { fmtMetric, prettyMetric, Sparkline } from "../ui.jsx";

export default function LearnStep({ incident, onOpenMemory }) {
  const v = incident.verification;
  const enc = incident.encoded;
  const resolved = incident.outcome === "resolved";

  if (incident.outcome === "failed" || incident.outcome === "rejected") {
    return (
      <div className="flex items-start gap-4 py-4">
        <CircleX className="h-8 w-8 shrink-0 text-bad" />
        <div>
          <h2 className="text-2xl font-semibold tracking-tight">{incident.outcome === "rejected" ? "Fix rejected" : "Escalated to on-call"}</h2>
          <p className="mt-1 text-sm text-fg-2">{incident.outcomeData?.reason}</p>
        </div>
      </div>
    );
  }
  const verifying = incident.stages.verify?.status === "active";
  if (verifying) {
    return (
      <div className="space-y-5">
        <div>
          <div className="eyebrow">Verification</div>
          <h2 className="mt-1 text-2xl font-semibold tracking-tight">Watching the service recover</h2>
          <div className="mt-1 text-sm text-fg-3">
            {incident.live
              ? "Polling real Prometheus every 5 seconds. Rates use a 30s window, and the service has to stay healthy for 35 seconds, so a fix that only helps briefly (like a restart) is caught."
              : "Re-querying Mimir and Loki after the change."}
          </div>
        </div>
        <div className="flex items-center gap-4 rounded-xl border border-line p-5">
          <Loader2 className="h-5 w-5 shrink-0 animate-spin text-accent" />
          <div className="text-[14px] tabular-nums text-fg">{incident.stages.verify.detail}</div>
        </div>
      </div>
    );
  }
  if (!v) return <div className="py-16 text-center text-sm text-fg-3">Waiting for the fix to be applied…</div>;

  const series = v.series?.[v.error_metric] ?? [];
  return (
    <div className="space-y-6">
      <div>
        <div className="eyebrow">Verification</div>
        <h2 className="mt-1 text-2xl font-semibold tracking-tight">{v.healed ? "Recovered" : "The fix didn't hold"}</h2>
        <div className="mt-1 text-sm text-fg-3">
          {incident.live ? "Re-queried the real Prometheus and Loki after the service held steady." : "Re-queried Mimir and Loki after the change."}
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-8 rounded-xl border border-line p-5">
        <div>
          <div className="text-xs text-fg-3">{prettyMetric(v.error_metric)}</div>
          <div className="mt-1 flex items-baseline gap-3 text-3xl font-semibold tabular-nums">
            <span className="text-bad">{fmtMetric(v.error_before, v.error_unit ?? "ratio")}</span>
            <ArrowRight className="h-5 w-5 self-center text-fg-3" />
            <span className={v.healed ? "text-ok" : "text-bad"}>{fmtMetric(v.error_after, v.error_unit ?? "ratio")}</span>
          </div>
          <div className="mt-1 text-xs text-fg-3">{v.log_errors_after} errors in the logs since</div>
        </div>
        <Sparkline values={series} width={220} height={56} className={v.healed ? "text-ok" : "text-bad"} />
        {resolved && (
          <div className="ml-auto text-right">
            <div className="text-xs text-fg-3">Time to resolve</div>
            <div className="text-3xl font-semibold tabular-nums">{incident.outcomeData.mttr_sec}s</div>
          </div>
        )}
      </div>

      {enc && (
        <motion.div
          initial={{ opacity: 0, scale: 0.96, y: 10 }}
          animate={{ opacity: 1, scale: 1, y: 0 }}
          transition={{ type: "spring", stiffness: 200, damping: 18 }}
          className={`flex items-center gap-4 rounded-2xl p-5 ${enc.new ? "bg-learn/10" : "bg-accent/10"}`}
        >
          <div className={`grid h-12 w-12 shrink-0 place-items-center rounded-xl ${enc.new ? "bg-learn/15 text-learn" : "bg-accent/15 text-accent"}`}>
            {enc.new ? <Sparkles className="h-6 w-6" /> : <Repeat className="h-6 w-6" />}
          </div>
          <div className="min-w-0 flex-1">
            <div className="text-[15px] font-semibold">
              {enc.new ? `New memory learned · #${String(enc.episode.memory_no).padStart(2, "0")}` : `Memory reinforced · ${enc.episode.incident_id}`}
            </div>
            <div className="text-[13px] text-fg-2">
              {enc.new
                ? `${enc.episode.failed_attempts.length ? `Stored the winning fix and ${enc.episode.failed_attempts.length} failed attempt(s) to avoid. ` : "Stored the winning fix. "}Next time this pattern is recognised instantly.`
                : `Same failure, same fix worked again. Seen ${enc.episode.occurrences} times now, so the agent trusts it more.`}
            </div>
          </div>
          <button onClick={onOpenMemory} className="flex shrink-0 items-center gap-1.5 rounded-full border border-line bg-surface px-4 py-2 text-[13px] font-medium hover:border-accent/40">
            <BrainCircuit className="h-4 w-4" /> View memory
          </button>
        </motion.div>
      )}
    </div>
  );
}
