import {
  Badge,
  Button,
  Caption1,
  Dialog,
  DialogActions,
  DialogBody,
  DialogContent,
  DialogSurface,
  DialogTitle,
  Field,
  Input,
  makeStyles,
  MessageBar,
  MessageBarBody,
  MessageBarTitle,
  shorthands,
  Subtitle1,
  Text,
  Title2,
  tokens,
} from "@fluentui/react-components";
import { useState, type ReactNode } from "react";
import type { DayKind, DayStatus, Severity } from "../contracts";
import { palette } from "../shared/theme";
import { useSession } from "./session";

export const useUi = makeStyles({
  page: { display: "flex", flexDirection: "column", gap: "20px", maxWidth: "1280px" },
  header: { display: "flex", alignItems: "flex-end", justifyContent: "space-between", gap: "16px" },
  title: { color: palette.navy, margin: 0 },
  lead: { color: palette.muted, display: "block", marginTop: "4px" },
  card: {
    background: palette.card,
    border: `1px solid ${palette.line}`,
    borderRadius: "10px",
    padding: "18px 20px",
    boxShadow: "0 1px 2px rgba(19,35,58,0.06)",
    display: "flex",
    flexDirection: "column",
    gap: "12px",
    minWidth: 0,
  },
  cardTitle: { color: palette.navy },
  row: { display: "flex", gap: "12px", alignItems: "flex-end", flexWrap: "wrap" },
  grid2: { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(460px, 1fr))", gap: "20px" },
  formGrid: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fill, minmax(180px, 1fr))",
    gap: "12px 16px",
    "& .fui-Dropdown": { minWidth: "0" },
  },
  stats: { display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(150px, 1fr))", gap: "12px" },
  stat: {
    background: palette.canvas,
    border: `1px solid ${palette.line}`,
    borderRadius: "8px",
    padding: "10px 12px",
    display: "flex",
    flexDirection: "column",
    gap: "2px",
  },
  statValue: { fontSize: "22px", fontWeight: 600, color: palette.navy, fontVariantNumeric: "tabular-nums" },
  mono: { fontFamily: tokens.fontFamilyMonospace, fontSize: "12px" },
  pre: {
    fontFamily: tokens.fontFamilyMonospace,
    fontSize: "12px",
    background: palette.canvas,
    border: `1px solid ${palette.line}`,
    borderRadius: "6px",
    padding: "10px",
    margin: 0,
    maxHeight: "320px",
    overflow: "auto",
    whiteSpace: "pre-wrap",
  },
  muted: { color: palette.muted },
  danger: { ...shorthands.borderColor(palette.red) },
  num: { fontVariantNumeric: "tabular-nums", textAlign: "right" },
});

export function PageHeader({ title, lead, actions }: { title: string; lead?: string; actions?: ReactNode }) {
  const s = useUi();
  return (
    <div className={s.header}>
      <div>
        <Title2 as="h1" className={s.title}>
          {title}
        </Title2>
        {lead && <Text className={s.lead}>{lead}</Text>}
      </div>
      {actions && <div className={s.row}>{actions}</div>}
    </div>
  );
}

export function Section({
  title,
  children,
  actions,
  danger,
}: {
  title: string;
  children: ReactNode;
  actions?: ReactNode;
  danger?: boolean;
}) {
  const s = useUi();
  return (
    <section className={`${s.card} ${danger ? s.danger : ""}`}>
      <div className={s.header}>
        <Subtitle1 as="h2" className={s.cardTitle} style={{ margin: 0, color: danger ? palette.red : undefined }}>
          {title}
        </Subtitle1>
        {actions && <div className={s.row}>{actions}</div>}
      </div>
      {children}
    </section>
  );
}

