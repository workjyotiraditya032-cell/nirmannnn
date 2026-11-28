import {
  AlertTriangle,
  CheckCircle2,
  RotateCw,
  ShieldCheck,
  XCircle
} from "lucide-react";
import type { LogicalState } from "@aftershock/contracts";

export function StatusBadge({ state }: { state: LogicalState }) {
  const config: Record<
    LogicalState,
    { label: string; cls: string; Icon: typeof CheckCircle2 }
  > = {
    operational: { label: "OPERATIONAL", cls: "badge-operational", Icon: CheckCircle2 },
    degraded: { label: "DEGRADED", cls: "badge-degraded", Icon: AlertTriangle },
    unavailable: { label: "UNAVAILABLE", cls: "badge-unavailable", Icon: XCircle },
    repairing: { label: "REPAIRING", cls: "badge-repairing", Icon: RotateCw },
    recovered: { label: "RECOVERED", cls: "badge-recovered", Icon: ShieldCheck }
  };
  const { label, cls, Icon } = config[state] ?? config.operational;
  return (
    <span className={`badge ${cls}`}>
      <Icon size={12} aria-hidden="true" />
      <span>{label}</span>
    </span>
  );
}
