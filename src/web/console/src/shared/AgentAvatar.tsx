import {
  ArrowSwap24Regular, DocumentText24Regular, Headset24Regular, PersonAdd24Regular, ShieldError24Regular,
} from "@fluentui/react-icons";
import type { ComponentType, CSSProperties } from "react";
import type { AgentName } from "../contracts";
import "./shared.css";
import { agentColors } from "./theme";

const ICONS: Record<AgentName, ComponentType<{ style?: CSSProperties }>> = {
  liquidity: ArrowSwap24Regular,
  fraud: ShieldError24Regular,
  kyc: PersonAdd24Regular,
  support: Headset24Regular,
  reporting: DocumentText24Regular,
};

/** Coloured round avatar for an AI agent; `active` adds a soft pulsing ring. */
export function AgentAvatar({ agent, size = 36, active = false }: { agent: AgentName; size?: number; active?: boolean }) {
  const Icon = ICONS[agent];
  const color = agentColors[agent];
  return (
    <span
      style={{
        position: "relative",
        width: size,
        height: size,
        flex: "none",
        borderRadius: "50%",
        background: `linear-gradient(145deg, ${color}, ${color}CC)`,
        color: "#fff",
        display: "inline-flex",
        alignItems: "center",
        justifyContent: "center",
        boxShadow: `0 4px 12px ${color}55`,
      }}
    >
      {active ? (
        <span
          className="afn-pulse-ring"
          style={{ position: "absolute", inset: -4, borderRadius: "50%", border: `2px solid ${color}`, pointerEvents: "none" }}
        />
      ) : null}
      <Icon style={{ width: size * 0.56, height: size * 0.56, fontSize: size * 0.56 }} />
    </span>
  );
}
