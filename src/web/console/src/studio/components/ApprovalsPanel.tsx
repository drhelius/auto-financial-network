import { Badge, Button, Caption1, Input, Text } from "@fluentui/react-components";
import { useState } from "react";
import type { Approval } from "../../contracts";
import { agentColors, palette } from "../../shared/theme";
import { api } from "../api";
import { useAction, usePoll, useSession } from "../session";
import { ErrorBar, usd, useUi } from "../ui";

function summarizeArgs(a: Approval): string {
  const args = a.args ?? {};
  const amount = typeof args.amount_usd === "number" ? usd(args.amount_usd) : null;
  const target = args.outlet_id ?? args.outlet_ids ?? args.outlets ?? a.ref;
  return [a.tool.replace(/_/g, " "), amount, target ? `→ ${Array.isArray(target) ? target.join(", ") : String(target)}` : null]
    .filter(Boolean)
    .join(" ");
}

/** Pending approvals with approve/reject (actor is the signed-in user). */
export function ApprovalsPanel() {
  const s = useUi();
  const { isOperator } = useSession();
  const { busy, run } = useAction();
  const [notes, setNotes] = useState<Record<string, string>>({});
  const pending = usePoll(() => api.approvals("pending"), 3000);

  const decide = async (a: Approval, decision: "approve" | "reject") => {
    const r = await run(
      decision === "approve" ? "Approve" : "Reject",
      () => api.decide(a.approval_id, { decision, note: notes[a.approval_id] ?? "" }),
      `${a.approval_id} ${decision === "approve" ? "approved" : "rejected"}`,
    );
    if (r) pending.reload();
  };

  const items = pending.data ?? [];
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <ErrorBar error={pending.error} />
      {!pending.loading && items.length === 0 && <Caption1 className={s.muted}>No pending approvals.</Caption1>}
      {items.map((a) => (
        <div
          key={a.approval_id}
          style={{
            border: `1px solid ${palette.line}`,
            borderLeft: `4px solid ${agentColors[a.agent] ?? palette.amber}`,
            borderRadius: 8,
            padding: 12,
            display: "flex",
            flexDirection: "column",
            gap: 6,
          }}
        >
          <div className={s.row} style={{ alignItems: "center" }}>
            <Text weight="semibold">{summarizeArgs(a)}</Text>
            <Badge appearance="tint" color="warning">
              {a.agent}
            </Badge>
            <Caption1 className={s.muted} style={{ marginLeft: "auto" }}>
              {a.approval_id} · {a.date} {a.requested_sim_time}
            </Caption1>
          </div>
          <Text size={200}>{a.reason}</Text>
          {a.evidence.length > 0 && (
            <ul style={{ margin: 0, paddingLeft: 18 }}>
              {a.evidence.map((e, i) => (
                <li key={i}>
                  <Caption1>{e}</Caption1>
                </li>
              ))}
            </ul>
          )}
          {a.policy_refs.length > 0 && (
            <div className={s.row}>
              {a.policy_refs.map((p) => (
                <Badge key={p} appearance="outline" size="small">
                  {p}
                </Badge>
              ))}
            </div>
          )}
          <div className={s.row} style={{ alignItems: "center" }}>
            <Input
              placeholder="Note (optional)"
              value={notes[a.approval_id] ?? ""}
              maxLength={1000}
              onChange={(_, d) => setNotes((n) => ({ ...n, [a.approval_id]: d.value }))}
              disabled={!isOperator}
              style={{ flex: 1, minWidth: 160 }}
            />
            <Button appearance="primary" onClick={() => decide(a, "approve")} disabled={!isOperator || busy !== null}>
              Approve
            </Button>
            <Button onClick={() => decide(a, "reject")} disabled={!isOperator || busy !== null}>
              Reject
            </Button>
          </div>
        </div>
      ))}
    </div>
  );
}
