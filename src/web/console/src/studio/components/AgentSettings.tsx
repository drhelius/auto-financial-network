import {
  Caption1,
  Dropdown,
  Option,
  Table,
  TableBody,
  TableCell,
  TableHeader,
  TableHeaderCell,
  TableRow,
} from "@fluentui/react-components";
import { AGENT_NAMES, BRIEF_LEVEL, type AgentName } from "../../contracts";
import { agentColors, palette } from "../../shared/theme";
import { useSession } from "../session";
import { AGENT_LABEL, AUTONOMY_LABEL } from "../ui";

export interface AgentSettingsValue {
  models: Partial<Record<AgentName, string>>; // missing = deployment default
  autonomy: Record<AgentName, number>;
}

export const defaultAgentSettings = (autonomy?: Record<string, number>): AgentSettingsValue => ({
  models: {},
  autonomy: Object.fromEntries(AGENT_NAMES.map((a) => [a, autonomy?.[a] ?? BRIEF_LEVEL[a]])) as Record<AgentName, number>,
});

const DEFAULT = "__default__";

/** Model and autonomy per agent; autonomy is capped at the brief level. */
export function AgentSettings({
  value,
  onChange,
  disabled,
}: {
  value: AgentSettingsValue;
  onChange: (v: AgentSettingsValue) => void;
  disabled?: boolean;
}) {
  const { config } = useSession();
  const models = config?.models_available ?? [];
  return (
    <Table size="small" aria-label="Agent settings">
      <TableHeader>
        <TableRow>
          <TableHeaderCell>Agent</TableHeaderCell>
          <TableHeaderCell>Model</TableHeaderCell>
          <TableHeaderCell>Autonomy</TableHeaderCell>
        </TableRow>
      </TableHeader>
      <TableBody>
        {AGENT_NAMES.map((agent) => {
          const fallback = config?.default_models?.[agent];
          const model = value.models[agent];
          const level = value.autonomy[agent];
          return (
            <TableRow key={agent}>
              <TableCell>
                <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                  <span style={{ width: 10, height: 10, borderRadius: 5, background: agentColors[agent] }} />
                  <span>
                    {AGENT_LABEL[agent]}
                    <Caption1 style={{ display: "block", color: palette.muted }}>brief level L{BRIEF_LEVEL[agent]}</Caption1>
                  </span>
                </span>
              </TableCell>
              <TableCell>
                <Dropdown
                  aria-label={`Model for ${agent}`}
                  disabled={disabled}
                  value={model ?? `Default${fallback ? ` (${fallback})` : ""}`}
                  selectedOptions={[model ?? DEFAULT]}
                  onOptionSelect={(_, d) => {
                    const next = { ...value.models };
                    if (!d.optionValue || d.optionValue === DEFAULT) delete next[agent];
                    else next[agent] = d.optionValue;
                    onChange({ ...value, models: next });
                  }}
                  style={{ minWidth: 200 }}
                >
                  <Option value={DEFAULT}>{`Default${fallback ? ` (${fallback})` : ""}`}</Option>
                  {models.map((m) => (
                    <Option key={m} value={m}>
                      {m}
                    </Option>
                  ))}
                </Dropdown>
              </TableCell>
              <TableCell>
                <Dropdown
                  aria-label={`Autonomy for ${agent}`}
                  disabled={disabled}
                  value={AUTONOMY_LABEL[level]}
                  selectedOptions={[String(level)]}
                  onOptionSelect={(_, d) =>
                    onChange({ ...value, autonomy: { ...value.autonomy, [agent]: Number(d.optionValue) } })
                  }
                  style={{ minWidth: 220 }}
                >
                  {AUTONOMY_LABEL.slice(0, BRIEF_LEVEL[agent] + 1).map((label, i) => (
                    <Option key={i} value={String(i)}>
                      {label}
                    </Option>
                  ))}
                </Dropdown>
              </TableCell>
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
  );
}
