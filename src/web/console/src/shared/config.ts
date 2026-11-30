/** Deployment links shown on the Trust page. Filled from /api/me (`links`) when present, else from build-time env. */
export interface AfnLinks {
  appInsights: string;
  foundry: string;
  docs: string;
}

export const DEFAULT_LINKS: AfnLinks = {
  appInsights: import.meta.env.VITE_AFN_APPINSIGHTS_URL ?? "",
  foundry: import.meta.env.VITE_AFN_FOUNDRY_URL ?? "https://ai.azure.com",
  docs: import.meta.env.VITE_AFN_DOCS_URL ?? "",
};

export function resolveLinks(extra: unknown): AfnLinks {
  const out = { ...DEFAULT_LINKS };
  if (extra && typeof extra === "object") {
    for (const k of Object.keys(out) as (keyof AfnLinks)[]) {
      const v = (extra as Record<string, unknown>)[k];
      if (typeof v === "string" && /^https:\/\//.test(v)) out[k] = v;
    }
  }
  return out;
}
