// What the publish card decides, kept apart from the components.

import { when } from "./format";
import type { ChangesetDetail as Detail, Me, PublishRequest } from "./types";

export const PUBLISHERS = new Set(["owner", "publisher"]);

export function inFlight(detail: Detail): PublishRequest | undefined {
  return detail.requests.find((r) => r.status === "pending" || r.status === "running");
}

// Everyone the server counts as an author, as far as this screen knows: the
// opener and each draft's author. The server also counts anyone who saved
// into a draft, and has the last word.
export function wroteIt(detail: Detail, me: Me | undefined): boolean {
  if (!me) return false;
  return (
    detail.author === me.email ||
    detail.drafts.some((d) => d.author === me.email) ||
    detail.ingredients.some((d) => d.author === me.email)
  );
}

export interface Gate {
  label: string;
  note: string;
  state: "done" | "todo" | "later";
}

export function gates(detail: Detail): Gate[] {
  const lines = detail.report?.looser_lines ?? [];
  const ticked = lines.filter((line) => detail.ticks.some((t) => t.line === line));
  const confirmed = ticked.length === lines.length;
  const current = detail.report_current && detail.report?.passed === true;
  return [
    {
      label:
        lines.length === 0
          ? "No food-rule answer gets looser"
          : "Every looser answer is confirmed",
      note:
        lines.length === 0
          ? "Nothing needs a reviewer’s tick."
          : `${ticked.length} of ${lines.length}, by a reviewer who didn’t write the change.`,
      state: confirmed ? "done" : "todo",
    },
    {
      label: "The checks are current",
      note: current
        ? `Nothing in the changeset changed since the ${when(detail.checked_at)} check.`
        : "Run the checks again: something changed since the last one.",
      state: current ? "done" : "todo",
    },
    {
      label: "Checked again by the publisher",
      note:
        "Loader, content rules and the food-safety diff, with the catalog and code " +
        "production runs, and still based on what’s live. Happens when you press Publish.",
      state: "later",
    },
  ];
}
