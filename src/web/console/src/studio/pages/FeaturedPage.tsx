import {
  Button,
  Caption1,
  Dropdown,
  Field,
  Input,
  Option,
  Radio,
  RadioGroup,
  SpinButton,
  Switch,
} from "@fluentui/react-components";
import { SparkleRegular } from "@fluentui/react-icons";
import { useEffect, useState } from "react";
import type { ApprovalMode, ScenarioPreset, StartDayRequest } from "../../contracts";
import { api } from "../api";
import { AgentSettings, defaultAgentSettings, type AgentSettingsValue } from "../components/AgentSettings";
import { DayProgress } from "../components/DayProgress";
import { dayIsOpen, useAction, usePoll, useSession } from "../session";
import { PageHeader, ReadOnlyNotice, Section, useUi } from "../ui";

export const PRESETS: { value: ScenarioPreset; label: string }[] = [
  { value: "payday", label: "Payday Friday" },
  { value: "fraud_outbreak", label: "Fraud outbreak" },
  { value: "liquidity_crisis", label: "Liquidity crisis" },
  { value: "network_outage", label: "Network outage" },
  { value: "rapid_expansion", label: "Rapid expansion" },
  { value: "combined_crisis", label: "Combined crisis" },
  { value: "normal", label: "Normal day" },
];

/** Build the StartDayRequest pieces shared by featured and live days. */
export function agentPayload(v: AgentSettingsValue): Pick<StartDayRequest, "models" | "autonomy"> {
  return { models: { ...v.models }, autonomy: { ...v.autonomy } };
}

export function useAgentSettings() {
  const control = usePoll(() => api.control(), 0);
  const [settings, setSettings] = useState<AgentSettingsValue>(defaultAgentSettings());
  const [touched, setTouched] = useState(false);
  useEffect(() => {
    if (control.data && !touched) setSettings(defaultAgentSettings(control.data.autonomy));
  }, [control.data, touched]);
  return {
    settings,
    setSettings: (v: AgentSettingsValue) => {
      setTouched(true);
      setSettings(v);
    },
  };
}

export function FeaturedPage() {
  const s = useUi();
  const { isOperator, live, refreshLive } = useSession();
  const { busy, run } = useAction();
  const { settings, setSettings } = useAgentSettings();
  const [preset, setPreset] = useState<ScenarioPreset>("payday");
  const [seed, setSeed] = useState("");
  const [approvalMode, setApprovalMode] = useState<ApprovalMode>("simulated");
  const [officerDelay, setOfficerDelay] = useState(15);
  const [outage, setOutage] = useState(false);

  const open = dayIsOpen(live);
  const featuredOpen = open && live?.kind === "featured";
  const [watching, setWatching] = useState<string | null>(null);
  useEffect(() => {
    if (featuredOpen && live?.date) setWatching(live.date);
  }, [featuredOpen, live?.date]);

  const start = async () => {
    const req: StartDayRequest = {
      kind: "featured",
      preset,
      seed: seed.trim() === "" ? null : Number(seed),
      approval_mode: approvalMode,
      officer_delay_min: officerDelay,
      model_outage: outage,
      ...agentPayload(settings),
    };
    const r = await run("Start featured day", () => api.startDay(req), (st) => `Featured day ${st.date ?? ""} started`);
    if (r?.date) setWatching(r.date);
    refreshLive();
  };

  return (
    <div className={s.page}>
      <PageHeader
        title="New featured day"
        lead="A full day generated in batch with live agents: next tick as soon as the tick's decisions finish."
      />
      <ReadOnlyNotice />
      <Section title="Scenario">
        <div className={s.formGrid}>
          <Field label="Preset">
            <Dropdown
              value={PRESETS.find((p) => p.value === preset)?.label}
              selectedOptions={[preset]}
              onOptionSelect={(_, d) => setPreset((d.optionValue as ScenarioPreset) ?? "payday")}
              disabled={!isOperator}
            >
              {PRESETS.map((p) => (
                <Option key={p.value} value={p.value}>
                  {p.label}
                </Option>
              ))}
            </Dropdown>
          </Field>
          <Field label="Seed" hint="Blank = random">
            <Input type="number" value={seed} onChange={(_, d) => setSeed(d.value)} disabled={!isOperator} />
          </Field>
          <Field label="Approvals">
            <RadioGroup
              value={approvalMode}
              onChange={(_, d) => setApprovalMode(d.value as ApprovalMode)}
              disabled={!isOperator}
            >
              <Radio value="simulated" label="Simulated officer" />
              <Radio value="human" label="Wait for a human" />
            </RadioGroup>
          </Field>
          {approvalMode === "simulated" && (
            <Field label="Officer delay (sim minutes)">
              <SpinButton
                value={officerDelay}
                min={0}
                max={480}
                step={15}
                onChange={(_, d) => setOfficerDelay(Math.round(d.value ?? (Number(d.displayValue) || officerDelay)))}
                disabled={!isOperator}
              />
            </Field>
          )}
          <Field label="Model outage" hint="Rules fallback, marked degraded">
            <Switch checked={outage} onChange={(_, d) => setOutage(d.checked)} disabled={!isOperator} />
          </Field>
        </div>
      </Section>
      <Section title="Agents">
        <Caption1 className={s.muted}>
          Model per agent and autonomy level. Autonomy cannot exceed the level set in the brief; it is applied to the
          gateway when the day starts.
        </Caption1>
        <AgentSettings value={settings} onChange={setSettings} disabled={!isOperator} />
        <div className={s.row} style={{ alignItems: "center" }}>
          <Button
            appearance="primary"
            icon={<SparkleRegular />}
            onClick={start}
            disabled={!isOperator || busy !== null || open}
          >
            {busy ? "Starting…" : "Generate featured day"}
          </Button>
          {open && (
            <Caption1 className={s.muted}>
              A {live?.kind} day ({live?.date}) is open. Only one open day at a time.
            </Caption1>
          )}
        </div>
      </Section>
      {watching && (
        <Section title="Batch progress">
          <DayProgress date={watching} />
        </Section>
      )}
    </div>
  );
}
