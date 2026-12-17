import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { Check, ChevronDown, Hand, Pencil, ShieldCheck, X, Zap } from "lucide-react";
import { CommandBlock, Stat } from "../ui.jsx";

function approvalReason(incident) {
  const specific = incident.decision?.notes.find((n) => !/^(Model assessment|Paused|AUTO)/.test(n));
  if (specific) return specific;
  if (incident.memory?.novel) return "This is a new kind of incident with no proven fix, so a human signs off the first time.";
  return "The agent rated this change as high risk.";
}

function Approval({ incident, onApprove, onReject }) {
  const a = incident.approval;
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(a.command);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    setDraft(a.command);
    setEditing(false);
    setBusy(false);
  }, [a.command]);
  const run = async (fn) => {
    setBusy(true);
    try {
      await fn();
    } catch {
      setBusy(false);
    }
  };
  return (
    <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="rounded-2xl border-2 border-warn/50 bg-warn/5 p-5">
      <div className="flex items-center gap-2 text-[15px] font-semibold">
        <Hand className="h-5 w-5 text-warn" /> Your approval is needed
      </div>
      <p className="mt-1 text-sm text-fg-2">{approvalReason(incident)}</p>
      {editing && (
        <textarea
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          rows={4}
          className="mt-3 w-full rounded-xl border border-line bg-code p-3 font-mono text-[12.5px] text-slate-100 outline-none focus:border-accent"
        />
      )}
      <div className="mt-4 flex flex-wrap gap-2">
        <button
          disabled={busy}
          onClick={() => run(() => onApprove(editing ? draft : null))}
          className="flex items-center gap-2 rounded-full bg-ok px-5 py-2 text-[13px] font-semibold text-white transition hover:opacity-90 disabled:opacity-50 dark:text-bg"
        >
          <Check className="h-4 w-4" /> {editing ? "Approve edited fix" : "Approve & run fix"}
        </button>
        <button
          disabled={busy}
          onClick={() => setEditing((e) => !e)}
          className="flex items-center gap-2 rounded-full border border-line bg-surface px-4 py-2 text-[13px] font-medium text-fg-2 hover:text-fg"
        >
          <Pencil className="h-3.5 w-3.5" /> {editing ? "Cancel edit" : "Edit command"}
        </button>
        <button
          disabled={busy}
          onClick={() => run(onReject)}
          className="flex items-center gap-2 rounded-full px-4 py-2 text-[13px] font-medium text-bad hover:bg-bad/10"
        >
          <X className="h-4 w-4" /> Reject
        </button>
      </div>
    </motion.div>
  );
}

export default function DecideStep({ incident, onApprove, onReject }) {
  const rca = incident.rca;
  const d = incident.decision;
  const [showWhy, setShowWhy] = useState(false);
  if (!rca) {
    return <div className="py-16 text-center text-sm text-fg-3">Waiting for the investigation to finish…</div>;
  }
  const auto = d?.mode === "auto";
  const command = incident.approval?.command ?? incident.approvalResult?.command ?? rca.remediation_command;
  return (
    <div className="space-y-6">
      <div>
        <div className="eyebrow">Root cause</div>
        <h2 className="mt-1 text-2xl font-semibold leading-snug tracking-tight">{rca.rca_summary}</h2>
        <p className="mt-2 max-w-3xl text-[14px] leading-relaxed text-fg-2">{rca.root_cause}</p>
      </div>

      <div className="grid grid-cols-3 gap-3">
        <Stat label="Risk" value={d?.risk_level ?? rca.risk_level} tone={(d?.risk_level ?? rca.risk_level) === "LOW" ? "ok" : "bad"} />
        <Stat label="Confidence" value={`${Math.round((d?.confidence ?? rca.confidence_score) * 100)}%`} tone="accent" />
        <Stat label="Expected time to fix" value={rca.estimated_mttr} />
      </div>

      <div>
        <div className="mb-2 flex items-center gap-2">
          <span className="eyebrow">Proposed fix</span>
          {rca.adapted_strategy && <span className="text-xs text-fg-3">adapted from memory</span>}
        </div>
        <CommandBlock command={command} title={`${rca.remediation_action_type} → ${rca.remediation_target}`} />
        {rca.avoided_pitfalls?.length > 0 && (
          <div className="mt-3 space-y-1">
            {rca.avoided_pitfalls.map((p, i) => (
              <div key={i} className="flex gap-2 text-[13px] text-fg-2">
                <X className="mt-0.5 h-3.5 w-3.5 shrink-0 text-bad" /> {p}
              </div>
            ))}
          </div>
        )}
      </div>

      {incident.approval ? (
        <Approval incident={incident} onApprove={onApprove} onReject={onReject} />
      ) : (
        d && (
          <div className={`flex items-center gap-3 rounded-xl px-4 py-3 text-[13px] ${auto ? "bg-ok/10" : "bg-surface-2"}`}>
            {auto ? <Zap className="h-4 w-4 text-ok" /> : <ShieldCheck className="h-4 w-4 text-fg-2" />}
            <span className="font-medium">
              {auto
                ? "Approved automatically: low risk, high confidence."
                : incident.approvalResult?.action === "approve"
                  ? `Approved by operator${incident.approvalResult.edited ? " (command edited)" : ""}.`
                  : incident.outcome === "rejected"
                    ? "Rejected by operator."
                    : "Requires human approval."}
            </span>
          </div>
        )
      )}

      {d && (
        <div>
          <button onClick={() => setShowWhy((s) => !s)} className="flex items-center gap-1 text-[13px] font-medium text-fg-3 hover:text-fg">
            <ChevronDown className={`h-4 w-4 transition ${showWhy ? "" : "-rotate-90"}`} /> Why this decision · evidence
          </button>
          {showWhy && (
            <div className="mt-3 grid gap-6 md:grid-cols-2">
              <div>
                <div className="eyebrow mb-2">Policy gate</div>
                <ol className="space-y-1.5 text-[13px] text-fg-2">
                  {d.notes.map((n, i) => (
                    <li key={i}>{n}</li>
                  ))}
                </ol>
              </div>
              <div>
                <div className="eyebrow mb-2">Evidence the agent cited</div>
                <ul className="space-y-1.5 text-[13px] text-fg-2">
                  {rca.evidence.map((e, i) => (
                    <li key={i}>{e}</li>
                  ))}
                </ul>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
