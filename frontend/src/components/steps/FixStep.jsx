import { CircleCheck, CircleDashed, CircleX, Loader2 } from "lucide-react";
import { CommandBlock } from "../ui.jsx";

function Row({ title, status, detail }) {
  const icon =
    status === "ok" ? <CircleCheck className="h-5 w-5 text-ok" /> : status === "bad" ? <CircleX className="h-5 w-5 text-bad" /> : status === "run" ? <Loader2 className="h-5 w-5 animate-spin text-accent" /> : <CircleDashed className="h-5 w-5 text-fg-3" />;
  return (
    <div className="flex items-start gap-3 py-3">
      {icon}
      <div>
        <div className="text-[14px] font-medium">{title}</div>
        {detail && <div className="text-[13px] text-fg-2">{detail}</div>}
      </div>
    </div>
  );
}

export default function FixStep({ incident }) {
  const ex = incident.execution;
  const running = incident.stages.execute?.status === "active";
  const cmd = incident.approvalResult?.command ?? incident.rca?.remediation_command;
  const dry = ex?.dry_run;
  const res = ex?.result;
  const applied = res?.status === "APPLIED";
  return (
    <div>
      <div className="eyebrow">Remediation</div>
      <h2 className="mt-1 text-2xl font-semibold tracking-tight">{!ex ? (running ? "Applying the fix" : "Waiting to run") : applied ? "Fix applied" : `Fix ${res.status.toLowerCase()}`}</h2>
      <div className="mt-1 text-sm text-fg-3">Runs through the infrastructure MCP tool: a dry run first, then the real change.</div>
      {cmd && (
        <div className="mt-6">
          <CommandBlock command={cmd} />
        </div>
      )}
      <div className="mt-4 divide-y divide-line">
        <Row
          title="Dry run"
          status={dry ? (dry.status === "DRY_RUN_OK" ? "ok" : "bad") : running ? "run" : "idle"}
          detail={dry ? (dry.status === "DRY_RUN_OK" ? "Validated by the API server, no errors." : dry.output?.slice(1).join(" ")) : null}
        />
        <Row
          title="Apply"
          status={res && res !== dry ? (applied ? "ok" : "bad") : dry && running ? "run" : "idle"}
          detail={res && res !== dry ? res.output?.slice(1).join(" ") : null}
        />
      </div>
    </div>
  );
}