export function Stat({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) {
  const s = useUi();
  return (
    <div className={s.stat}>
      <Caption1 className={s.muted}>{label}</Caption1>
      <span className={s.statValue}>{value}</span>
      {hint && <Caption1 className={s.muted}>{hint}</Caption1>}
    </div>
  );
}

export function ReadOnlyNotice() {
  const { me, isOperator } = useSession();
  if (!me || isOperator) return null;
  return (
    <MessageBar intent="info">
      <MessageBarBody>
        <MessageBarTitle>Read-only</MessageBarTitle>
        Signed in as {me.name} (viewer). Ask an operator to add you to AFN_OPERATORS to run simulations.
      </MessageBarBody>
    </MessageBar>
  );
}

export function ErrorBar({ error, title = "Could not load data" }: { error: string | null; title?: string }) {
  if (!error) return null;
  return (
    <MessageBar intent="error">
      <MessageBarBody>
        <MessageBarTitle>{title}</MessageBarTitle>
        {error}
      </MessageBarBody>
    </MessageBar>
  );
}

/** Confirmation dialog; with `typeToConfirm` the user must type the word before confirming. */
export function ConfirmDialog({
  open,
  title,
  children,
  confirmLabel,
  danger,
  typeToConfirm,
  onConfirm,
  onClose,
}: {
  open: boolean;
  title: string;
  children: ReactNode;
  confirmLabel: string;
  danger?: boolean;
  typeToConfirm?: string;
  onConfirm: () => void;
  onClose: () => void;
}) {
  const [typed, setTyped] = useState("");
  const ready = !typeToConfirm || typed.trim().toUpperCase() === typeToConfirm;
  const close = () => {
    setTyped("");
    onClose();
  };
  return (
    <Dialog open={open} onOpenChange={(_, d) => !d.open && close()}>
      <DialogSurface>
        <DialogBody>
          <DialogTitle>{title}</DialogTitle>
          <DialogContent>
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              {children}
              {typeToConfirm && (
                <Field label={`Type ${typeToConfirm} to confirm`}>
                  <Input value={typed} onChange={(_, d) => setTyped(d.value)} autoFocus />
                </Field>
              )}
            </div>
          </DialogContent>
          <DialogActions>
            <Button onClick={close}>Cancel</Button>
            <Button
              appearance="primary"
              disabled={!ready}
              style={danger && ready ? { background: palette.red } : undefined}
              onClick={() => {
                setTyped("");
                onConfirm();
              }}
            >
              {confirmLabel}
            </Button>
          </DialogActions>
        </DialogBody>
      </DialogSurface>
    </Dialog>
  );
}

const KIND_COLOR: Record<DayKind, "informative" | "brand" | "important"> = {
  history: "informative",
  featured: "brand",
  live: "important",
};
const STATUS_COLOR: Record<DayStatus, "success" | "warning" | "informative" | "danger"> = {
  open: "success",
  awaiting_approval: "warning",
  closed: "informative",
  interrupted: "danger",
};

export const KindBadge = ({ kind }: { kind: DayKind }) => (
  <Badge appearance="tint" color={KIND_COLOR[kind]}>
    {kind}
  </Badge>
);

export const StatusBadge = ({ status }: { status: DayStatus }) => (
  <Badge appearance={status === "open" ? "filled" : "tint"} color={STATUS_COLOR[status]}>
    {status.replace("_", " ")}
  </Badge>
);

export const SEVERITY_COLOR: Record<Severity, string> = {
  info: palette.muted,
  warn: palette.amber,
  alert: palette.red,
  success: palette.green,
};

export const usd = (n: number | null | undefined, digits = 2) =>
  n === null || n === undefined ? "–" : `$${n.toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
export const pct = (x: number | null | undefined, digits = 1) =>
  x === null || x === undefined ? "–" : `${(x * 100).toFixed(digits)}%`;
export const ms = (x: number | null | undefined) => (x === null || x === undefined ? "–" : `${Math.round(x)} ms`);

export const AUTONOMY_LABEL = ["L0 shadow", "L1 approve every action", "L2 recommend", "L3 act within limits", "L4 autonomous drafts"];

export const AGENT_LABEL: Record<string, string> = {
  liquidity: "Float Forecast & Rebalance",
  fraud: "Agent Fraud Detection",
  kyc: "KYC Onboarding",
  support: "Agent Support",
  reporting: "Regulatory Reporting",
};

/** Control Center deep link for a day. */
export const controlCenterLink = (date: string) => `/?date=${date}&view=day`;
