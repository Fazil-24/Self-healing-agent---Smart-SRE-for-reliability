import { useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { ChevronRight, X } from "lucide-react";

function ToolRow({ call }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="border-b border-line last:border-0">
      <button onClick={() => setOpen((o) => !o)} className="flex w-full items-center gap-2 py-2.5 text-left">
        <ChevronRight className={`h-3.5 w-3.5 shrink-0 text-fg-3 transition ${open ? "rotate-90" : ""}`} />
        <span className="font-mono text-[12px] text-fg">{call.tool}</span>
        <span className="rounded bg-surface-2 px-1.5 text-[10.5px] text-fg-3">{call.phase || "—"}</span>
        <span className="ml-auto text-[11px] tabular-nums text-fg-3">{call.latency_ms}ms</span>
      </button>
      {!open && <div className="-mt-1 truncate pb-2.5 pl-5.5 text-xs text-fg-2">{call.summary}</div>}
      {open && (
        <div className="space-y-2 pb-3 pl-5.5">
          <div className="text-[11px] text-fg-3">request · JSON-RPC over {call.transport}</div>
          <pre className="scroll-thin max-h-40 overflow-auto rounded-lg bg-code p-2.5 font-mono text-[11px] text-cyan-200">{JSON.stringify(call.request, null, 2)}</pre>
          <div className="text-[11px] text-fg-3">response</div>
          <pre className="scroll-thin max-h-72 overflow-auto rounded-lg bg-code p-2.5 font-mono text-[11px] text-emerald-200">{JSON.stringify(call.response, null, 2).slice(0, 5000)}</pre>
        </div>
      )}
    </div>
  );
}

export default function InspectDrawer({ open, onClose, incident }) {
  const [tab, setTab] = useState("reasoning");
  const tabs = [
    { key: "reasoning", label: "Reasoning" },
    { key: "tools", label: `MCP calls${incident ? ` · ${incident.tools.length}` : ""}` },
    { key: "timeline", label: "Timeline" },
  ];
  return (
    <AnimatePresence>
      {open && (
        <>
          <motion.div className="fixed inset-0 z-40 bg-black/20" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={onClose} />
          <motion.aside
            initial={{ x: "100%" }}
            animate={{ x: 0 }}
            exit={{ x: "100%" }}
            transition={{ type: "spring", stiffness: 320, damping: 34 }}
            className="fixed inset-y-0 right-0 z-50 flex w-[520px] max-w-full flex-col border-l border-line bg-surface"
          >
            <div className="flex items-center justify-between border-b border-line px-5 py-4">
              <div>
                <div className="text-[15px] font-semibold">Inspect</div>
                <div className="text-xs text-fg-3">Raw agent output for {incident?.id ?? "—"}</div>
              </div>
              <button onClick={onClose} className="rounded-lg p-1.5 text-fg-3 hover:bg-surface-2 hover:text-fg">
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="flex gap-1 border-b border-line px-4 py-2">
              {tabs.map((t) => (
                <button
                  key={t.key}
                  onClick={() => setTab(t.key)}
                  className={`rounded-lg px-3 py-1.5 text-[13px] font-medium ${tab === t.key ? "bg-surface-2 text-fg" : "text-fg-3 hover:text-fg"}`}
                >
                  {t.label}
                </button>
              ))}
            </div>
            <div className="scroll-thin flex-1 overflow-auto px-5 py-3">
              {!incident && <div className="py-10 text-center text-sm text-fg-3">No incident yet.</div>}
              {incident && tab === "reasoning" && (
                <div className="space-y-4">
                  {incident.turns.length === 0 && <div className="py-10 text-center text-sm text-fg-3">The agent hasn't started reasoning yet.</div>}
                  {incident.turns.map((t, i) => (
                    <div key={i}>
                      <div className="eyebrow mb-1">
                        Attempt {t.attempt} · turn {t.turn}
                      </div>
                      {t.reasoning && <pre className="whitespace-pre-wrap font-mono text-[11.5px] leading-relaxed text-fg-2">{t.reasoning}</pre>}
                      {t.narration && <div className="mt-1 text-[13px] text-fg">{t.narration}</div>}
                    </div>
                  ))}
                </div>
              )}
              {incident && tab === "tools" && incident.tools.map((c) => <ToolRow key={c.id} call={c} />)}
              {incident && tab === "timeline" && (
                <div className="space-y-1.5">
                  {incident.events.map((e, i) => (
                    <div key={i} className="flex gap-3 text-[12px]">
                      <span className="shrink-0 font-mono tabular-nums text-fg-3">{new Date(e.ts * 1000).toLocaleTimeString([], { hour12: false })}</span>
                      <span className="text-fg-2">{e.text}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </motion.aside>
        </>
      )}
    </AnimatePresence>
  );
}
