import { motion } from "framer-motion";
import { Check, Hand, X } from "lucide-react";
import { STEPS, stepStatus } from "../hooks/useAgentStream.js";

export default function Stepper({ incident, selected, onSelect }) {
  return (
    <div className="flex items-center">
      {STEPS.map((step, i) => {
        const status = stepStatus(step, incident);
        const isSel = selected === step.key;
        const reachable = status !== "idle";
        const circle = {
          idle: "border-line bg-surface text-fg-3",
          active: "border-accent bg-accent/10 text-accent",
          waiting: "border-warn bg-warn/10 text-warn",
          done: "border-ok bg-ok text-white dark:text-bg",
          failed: "border-bad bg-bad/10 text-bad",
        }[status];
        const prevDone = i > 0 && stepStatus(STEPS[i - 1], incident) === "done";
        return (
          <div key={step.key} className="flex flex-1 items-center last:flex-none">
            {i > 0 && (
              <div className="relative mx-2 h-0.5 flex-1 overflow-hidden rounded-full bg-line">
                <motion.div className="absolute inset-y-0 left-0 bg-ok" initial={false} animate={{ width: prevDone ? "100%" : "0%" }} transition={{ duration: 0.4 }} />
              </div>
            )}
            <button
              disabled={!reachable}
              onClick={() => onSelect(step.key)}
              className={`group flex items-center gap-2.5 rounded-full py-1 pl-1 pr-3 transition ${isSel ? "bg-surface-2" : "hover:bg-surface-2/60"} disabled:cursor-default disabled:hover:bg-transparent`}
            >
              <span className={`relative grid h-7 w-7 place-items-center rounded-full border-2 text-[12px] font-semibold ${circle}`}>
                {status === "done" ? <Check className="h-3.5 w-3.5" strokeWidth={3} /> : status === "failed" ? <X className="h-3.5 w-3.5" strokeWidth={3} /> : status === "waiting" ? <Hand className="h-3.5 w-3.5" /> : i + 1}
                {(status === "active" || status === "waiting") && (
                  <span className={`absolute inset-0 animate-ping rounded-full border-2 ${status === "waiting" ? "border-warn" : "border-accent"} opacity-40`} />
                )}
              </span>
              <span className={`whitespace-nowrap text-[13px] font-medium ${status === "idle" ? "text-fg-3" : isSel ? "text-fg" : "text-fg-2"}`}>{step.label}</span>
            </button>
          </div>
        );
      })}
    </div>
  );
}
