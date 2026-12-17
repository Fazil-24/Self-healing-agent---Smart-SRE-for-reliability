import { AnimatePresence, motion } from "framer-motion";
import { ArrowRight, BrainCircuit, Database, Hand, MemoryStick, Rocket, Sparkles, X } from "lucide-react";

export const SCENARIO_META = {
  payment_memory_leak: {
    title: "Payment API memory leak",
    blurb: "A familiar failure. The agent recalls a past incident, skips the fix that failed last time, and heals on its own.",
    tag: "Recalls memory",
    icon: BrainCircuit,
    tone: "text-accent bg-accent/10",
  },
  redis_split_brain: {
    title: "Redis split-brain",
    blurb: "Never seen before. The agent investigates from scratch, asks you to approve, and learns. Run it twice to see the difference.",
    tag: "Learns live",
    icon: Sparkles,
    tone: "text-learn bg-learn/10",
  },
  checkout_db_pool: {
    title: "Checkout DB pool exhaustion",
    blurb: "A known issue with a policy attached: terminating DB sessions needs a human's sign-off.",
    tag: "Human approval",
    icon: Hand,
    tone: "text-warn bg-warn/10",
  },
};

// Live mode: real faults in the real payment-api container. The agent is not told; Prometheus has to notice.
export const FAULT_META = {
  memory_leak: { tag: "Heap fills up", icon: MemoryStick, tone: "text-accent bg-accent/10" },
  db_pool: { tag: "Pool runs dry", icon: Database, tone: "text-warn bg-warn/10" },
  bad_release: { tag: "Errors spike", icon: Rocket, tone: "text-bad bg-bad/10" },
};

const ORDER = ["payment_memory_leak", "redis_split_brain", "checkout_db_pool", "memory_leak", "db_pool", "bad_release"];

export function ScenarioCards({ scenarios, onPick, disabled }) {
  const byKey = Object.fromEntries(scenarios.map((s) => [s.key, s]));
  return (
    <div className="grid gap-4 md:grid-cols-3">
      {ORDER.filter((k) => byKey[k]).map((k) => {
        const s = byKey[k];
        const m = s.live ? { title: s.label, blurb: s.description, ...FAULT_META[k] } : SCENARIO_META[k];
        const Icon = m.icon;
        return (
          <button
            key={k}
            disabled={disabled}
            onClick={() => onPick(k)}
            className="card group flex flex-col p-5 text-left transition hover:-translate-y-0.5 hover:border-accent/40 disabled:pointer-events-none disabled:opacity-50"
          >
            <div className={`grid h-10 w-10 place-items-center rounded-xl ${m.tone}`}>
              <Icon className="h-5 w-5" />
            </div>
            <div className="mt-4 text-[15px] font-semibold text-fg">{m.title}</div>
            <div className="mt-1.5 flex-1 text-[13px] leading-relaxed text-fg-2">{m.blurb}</div>
            <div className="mt-4 flex items-center justify-between text-[12px]">
              <span className="font-medium text-fg-3">{m.tag}</span>
              <span className="flex items-center gap-1 font-medium text-accent opacity-0 transition group-hover:opacity-100">
                {s.live ? "Break it" : "Run"} <ArrowRight className="h-3.5 w-3.5" />
              </span>
            </div>
          </button>
        );
      })}
    </div>
  );
}

export default function ScenarioModal({ open, onClose, scenarios, onPick, onReset, live, onRestore }) {
  return (
    <AnimatePresence>
      {open && (
        <motion.div
          className="fixed inset-0 z-50 grid place-items-center bg-black/40 p-6 backdrop-blur-sm"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          onMouseDown={(e) => e.target === e.currentTarget && onClose()}
        >
          <motion.div initial={{ y: 12, opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: 12, opacity: 0 }} className="w-full max-w-4xl rounded-2xl bg-bg p-6 shadow-2xl">
            <div className="mb-5 flex items-start justify-between">
              <div>
                <div className="text-lg font-semibold">{live ? "Break the live service" : "Simulate an incident"}</div>
                <div className="text-sm text-fg-2">
                  {live
                    ? "This changes the real payment-api container. Nobody tells the agent: it is paged when the Prometheus alert fires."
                    : "Pick a failure. The agent takes it from the alert to a verified fix."}
                </div>
              </div>
              <button onClick={onClose} className="rounded-lg p-1.5 text-fg-3 hover:bg-surface-2 hover:text-fg">
                <X className="h-5 w-5" />
              </button>
            </div>
            <ScenarioCards
              scenarios={scenarios}
              onPick={(k) => {
                onClose();
                onPick(k);
              }}
            />
            <div className="mt-5 flex justify-end gap-5">
              {live && (
                <button onClick={onRestore} className="text-[13px] text-fg-3 underline-offset-4 hover:text-fg hover:underline">
                  Restore payment-api to healthy (without the agent)
                </button>
              )}
              <button onClick={onReset} className="text-[13px] text-fg-3 underline-offset-4 hover:text-fg hover:underline">
                {live ? "Clear live memory" : "Reset memory to the 3 seeded incidents"}
              </button>
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
