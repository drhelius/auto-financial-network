import {
  Accordion,
  AccordionHeader,
  AccordionItem,
  AccordionPanel,
  Button,
  Caption1,
  Dropdown,
  Field,
  Option,
  Slider,
  Spinner,
  Switch,
  Text,
} from "@fluentui/react-components";
import { LiveRegular, PauseRegular, PlayRegular, StopRegular } from "@fluentui/react-icons";
import { useEffect, useRef, useState } from "react";
import type { ScenarioPreset, StartDayRequest } from "../../contracts";
import { api } from "../api";
import { AgentSettings } from "../components/AgentSettings";
import { ApprovalsPanel } from "../components/ApprovalsPanel";
import { DayProgress } from "../components/DayProgress";
import { InjectForm } from "../components/InjectForm";
import { ScenarioBuilder } from "../components/ScenarioBuilder";
import { dayIsOpen, useAction, usePoll, useSession } from "../session";
import { ConfirmDialog, PageHeader, ReadOnlyNotice, Section, useUi } from "../ui";
import { agentPayload, PRESETS, useAgentSettings } from "./FeaturedPage";

function PaceControl({ current, disabled }: { current: number; disabled: boolean }) {
  const { run } = useAction();
  const [draft, setDraft] = useState(current);
  const dirty = useRef(false);
  useEffect(() => {
    if (!dirty.current) setDraft(current);
  }, [current]);
  useEffect(() => {
    if (!dirty.current || draft === current) return;
    const t = setTimeout(() => {
      dirty.current = false;
      void run("Set pace", () => api.setControl({ pace_seconds: draft }), `Pace: one tick every ${draft} s`);
    }, 700);
    return () => clearTimeout(t);
  }, [draft, current, run]);
  return (
    <Field label={`Pace: one tick every ${draft} s (a day ≈ ${Math.round((draft * 64) / 60)} min)`}>
      <Slider
        min={1}
        max={60}
        step={1}
        value={draft}
        disabled={disabled}
        onChange={(_, d) => {
          dirty.current = true;
          setDraft(d.value);
        }}
      />
    </Field>
  );
}

export function LivePage() {
  const s = useUi();
  const { isOperator, live, refreshLive } = useSession();
  const { busy, run } = useAction();
  const world = usePoll(() => api.world(), 0);
  const { settings, setSettings } = useAgentSettings();
  const [preset, setPreset] = useState<ScenarioPreset>("normal");
  const [pace, setPace] = useState(10);
  const [outage, setOutage] = useState(false);
  const [confirmStop, setConfirmStop] = useState(false);

  const open = dayIsOpen(live);
  const liveOpen = open && live?.kind === "live";

  const start = async () => {
    const req: StartDayRequest = {
      kind: "live",
      preset,
      approval_mode: "human",
      pace_seconds: pace,
      model_outage: outage,
      ...agentPayload(settings),
    };
    await run("Start live day", () => api.startDay(req), (st) => `Live day ${st.date ?? ""} started`);
    refreshLive();
  };
  const act = async (action: "pause" | "resume" | "stop") => {
    await run(action[0].toUpperCase() + action.slice(1), () => api.dayAction(action), `Day ${action === "stop" ? "stopped" : action + "d"}`);
    refreshLive();
  };

  return (
    <div className={s.page}>
      <PageHeader
        title="Live"
        lead="Today's operations in near real time with live agents. Injected events apply at the next tick; approvals need a human."
      />
      <ReadOnlyNotice />
      <div className={s.grid2}>
        <div style={{ display: "flex", flexDirection: "column", gap: 20, minWidth: 0 }}>
          {!live && <Spinner size="small" label="Loading live status…" />}
          {live && !open && (
            <Section title="Start a live day">
              <div className={s.formGrid}>
                <Field label="Scenario preset">
                  <Dropdown
                    value={PRESETS.find((p) => p.value === preset)?.label}
                    selectedOptions={[preset]}
                    onOptionSelect={(_, d) => setPreset((d.optionValue as ScenarioPreset) ?? "normal")}
                    disabled={!isOperator}
                  >
                    {PRESETS.map((p) => (
                      <Option key={p.value} value={p.value}>
                        {p.label}
                      </Option>
                    ))}
                  </Dropdown>
                </Field>
                <Field label="Model outage">
                  <Switch checked={outage} onChange={(_, d) => setOutage(d.checked)} disabled={!isOperator} />
                </Field>
              </div>
              <Field label={`Pace: one tick every ${pace} s (a day ≈ ${Math.round((pace * 64) / 60)} min)`}>
                <Slider min={1} max={60} value={pace} onChange={(_, d) => setPace(d.value)} disabled={!isOperator} />
              </Field>
              <Accordion collapsible>
                <AccordionItem value="agents">
                  <AccordionHeader>Agent models and autonomy</AccordionHeader>
                  <AccordionPanel>
                    <AgentSettings value={settings} onChange={setSettings} disabled={!isOperator} />
                  </AccordionPanel>
                </AccordionItem>
              </Accordion>
              <div className={s.row} style={{ alignItems: "center" }}>
                <Button appearance="primary" icon={<LiveRegular />} onClick={start} disabled={!isOperator || busy !== null}>
                  {busy === "Start live day" ? "Starting…" : "Start live day"}
                </Button>
                <Caption1 className={s.muted}>Starts after the last stored day. Approvals wait for a human.</Caption1>
              </div>
            </Section>
          )}
          {open && live?.date && (
            <Section
              title={liveOpen ? "Live day" : `Open ${live.kind} day`}
              actions={
                <>
                  {live.paused ? (
                    <Button icon={<PlayRegular />} onClick={() => act("resume")} disabled={!isOperator || busy !== null}>
                      Resume
                    </Button>
                  ) : (
                    <Button icon={<PauseRegular />} onClick={() => act("pause")} disabled={!isOperator || busy !== null}>
                      Pause
                    </Button>
                  )}
                  <Button icon={<StopRegular />} onClick={() => setConfirmStop(true)} disabled={!isOperator || busy !== null}>
                    Stop
                  </Button>
                </>
              }
            >
              {liveOpen && <PaceControl current={live.pace_seconds} disabled={!isOperator} />}
              {!liveOpen && (
                <Text size={200}>A {live.kind} day is generating in batch. Injections and approvals still apply to it.</Text>
              )}
              <DayProgress date={live.date} />
            </Section>
          )}
          <Section title="Pending approvals">
            <ApprovalsPanel />
          </Section>
        </div>
        <div style={{ display: "flex", flexDirection: "column", gap: 20, minWidth: 0 }}>
          <Section title="Inject an event">
            {!open && <Caption1 className={s.muted}>Start a day first: injections apply to the open day.</Caption1>}
            <InjectForm world={world.data} />
          </Section>
          <Section title="Scenario builder">
            <Caption1 className={s.muted}>
              A Foundry agent turns the description into a validated ScenarioSpec. Nothing is applied until you confirm.
            </Caption1>
            <ScenarioBuilder canInject={open && isOperator} />
          </Section>
        </div>
      </div>
      <ConfirmDialog
        open={confirmStop}
        title="Stop the open day?"
        confirmLabel="Stop day"
        danger
        onClose={() => setConfirmStop(false)}
        onConfirm={() => {
          setConfirmStop(false);
          void act("stop");
        }}
      >
        The day closes now with partial results (status closed). It cannot be resumed.
      </ConfirmDialog>
    </div>
  );
}
