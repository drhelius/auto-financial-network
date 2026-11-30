import { Badge, Button, Caption1, Slider, Switch, Text } from "@fluentui/react-components";
import { ShieldErrorRegular } from "@fluentui/react-icons";
import { useEffect, useState } from "react";
import { AGENT_NAMES, type AgentName } from "../../contracts";
import { agentColors, palette } from "../../shared/theme";
import { api } from "../api";
import { useAction, usePoll, useSession } from "../session";
import { AGENT_LABEL, AUTONOMY_LABEL, ConfirmDialog, ErrorBar, PageHeader, ReadOnlyNotice, Section, useUi } from "../ui";

export function ControlsPage() {
  const s = useUi();
  const { isOperator } = useSession();
  const { busy, run } = useAction();
  const control = usePoll(() => api.control(), 5000);
  const [draft, setDraft] = useState<Record<string, number> | null>(null);
  const [confirmKill, setConfirmKill] = useState<boolean | null>(null);

  const c = control.data;
  useEffect(() => {
    if (c && draft === null) setDraft({ ...c.autonomy });
  }, [c, draft]);

  const changed = c && draft ? AGENT_NAMES.filter((a) => draft[a] !== c.autonomy[a]) : [];
  const apply = async (update: Parameters<typeof api.setControl>[0], label: string, success: string) => {
    const r = await run(label, () => api.setControl(update), success);
    if (r) {
      control.setData(r);
      if (update.autonomy) setDraft({ ...r.autonomy });
    }
  };

  return (
    <div className={s.page}>
      <PageHeader title="Controls" lead="Humans hold authority: kill switch, autonomy levels and failure drills." />
      <ReadOnlyNotice />
      <ErrorBar error={control.error} />
      <div className={s.grid2}>
        <Section title="Kill switch" danger={c?.kill_switch}>
          <div className={s.row} style={{ alignItems: "center" }}>
            <ShieldErrorRegular fontSize={32} color={c?.kill_switch ? palette.red : palette.muted} />
            <div style={{ flex: 1 }}>
              <Text weight="semibold" style={{ color: c?.kill_switch ? palette.red : palette.navy }}>
                {c ? (c.kill_switch ? "ENGAGED: every agent tool call is denied" : "Released: agents act within limits") : "…"}
              </Text>
              <Caption1 className={s.muted} style={{ display: "block" }}>
                Denials carry rule KILL_SWITCH and are audited until the switch is released.
              </Caption1>
            </div>
            <Switch
              aria-label="Kill switch"
              checked={!!c?.kill_switch}
              disabled={!isOperator || !c || busy !== null}
              onChange={(_, d) => setConfirmKill(d.checked)}
            />
          </div>
        </Section>
        <Section title="Simulate model outage">
          <div className={s.row} style={{ alignItems: "center" }}>
            <div style={{ flex: 1 }}>
              <Text weight="semibold">{c?.model_outage ? "Models unavailable (simulated)" : "Models available"}</Text>
              <Caption1 className={s.muted} style={{ display: "block" }}>
                Agents fall back to the deterministic rules brain; decisions are marked degraded and a banner appears.
              </Caption1>
            </div>
            <Switch
              aria-label="Simulate model outage"
              checked={!!c?.model_outage}
              disabled={!isOperator || !c || busy !== null}
              onChange={(_, d) =>
                apply({ model_outage: d.checked }, "Model outage", d.checked ? "Model outage simulated" : "Models restored")
              }
            />
          </div>
        </Section>
      </div>
      <Section
        title="Autonomy levels"
        actions={
          <>
            <Button disabled={!changed.length || busy !== null} onClick={() => c && setDraft({ ...c.autonomy })}>
              Discard
            </Button>
            <Button
              appearance="primary"
              disabled={!isOperator || !changed.length || busy !== null}
              onClick={() =>
                draft &&
                apply(
                  { autonomy: Object.fromEntries(changed.map((a) => [a, draft[a]])) as Partial<Record<AgentName, number>> },
                  "Autonomy",
                  `Autonomy updated for ${changed.join(", ")}`,
                )
              }
            >
              Apply {changed.length ? `(${changed.length})` : ""}
            </Button>
          </>
        }
      >
        <Caption1 className={s.muted}>
          The maximum per agent is its level in the brief; the gateway rejects anything higher. L0 runs the agent in shadow
          mode (decisions logged, not executed).
        </Caption1>
        {c &&
          draft &&
          AGENT_NAMES.map((agent) => {
            const max = c.max_autonomy[agent] ?? 0;
            const level = draft[agent] ?? 0;
            return (
              <div
                key={agent}
                style={{
                  display: "grid",
                  gridTemplateColumns: "minmax(200px, 1fr) minmax(200px, 2fr) 200px",
                  gap: 16,
                  alignItems: "center",
                  borderTop: `1px solid ${palette.line}`,
                  paddingTop: 10,
                }}
              >
                <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                  <span style={{ width: 10, height: 10, borderRadius: 5, background: agentColors[agent] }} />
                  <Text weight="semibold">{AGENT_LABEL[agent]}</Text>
                </span>
                <Slider
                  aria-label={`Autonomy for ${agent}`}
                  min={0}
                  max={max}
                  step={1}
                  value={level}
                  disabled={!isOperator || max === 0}
                  onChange={(_, d) => setDraft((cur) => ({ ...(cur ?? {}), [agent]: d.value }))}
                />
                <span className={s.row} style={{ alignItems: "center" }}>
                  <Badge appearance={level === c.autonomy[agent] ? "tint" : "filled"} color="brand">
                    {AUTONOMY_LABEL[level]}
                  </Badge>
                  <Caption1 className={s.muted}>max L{max}</Caption1>
                </span>
              </div>
            );
          })}
      </Section>
      <ConfirmDialog
        open={confirmKill !== null}
        title={confirmKill ? "Engage the kill switch?" : "Release the kill switch?"}
        confirmLabel={confirmKill ? "Engage kill switch" : "Release"}
        danger={!!confirmKill}
        onClose={() => setConfirmKill(null)}
        onConfirm={() => {
          const next = !!confirmKill;
          setConfirmKill(null);
          void apply({ kill_switch: next }, "Kill switch", next ? "Kill switch engaged" : "Kill switch released");
        }}
      >
        {confirmKill
          ? "Every agent tool call will be denied (rule KILL_SWITCH) until the switch is released. The action is audited with your identity."
          : "Agents resume acting within their autonomy levels and limits. The action is audited with your identity."}
      </ConfirmDialog>
    </div>
  );
}
