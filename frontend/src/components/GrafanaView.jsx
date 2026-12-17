import { ExternalLink } from "lucide-react";
import { EmptyHint } from "./ui.jsx";
import { BarChart3 } from "lucide-react";

/** The real Grafana dashboard for payment-api, embedded. Purple markers are annotations the agent wrote. */
export default function GrafanaView({ dataSource, theme }) {
  const url = dataSource?.links?.dashboard;
  if (!url) {
    return (
      <div className="mx-auto max-w-[1400px] px-6 py-6">
        <EmptyHint icon={BarChart3} title="Grafana is not reachable">
          Start the live stack with docker compose -f live/docker-compose.yml up -d --build
        </EmptyHint>
      </div>
    );
  }
  const src = `${url}&kiosk&theme=${theme}&from=now-15m&to=now`;
  return (
    <div className="mx-auto max-w-[1400px] px-6 py-5">
      <div className="mb-3 flex items-center gap-3">
        <div>
          <div className="text-[15px] font-semibold">Grafana · payment-api</div>
          <div className="text-[13px] text-fg-3">
            Live dashboard from the real LGTM stack. Purple markers are annotations the agent writes when it fixes something.
          </div>
        </div>
        <a
          href={url}
          target="_blank"
          rel="noreferrer"
          className="ml-auto flex items-center gap-1.5 rounded-full border border-line bg-surface px-3.5 py-1.5 text-[13px] font-medium text-fg-2 hover:text-fg"
        >
          Open Grafana <ExternalLink className="h-3.5 w-3.5" />
        </a>
      </div>
      <iframe key={theme} title="Grafana dashboard" src={src} className="h-[calc(100vh-200px)] min-h-[560px] w-full rounded-2xl border border-line bg-surface" />
    </div>
  );
}
