import { useEffect, useReducer } from "react";
import { API_BASE } from "../lib/api.js";

const initial = { connected: false, incident: null, lastEncoded: null, memoryVersion: 0, pendingFault: null };

function blankIncident(e) {
  return {
    id: e.incident_id,
    scenario: e.data.scenario,
    label: e.data.label,
    alert: e.data.alert,
    startedAt: e.ts,
    endedAt: null,
    stages: {},
    tools: [],
    events: [],
    turns: [], // investigation agent turns: {turn, attempt, narration, reasoning, tools[]}
    signature: null,
    memory: null,
    rca: null,
    rcaMeta: null,
    attempt: 0,
    decision: null,
    approval: null,
    approvalResult: null,
    execution: null,
    verification: null,
    failedVerifications: [],
    encoded: null,
    outcome: "running",
    outcomeData: null,
  };
}

function describe(e) {
  const d = e.data;
  switch (e.type) {
    case "stage":
      return `${d.stage} → ${d.status}${d.detail ? ` · ${d.detail}` : ""}`;
    case "tool_call":
      return `${d.tool} · ${d.summary ?? (d.ok ? "ok" : "error")} · ${d.latency_ms}ms`;
    case "agent_turn":
      return `agent turn ${d.turn} (attempt ${d.attempt})`;
    case "memory_result":
      return d.novel ? "memory: novel incident" : `memory: ${Math.round(d.similarity * 100)}% match ${d.episode.incident_id}`;
    case "rca":
      return `RCA by ${d.meta.engine}/${d.meta.model} in ${d.meta.latency_ms}ms`;
    case "decision":
      return `gate: ${d.mode.toUpperCase()} · ${d.risk_level} · ${Math.round(d.confidence * 100)}%`;
    case "approval_required":
      return "waiting for human approval";
    case "approval_resolved":
      return `approval: ${d.action} by ${d.by}${d.edited ? " (edited)" : ""}`;
    case "execution":
      return `execution: ${d.result.status}`;
    case "verification":
      return `verification: ${d.healed ? "healed" : "not healed"}`;
    case "memory_encoded":
      return d.new ? `new memory #${d.episode.memory_no}` : `reinforced ${d.episode.incident_id}`;
    case "log":
      return d.message;
    default:
      return e.type.replaceAll("_", " ");
  }
}

function updateLastTurn(turns, fn) {
  if (!turns.length) return turns;
  const copy = turns.slice();
  copy[copy.length - 1] = fn(copy[copy.length - 1]);
  return copy;
}

function reducer(state, action) {
  if (action.type === "_connected") return { ...state, connected: action.value };
  const e = action;
  if (e.type === "memory_reset") return { ...state, memoryVersion: state.memoryVersion + 1, lastEncoded: null };
  if (e.type === "mode_changed") return { ...state, incident: null, pendingFault: null, memoryVersion: state.memoryVersion + 1 };
  if (e.type === "fault_injected") return e.replay ? state : { ...state, pendingFault: { ...e.data, at: e.ts } };
  if (e.type === "incident_started") {
    const inc = blankIncident(e);
    inc.live = Boolean(e.data.live);
    inc.events = [{ ts: e.ts, type: e.type, text: `${e.incident_id} opened: ${e.data.alert.summary}` }];
    if (state.pendingFault && inc.live) inc.detectedAfter = e.ts - state.pendingFault.at;
    return { ...state, incident: inc, pendingFault: null };
  }
  const inc = state.incident;
  if (!inc || inc.id !== e.incident_id) return state;

  const d = e.data;
  const next = { ...inc };
  if (e.type !== "thought") next.events = [...inc.events, { ts: e.ts, type: e.type, text: describe(e) }].slice(-500);
  let extra = {};

  switch (e.type) {
    case "stage":
      next.stages = { ...inc.stages, [d.stage]: d };
      break;
    case "agent_turn":
      next.turns = [...inc.turns, { turn: d.turn, attempt: d.attempt, narration: "", reasoning: "", tools: [] }];
      break;
    case "thought":
      next.turns = updateLastTurn(inc.turns, (t) =>
        d.kind === "reasoning" ? { ...t, reasoning: (t.reasoning + d.text).slice(-8000) } : { ...t, narration: t.narration + d.text }
      );
      break;
    case "tool_call": {
      const call = { ...d, id: e.id, ts: e.ts };
      next.tools = [...inc.tools, call];
      if (d.phase === "investigate") next.turns = updateLastTurn(inc.turns, (t) => ({ ...t, tools: [...t.tools, call] }));
      break;
    }
    case "telemetry":
      next.signature = d.signature;
      break;
    case "memory_result":
      next.memory = d;
      break;
    case "rca":
      next.rca = d.result;
      next.rcaMeta = d.meta;
      next.attempt = d.attempt;
      next.execution = null;
      break;
    case "decision":
      next.decision = d;
      break;
    case "approval_required":
      next.approval = d;
      break;
    case "approval_resolved":
      next.approval = null;
      next.approvalResult = d;
      break;
    case "execution":
      next.execution = d;
      break;
    case "verification":
      next.verification = d;
      if (!d.healed) next.failedVerifications = [...inc.failedVerifications, { ...d, command: inc.execution?.result?.command, output: inc.execution?.result?.output }];
      break;
    case "memory_encoded":
      next.encoded = d;
      extra = { lastEncoded: { ...d, at: e.ts }, memoryVersion: state.memoryVersion + 1 };
      break;
    case "incident_resolved":
    case "incident_failed":
    case "incident_rejected":
      next.outcome = { incident_resolved: "resolved", incident_failed: "failed", incident_rejected: "rejected" }[e.type];
      next.outcomeData = d;
      next.endedAt = e.ts;
      next.approval = null;
      break;
    default:
      break;
  }
  return { ...state, ...extra, incident: next };
}

export function useAgentStream() {
  const [state, dispatch] = useReducer(reducer, initial);

  useEffect(() => {
    const es = new EventSource(`${API_BASE}/api/stream`);
    es.onopen = () => dispatch({ type: "_connected", value: true });
    es.onerror = () => dispatch({ type: "_connected", value: false });
    es.onmessage = (msg) => {
      try {
        dispatch(JSON.parse(msg.data));
      } catch {
        /* ignore malformed frames */
      }
    };
    return () => es.close();
  }, []);

  return state;
}

/* ---- step model shared by the stepper and the focus view ---- */

export const STEPS = [
  { key: "detect", label: "Detect", stages: ["detect", "telemetry"] },
  { key: "recall", label: "Recall", stages: ["memory"] },
  { key: "investigate", label: "Investigate", stages: ["investigate"] },
  { key: "decide", label: "Decide", stages: ["gate"] },
  { key: "fix", label: "Fix", stages: ["execute"] },
  { key: "learn", label: "Verify & learn", stages: ["verify", "learn"] },
];

export function stepStatus(step, incident) {
  const s = step.stages.map((k) => incident?.stages?.[k]?.status).filter(Boolean);
  if (!s.length) return "idle";
  if (s.includes("waiting")) return "waiting";
  if (s.includes("active")) return "active";
  if (s.includes("failed")) return "failed";
  if (s.length === step.stages.length && s.every((x) => x === "done")) return "done";
  return incident.outcome === "running" ? "active" : "done";
}

export function currentStep(incident) {
  if (!incident) return "detect";
  let last = "detect";
  for (const st of STEPS) {
    const s = stepStatus(st, incident);
    if (s === "active" || s === "waiting") return st.key;
    if (s !== "idle") last = st.key;
  }
  return last;
}
