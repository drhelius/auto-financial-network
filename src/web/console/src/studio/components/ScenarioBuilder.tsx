import { Button, Caption1, Field, Textarea } from "@fluentui/react-components";
import { useState } from "react";
import type { ScenarioSpec } from "../../contracts";
import { api } from "../api";
import { useAction, useNotify, useSession } from "../session";
import { useUi } from "../ui";

const EXAMPLE = "Simulate a 40% increase in cash withdrawals in Nairobi with two super-agents unavailable";

/** Natural language -> ScenarioSpec (agents), shown as editable JSON for confirmation, then injected. */
export function ScenarioBuilder({ canInject }: { canInject: boolean }) {
  const s = useUi();
  const { isOperator } = useSession();
  const notify = useNotify();
  const { busy, run } = useAction();
  const [text, setText] = useState("");
  const [draft, setDraft] = useState<string | null>(null);

  const parse = async () => {
    const spec = await run("Parse scenario", () => api.parseScenario(text.trim()));
    if (spec) setDraft(JSON.stringify(spec, null, 2));
  };

  const inject = async () => {
    let spec: ScenarioSpec;
    try {
      spec = JSON.parse(draft ?? "") as ScenarioSpec;
      if (!Array.isArray(spec.injections) || !spec.name) throw new Error("needs a name and an injections list");
    } catch (e) {
      notify.fail("Scenario JSON is invalid", e);
      return;
    }
    const r = await run("Inject", () => api.inject(spec), (evts) => `Scenario injected (${evts.length} events)`);
    if (r) {
      setDraft(null);
      setText("");
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <Field label="Describe the scenario" hint={`${text.length}/2000 characters`}>
        <Textarea
          value={text}
          maxLength={2000}
          placeholder={EXAMPLE}
          resize="vertical"
          onChange={(_, d) => setText(d.value)}
          disabled={!isOperator}
        />
      </Field>
      <div className={s.row}>
        <Button onClick={parse} disabled={!isOperator || !text.trim() || busy !== null}>
          {busy === "Parse scenario" ? "Parsing…" : "Parse"}
        </Button>
        {!text && (
          <Button appearance="subtle" onClick={() => setText(EXAMPLE)} disabled={!isOperator}>
            Use example
          </Button>
        )}
      </div>
      {draft !== null && (
        <>
          <Field label="ScenarioSpec (review and edit before injecting)">
            <Textarea
              value={draft}
              onChange={(_, d) => setDraft(d.value)}
              resize="vertical"
              textarea={{ className: s.mono, style: { minHeight: 220 } }}
            />
          </Field>
          <div className={s.row} style={{ alignItems: "center" }}>
            <Button appearance="primary" onClick={inject} disabled={!canInject || busy !== null}>
              {busy === "Inject" ? "Injecting…" : "Confirm and inject"}
            </Button>
            <Button onClick={() => setDraft(null)}>Discard</Button>
            {!canInject && <Caption1 className={s.muted}>Start a day first: injections apply to the open day.</Caption1>}
          </div>
        </>
      )}
    </div>
  );
}
