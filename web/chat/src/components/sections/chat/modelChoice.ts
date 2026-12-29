import type { Model } from "services/api/types";

// The server's model list (GET /api/v1/models) decides what the composer offers (ADR 0030).
// Until it answers, or if it fails, only our own model is offered: never a model the server
// may not serve, and never Claude by default.
export const ownModel: Model = {
  id: "reason",
  name: "Utinix Reason",
  desc: "Our own model, on our servers",
  contextLen: 32_768,
  enabled: true,
  external: false,
};

/**
 * The models to show: the server's enabled ones, or our own model alone. `hideOwn` leaves ours out
 * when there is another (VITE_HIDE_OWN_MODEL, for a demo on a machine that cannot run it).
 */
export const offeredModels = (fromServer: Model[] | undefined, hideOwn = false): Model[] => {
  const enabled = (fromServer ?? []).filter((m) => m.enabled);
  const others = hideOwn ? enabled.filter((m) => m.id !== ownModel.id) : [];
  if (others.length > 0) return others;
  return enabled.length > 0 ? enabled : [ownModel];
};

/** The model actually in use: the picked one if it is offered, else the first offered. */
export const currentModel = (offered: Model[], pickedId: string): Model =>
  offered.find((m) => m.id === pickedId) ?? offered[0] ?? ownModel;

/** The line shown under a model in the menu. An outside model says the question leaves. */
export const modelCaption = (m: Model): string =>
  m.external
    ? "Sent outside your network to the provider"
    : `${m.desc ?? "On our servers"} · ${(m.contextLen / 1000).toFixed(0)}k ctx`;

/** The name shown under an answer: the model's name when the menu has it, else its id. */
export const modelName = (offered: Model[], id: string): string =>
  offered.find((m) => m.id === id)?.name ?? (id === ownModel.id ? ownModel.name : id);
