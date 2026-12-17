import { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { Ban, BrainCircuit, CheckCircle2, Lock, RotateCcw, Sparkles } from "lucide-react";
import { Badge, CommandBlock, EmptyHint } from "./ui.jsx";

function Card({ ep, selected, fresh, onClick }) {
  return (
    <motion.button
      layout
      initial={fresh ? { opacity: 0, scale: 0.85, y: -20 } : { opacity: 0 }}
      animate={{ opacity: 1, scale: 1, y: 0 }}
      transition={fresh ? { type: "spring", stiffness: 180, damping: 16 } : { duration: 0.2 }}
      onClick={onClick}
      className={`card relative w-full p-4 text-left transition hover:border-accent/40 ${selected ? "!border-accent ring-2 ring-accent/20" : ""}`}
    >
      {fresh && (
        <span className="absolute -top-2.5 left-4">
          <Badge tone="learn" className="!bg-surface">
            <Sparkles className="h-3 w-3" /> Just learned
          </Badge>
        </span>
      )}
      <div className="flex items-center gap-2">
        <span className="text-xs font-semibold tabular-nums text-fg-3">#{String(ep.memory_no).padStart(2, "0")}</span>
        <span className="text-[13px] font-medium">{ep.incident_id}</span>
        {ep.requires_approval && <Lock className="ml-auto h-3.5 w-3.5 text-warn" />}
      </div>
      <div className="mt-2 line-clamp-2 min-h-[2.6em] text-[13px] leading-snug text-fg-2">{ep.title}</div>
      <div className="mt-3 flex flex-wrap items-center gap-1.5">
        <Badge>{ep.service}</Badge>
        {ep.source === "learned" && <Badge tone="learn">learned</Badge>}
        {ep.occurrences > 1 && <Badge tone="accent">seen {ep.occurrences}×</Badge>}
      </div>
    </motion.button>
  );
}

function Detail({ ep }) {
  return (
    <div className="card sticky top-24 p-6">
      <div className="text-xs text-fg-3">
        {ep.incident_id} · {ep.service} · {new Date(ep.timestamp).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" })}
      </div>
      <h3 className="mt-1 text-lg font-semibold leading-snug">{ep.title}</h3>
      <p className="mt-2 text-[13px] leading-relaxed text-fg-2">{ep.root_cause}</p>
      {ep.requires_approval && (
        <div className="mt-3 flex items-center gap-2 rounded-lg bg-warn/10 px-3 py-2 text-[13px] text-warn">
          <Lock className="h-3.5 w-3.5" /> {ep.approval_policy || "Requires human approval"}
        </div>
      )}
      <div className="mt-5">
        <div className="flex items-center gap-1.5 text-[13px] font-semibold text-bad">
          <Ban className="h-4 w-4" /> Failed attempts
        </div>
        {ep.failed_attempts.length === 0 && <div className="mt-1 text-[13px] text-fg-3">None recorded.</div>}
        {ep.failed_attempts.map((f, i) => (
          <div key={i} className="mt-2 text-[13px]">
            <div className="font-medium">{f.action}</div>
            <div className="text-fg-2">{f.reason}</div>
          </div>
        ))}
      </div>
      <div className="mt-5">
        <div className="mb-2 flex items-center gap-1.5 text-[13px] font-semibold text-ok">
          <CheckCircle2 className="h-4 w-4" /> Winning fix · {ep.winning_fix.duration_sec}s
        </div>
        <CommandBlock command={ep.winning_fix.command} />
      </div>
      <details className="mt-5">
        <summary className="cursor-pointer text-[13px] text-fg-3 hover:text-fg">Symptom signature (what gets embedded)</summary>
        <p className="mt-2 font-mono text-[11.5px] leading-relaxed text-fg-2">{ep.symptom_signature}</p>
      </details>
    </div>
  );
}

export default function MemoryView({ memories, lastEncoded, onReset, busy, live }) {
  const freshId = lastEncoded?.new ? lastEncoded.episode.incident_id : null;
  const [sel, setSel] = useState(null);
  useEffect(() => {
    if (!memories.find((m) => m.incident_id === sel)) setSel(freshId ?? memories[0]?.incident_id ?? null);
  }, [memories, freshId, sel]);
  const selected = memories.find((m) => m.incident_id === sel);

  return (
    <div className="mx-auto max-w-[1400px] px-6 py-8">
      <div className="flex items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">{live ? "Live episodic memory" : "Episodic memory"}</h1>
          <p className="mt-1 text-sm text-fg-2">
            {memories.length} incidents the agent remembers: what broke, what failed, and what fixed it. Stored in ChromaDB, matched by symptom similarity.
            {live && " Live mode keeps its own memory, learned only from real incidents on the live stack."}
          </p>
        </div>
        <button
          disabled={busy || (live && !memories.length)}
          onClick={onReset}
          className="flex shrink-0 items-center gap-1.5 rounded-full border border-line bg-surface px-3.5 py-1.5 text-[13px] font-medium text-fg-2 hover:text-fg disabled:opacity-40"
        >
          <RotateCcw className="h-3.5 w-3.5" /> {live ? "Clear live memory" : "Reset to seeds"}
        </button>
      </div>
      {!memories.length && (
        <EmptyHint icon={BrainCircuit} title="Nothing learned yet">
          Break the live service. When the agent fixes it, the episode lands here, and the next time the same failure happens it is recalled.
        </EmptyHint>
      )}
      <div className="mt-6 grid gap-6 lg:grid-cols-[1fr_420px]">
        <div className="grid content-start gap-4 sm:grid-cols-2 xl:grid-cols-3">
          <AnimatePresence>
            {memories.map((ep) => (
              <Card key={ep.incident_id} ep={ep} selected={ep.incident_id === sel} fresh={ep.incident_id === freshId} onClick={() => setSel(ep.incident_id)} />
            ))}
          </AnimatePresence>
        </div>
        <div>{selected && <Detail ep={selected} />}</div>
      </div>
    </div>
  );
}
