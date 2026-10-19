import { faultCopy } from "@formflex/design-tokens";

import type { Fault, SyncState } from "./types";

/** Plain-language strings (UX-06). Keep medical claims out (SRS 3.10). */
export const faultLabel = (f: Fault) => faultCopy[f]?.short ?? "Check form";

export const syncLabel: Record<SyncState, string> = {
  pending: "Saved on your phone",
  failed: "Saved on your phone, will send later",
  synced: "Sent to your therapist",
};
