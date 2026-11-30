import type { AgentName } from "../contracts";

export interface AgentMeta {
  name: AgentName;
  label: string;
  short: string;
  role: string;
  levelLabel: string;
  kpi: string;
}

export const AGENT_META: Record<AgentName, AgentMeta> = {
  liquidity: {
    name: "liquidity", label: "Float Forecast & Rebalance", short: "Liquidity",
    role: "Forecasts shortages and moves e-float or cash before outlets run dry",
    levelLabel: "L3 · acts within limits", kpi: "Float-out rate",
  },
  fraud: {
    name: "fraud", label: "Agent Fraud Detection", short: "Fraud",
    role: "Investigates alerts, challenges itself, requests suspensions",
    levelLabel: "L2 · recommends", kpi: "Fraud losses",
  },
  kyc: {
    name: "kyc", label: "KYC Onboarding", short: "Onboarding",
    role: "Runs onboarding checks; approves clean files, escalates the rest",
    levelLabel: "L3 · acts within limits", kpi: "Time to decision",
  },
  support: {
    name: "support", label: "Agent Support", short: "Support",
    role: "Answers outlets on USSD and chat; hands off when needed",
    levelLabel: "L3 · own account only", kpi: "Deflection",
  },
  reporting: {
    name: "reporting", label: "Regulatory Reporting", short: "Reporting",
    role: "Drafts returns and STRs; every figure computed by code",
    levelLabel: "L4 · autonomous drafts", kpi: "Numeric fidelity",
  },
};

export const LEVEL_TEXT: Record<number, string> = {
  0: "L0 · shadow",
  1: "L1 · every action approved",
  2: "L2 · recommends",
  3: "L3 · acts within limits",
  4: "L4 · autonomous drafts",
};
