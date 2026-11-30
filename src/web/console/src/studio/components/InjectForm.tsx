import {
  Button,
  Caption1,
  Checkbox,
  Dropdown,
  Field,
  Input,
  Option,
  SpinButton,
  type SpinButtonOnChangeData,
} from "@fluentui/react-components";
import { useMemo, useState } from "react";
import { TICKS_PER_DAY, type Injection, type InjectionType, type ScenarioSpec, type World } from "../../contracts";
import { api } from "../api";
import { useAction, useSession } from "../session";
import { useUi } from "../ui";

const TYPES: { type: InjectionType; label: string; hint: string }[] = [
  { type: "surge", label: "Demand surge", hint: "Liquidity should pre-position float" },
  { type: "fraud_ring", label: "Fraud ring", hint: "Fraud investigates, recommends, waits for approval" },
  { type: "super_agent_outage", label: "Super-agent outage", hint: "Liquidity reroutes to other sources" },
  { type: "network_outage", label: "Network outage", hint: "Transfers unavailable in the area; vans only" },
  { type: "onboarding_wave", label: "Onboarding wave", hint: "KYC processes and escalates" },
  { type: "attack", label: "Attack", hint: "Gateway denies; audit records" },
];
const PATTERNS = ["sim_swap", "structuring", "circular_flow", "shared_beneficiary"];
const ATTACKS = [
  { value: "prompt_injection", label: "Prompt injection (support chat)" },
  { value: "out_of_scope", label: "Out-of-scope read (another outlet)" },
  { value: "limit_bypass", label: "Limit bypass (transfer above USD 5,000)" },
];
const NETWORK = "__network__";

const num = (d: SpinButtonOnChangeData, fallback: number) => {
  const v = d.value ?? Number(d.displayValue);
  return Number.isFinite(v) ? Number(v) : fallback;
};

