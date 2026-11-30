import { Badge, Button, Caption1, Spinner, Text } from "@fluentui/react-components";
import { CheckmarkCircle24Filled, DismissCircle24Filled, HeartPulseRegular } from "@fluentui/react-icons";
import { useState } from "react";
import type { SelfTestResult } from "../../contracts";
import { palette } from "../../shared/theme";
import { api } from "../api";
import { useAction, useSession } from "../session";
import { PageHeader, ReadOnlyNotice, Section, useUi } from "../ui";

export function SelfTestPage() {
  const s = useUi();
  const { isOperator } = useSession();
  const { busy, run } = useAction();
  const [result, setResult] = useState<SelfTestResult | null>(null);
  const [took, setTook] = useState<number | null>(null);
  const [ranAt, setRanAt] = useState<Date | null>(null);

  const start = async () => {
    const t0 = performance.now();
    const r = await run("Self-test", () => api.selftest());
    if (r) {
      setResult(r);
      setTook(performance.now() - t0);
      setRanAt(new Date());
    }
  };

  const passed = result?.checks.filter((c) => c.ok).length ?? 0;

  return (
    <div className={s.page}>
      <PageHeader
        title="Self-test"
        lead="Three apps healthy, SQL reachable via private endpoint, a ping per model deployment, gateway probes (kill switch, scope, limit, approval), invariants and audit chain."
      />
      <ReadOnlyNotice />
      <Section title="Run">
        <div className={s.row} style={{ alignItems: "center", gap: 20 }}>
          <Button
            appearance="primary"
            size="large"
            icon={<HeartPulseRegular />}
            onClick={start}
            disabled={!isOperator || busy !== null}
            style={{ minWidth: 220, minHeight: 56, fontSize: 18 }}
          >
            {busy ? "Running…" : "Run self-test"}
          </Button>
          {busy && <Spinner size="small" label="Probing core, agents and every model deployment…" />}
          {result && !busy && (
            <>
              <Badge size="extra-large" appearance="filled" color={result.ok ? "success" : "danger"}>
                {result.ok ? "PASS" : "FAIL"}
              </Badge>
              <Text>
                {passed}/{result.checks.length} checks passed
              </Text>
              <Caption1 className={s.muted}>
                {ranAt?.toLocaleTimeString()} · {took !== null ? `${(took / 1000).toFixed(1)} s` : ""}
              </Caption1>
            </>
          )}
        </div>
      </Section>
      {result && (
        <Section title="Checks">
          <div role="list" style={{ display: "flex", flexDirection: "column" }}>
            {result.checks.map((c, i) => (
              <div
                role="listitem"
                key={`${c.name}-${i}`}
                style={{
                  display: "grid",
                  gridTemplateColumns: "28px minmax(200px, 1fr) 2fr",
                  gap: 12,
                  alignItems: "center",
                  padding: "10px 4px",
                  borderTop: i ? `1px solid ${palette.line}` : undefined,
                }}
              >
                {c.ok ? (
                  <CheckmarkCircle24Filled color={palette.green} aria-label="pass" />
                ) : (
                  <DismissCircle24Filled color={palette.red} aria-label="fail" />
                )}
                <Text weight="semibold">{c.name}</Text>
                <Caption1 style={{ color: c.ok ? palette.muted : palette.red, wordBreak: "break-word" }}>{c.detail}</Caption1>
              </div>
            ))}
          </div>
        </Section>
      )}
    </div>
  );
}