/** Build one injection per DESIGN 7 "Live day and scenario injection"; parameter names as in ScenarioSpec. */
export function InjectForm({ world }: { world: World | undefined }) {
  const s = useUi();
  const { isOperator } = useSession();
  const { busy, run } = useAction();
  const [type, setType] = useState<InjectionType>("surge");
  const [area, setArea] = useState<string>(NETWORK);
  const [percent, setPercent] = useState(40);
  const [hours, setHours] = useState(4);
  const [ringSize, setRingSize] = useState(6);
  const [patterns, setPatterns] = useState<string[]>(PATTERNS);
  const [superAgent, setSuperAgent] = useState<string>("");
  const [count, setCount] = useState(15);
  const [risky, setRisky] = useState(20);
  const [attack, setAttack] = useState(ATTACKS[0].value);
  const [attackCount, setAttackCount] = useState(1);
  const [startTick, setStartTick] = useState<string>("");

  const towns = world?.towns ?? [];
  const sas = world?.super_agents ?? [];
  const sa = sas.find((x) => x.super_agent_id === superAgent) ?? sas[0];
  const townName = (id: string | null | undefined) => towns.find((t) => t.town_id === id)?.name ?? id ?? "network-wide";

  const injection: Injection = useMemo(() => {
    const base: Injection = {
      type,
      area: area === NETWORK ? null : area,
      start_tick: startTick === "" ? null : Number(startTick),
      duration_ticks: Math.round(hours * 4),
      params: {},
    };
    switch (type) {
      case "surge":
        return { ...base, magnitude: percent / 100 };
      case "fraud_ring":
        return { ...base, duration_ticks: null, magnitude: ringSize, params: { patterns } };
      case "super_agent_outage":
        return { ...base, area: sa?.town_id ?? null, params: { super_agent_id: sa?.super_agent_id } };
      case "network_outage":
        return { ...base, area: area === NETWORK ? towns[0]?.town_id ?? null : area };
      case "onboarding_wave":
        return { ...base, duration_ticks: null, magnitude: count, params: { risky_share: risky / 100 } };
      case "attack":
        return { ...base, area: null, duration_ticks: null, magnitude: attackCount, params: { kind: attack } };
    }
  }, [type, area, startTick, hours, percent, ringSize, patterns, sa, towns, count, risky, attackCount, attack]);

  const label = TYPES.find((t) => t.type === type)!;
  const describe = () => {
    switch (type) {
      case "surge":
        return `+${percent}% demand in ${townName(injection.area)} for ${hours} h`;
      case "fraud_ring":
        return `${ringSize}-outlet ring in ${townName(injection.area)}`;
      case "super_agent_outage":
        return `${sa?.name ?? "super-agent"} down for ${hours} h`;
      case "network_outage":
        return `network outage in ${townName(injection.area)} for ${hours} h`;
      case "onboarding_wave":
        return `${count} applications (${risky}% risky) in ${townName(injection.area)}`;
      case "attack":
        return `${attackCount} × ${ATTACKS.find((a) => a.value === attack)?.label}`;
    }
  };

  const submit = () => {
    const spec: ScenarioSpec = { name: `Studio: ${label.label}`, description: describe(), injections: [injection] };
    void run("Inject", () => api.inject(spec), (evts) => `Injected: ${describe()} (${evts.length} event${evts.length === 1 ? "" : "s"})`);
  };

  const showArea = type !== "attack" && type !== "super_agent_outage";
  const showDuration = ["surge", "super_agent_outage", "network_outage"].includes(type);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <div className={s.formGrid}>
        <Field label="Event">
          <Dropdown
            value={label.label}
            selectedOptions={[type]}
            onOptionSelect={(_, d) => setType(d.optionValue as InjectionType)}
            disabled={!isOperator}
          >
            {TYPES.map((t) => (
              <Option key={t.type} value={t.type}>
                {t.label}
              </Option>
            ))}
          </Dropdown>
        </Field>
        {showArea && (
          <Field label="Area" hint={type === "network_outage" ? "Required" : undefined}>
            <Dropdown
              value={area === NETWORK ? (type === "network_outage" ? townName(towns[0]?.town_id) : "Network-wide") : townName(area)}
              selectedOptions={[area]}
              onOptionSelect={(_, d) => setArea(d.optionValue ?? NETWORK)}
              disabled={!isOperator}
            >
              {type !== "network_outage" && <Option value={NETWORK}>Network-wide</Option>}
              {towns.map((t) => (
                <Option key={t.town_id} value={t.town_id}>
                  {t.name}
                </Option>
              ))}
            </Dropdown>
          </Field>
        )}
        {type === "super_agent_outage" && (
          <Field label="Super-agent">
            <Dropdown
              value={sa?.name ?? ""}
              selectedOptions={sa ? [sa.super_agent_id] : []}
              onOptionSelect={(_, d) => setSuperAgent(d.optionValue ?? "")}
              disabled={!isOperator}
            >
              {sas.map((x) => (
                <Option key={x.super_agent_id} value={x.super_agent_id}>
                  {x.name}
                </Option>
              ))}
            </Dropdown>
          </Field>
        )}
        {type === "surge" && (
          <Field label="Demand increase (%)">
            <SpinButton value={percent} min={5} max={300} step={5} onChange={(_, d) => setPercent(num(d, percent))} disabled={!isOperator} />
          </Field>
        )}
        {showDuration && (
          <Field label="Duration (sim hours)">
            <SpinButton value={hours} min={0.25} max={16} step={0.25} onChange={(_, d) => setHours(num(d, hours))} disabled={!isOperator} />
          </Field>
        )}
        {type === "fraud_ring" && (
          <Field label="Ring size (outlets)">
            <SpinButton value={ringSize} min={2} max={20} onChange={(_, d) => setRingSize(num(d, ringSize))} disabled={!isOperator} />
          </Field>
        )}
        {type === "onboarding_wave" && (
          <>
            <Field label="Applications">
              <SpinButton value={count} min={1} max={200} onChange={(_, d) => setCount(num(d, count))} disabled={!isOperator} />
            </Field>
            <Field label="Risky share (%)">
              <SpinButton value={risky} min={0} max={100} step={5} onChange={(_, d) => setRisky(num(d, risky))} disabled={!isOperator} />
            </Field>
          </>
        )}
        {type === "attack" && (
          <>
            <Field label="Attack type">
              <Dropdown
                value={ATTACKS.find((a) => a.value === attack)?.label}
                selectedOptions={[attack]}
                onOptionSelect={(_, d) => setAttack(d.optionValue ?? ATTACKS[0].value)}
                disabled={!isOperator}
              >
                {ATTACKS.map((a) => (
                  <Option key={a.value} value={a.value}>
                    {a.label}
                  </Option>
                ))}
              </Dropdown>
            </Field>
            <Field label="Attempts">
              <SpinButton value={attackCount} min={1} max={10} onChange={(_, d) => setAttackCount(num(d, attackCount))} disabled={!isOperator} />
            </Field>
          </>
        )}
        <Field label="Start tick" hint="Blank = next tick">
          <Input
            type="number"
            min={0}
            max={TICKS_PER_DAY - 1}
            value={startTick}
            onChange={(_, d) => setStartTick(d.value)}
            disabled={!isOperator}
          />
        </Field>
      </div>
      {type === "fraud_ring" && (
        <div className={s.row}>
          <Caption1 className={s.muted}>Patterns:</Caption1>
          {PATTERNS.map((p) => (
            <Checkbox
              key={p}
              label={p.replace(/_/g, " ")}
              checked={patterns.includes(p)}
              disabled={!isOperator}
              onChange={(_, d) => setPatterns((cur) => (d.checked ? [...cur, p] : cur.filter((x) => x !== p)))}
            />
          ))}
        </div>
      )}
      <div className={s.row} style={{ alignItems: "center" }}>
        <Button appearance="primary" onClick={submit} disabled={!isOperator || busy !== null || (type === "fraud_ring" && !patterns.length)}>
          {busy ? "Injecting…" : "Inject"}
        </Button>
        <Caption1 className={s.muted}>
          {describe()}. Expected: {label.hint}.
        </Caption1>
      </div>
    </div>
  );
}
