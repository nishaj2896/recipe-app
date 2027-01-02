// Publishing a reviewed changeset (approved mockups "publish-ready" and
// "published"): the gate checklist with the Publish button, and the "What
// happened" timeline of every publish request. The admin only asks; the
// publisher job checks everything again and records what it did.

import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import { api } from "./api";
import { Failure } from "./Failure";
import { when } from "./format";
import { gates, PUBLISHERS, wroteIt, inFlight } from "./publishModel";
import type { ChangesetDetail as Detail, Me, PublishRequest } from "./types";

export function PublishCard({
  detail,
  me,
  onAsked,
}: {
  detail: Detail;
  me: Me | undefined;
  onAsked: (next: Detail) => void;
}) {
  const [reason, setReason] = useState("");
  const publish = useMutation({
    mutationFn: () => api.publish(detail.id, reason.trim()),
    onSuccess: onAsked,
  });
  const list = gates(detail);
  const ready = list.every((g) => g.state !== "todo");
  const waiting = inFlight(detail);
  const role = me?.role ?? "";
  const canPublish = PUBLISHERS.has(role);
  const own = wroteIt(detail, me);
  const needsReason = own && role === "owner";
  // A pending request may be stuck (the job didn't start, or it refused
  // during a deploy): a publisher can start the job again.
  const retry = waiting?.status === "pending" && canPublish && !(own && role !== "owner");
  const blocked = !detail.publishing_on
    ? "Publishing turns on once recipes stop coming from Git. Until then, recipes change through pull requests."
    : detail.ingredient_count && !detail.ingredient_publishing_on
      ? "Ingredient publishing turns on at the catalog switch-over. Until then, ingredients change through pull requests."
      : waiting && !retry
        ? waiting.status === "running"
          ? "The publisher is checking it now."
          : "Waiting for the publisher."
        : !canPublish
          ? "Needs the publisher role."
          : own && role !== "owner"
            ? "You wrote part of this change; another publisher publishes it."
            : !ready
              ? "Finish the steps on the left first."
              : null;
  const what = [
    detail.recipe_count
      ? `${detail.recipe_count} ${detail.recipe_count === 1 ? "recipe" : "recipes"}`
      : "",
    detail.ingredient_count
      ? `${detail.ingredient_count} ${detail.ingredient_count === 1 ? "ingredient" : "ingredients"}`
      : "",
  ]
    .filter(Boolean)
    .join(" and ");
  return (
    <section className="card section publish" aria-label="Publish">
      <h2>Publish</h2>
      <p className="sub">
        Pressing Publish asks the publisher to check everything again against what the app
        runs now. It goes live only if every check passes; otherwise nothing changes and
        you see why.
      </p>
      <div className="publish-body">
        <ul className="gates">
          {list.map((gate) => (
            <li key={gate.label} className={gate.state}>
              <span className="mark" aria-hidden="true">
                {gate.state === "done" ? "✓" : gate.state === "later" ? "…" : ""}
              </span>
              <span>
                <b>{gate.label}</b>
                <small>{gate.note}</small>
              </span>
            </li>
          ))}
        </ul>
        <div className="publish-box">
          <button
            type="button"
            className="btn primary big"
            disabled={
              blocked !== null ||
              publish.isPending ||
              (needsReason && !retry && !reason.trim())
            }
            onClick={() => {
              publish.mutate();
            }}
          >
            {publish.isPending
              ? "Publishing…"
              : retry
                ? "Start again"
                : waiting
                  ? "Publishing…"
                  : `Publish ${what}`}
          </button>
          <p className="small">
            {blocked ??
              (retry
                ? "Waiting for the publisher. If nothing happens within a minute, for example during a deploy, start it again. The request stays as it is."
                : "Live in the app within a minute. A database backup is saved straight after.")}
          </p>
          {canPublish && !blocked && !retry ? (
            needsReason ? (
              <>
                <p className="small">
                  You wrote part of this change. As the owner you may publish it, with a
                  reason for the audit log:
                </p>
                <input
                  className="reason"
                  aria-label="Why it’s right to publish your own change"
                  placeholder="Why it’s right to publish your own change"
                  maxLength={500}
                  value={reason}
                  onChange={(e) => {
                    setReason(e.target.value);
                  }}
                />
              </>
            ) : (
              <p className="small">
                You didn’t write these changes, so no reason is needed.
              </p>
            )
          ) : null}
          <Failure error={publish.error} />
        </div>
      </div>
    </section>
  );
}

export function Timeline({ requests }: { requests: PublishRequest[] }) {
  return (
    <section className="card section" aria-label="What happened">
      <h2>What happened</h2>
      <p className="sub">
        Every publish attempt, with the publisher’s own result. Nothing here can be
        edited.
      </p>
      <ol className="timeline">
        {requests.flatMap((r) => [
          <Event
            key={`${r.id}-asked`}
            at={r.requested_at}
            tone="go"
            title="Publish requested"
            note={r.reason ? `${r.requested_by} · “${r.reason}”` : r.requested_by}
          />,
          r.status === "pending" ? (
            <Event
              key={`${r.id}-wait`}
              at={null}
              tone="wait"
              title="Waiting for the publisher"
            />
          ) : r.status === "running" ? (
            <Event
              key={`${r.id}-run`}
              at={r.started_at}
              tone="wait"
              title="Being checked by the publisher"
            />
          ) : r.status === "published" ? (
            <Event
              key={`${r.id}-done`}
              at={r.finished_at}
              tone="go"
              title="Checked again and published"
              note={r.outcome ?? `Publish #${String(r.publish_counter)}`}
            />
          ) : (
            <Event
              key={`${r.id}-done`}
              at={r.finished_at}
              tone="stop"
              title="Publish refused, nothing changed"
              box={r.outcome ?? "The publisher gave no reason."}
            />
          ),
        ])}
      </ol>
    </section>
  );
}

function Event({
  at,
  tone,
  title,
  note,
  box,
}: {
  at: string | null;
  tone: "go" | "stop" | "wait";
  title: string;
  note?: string;
  box?: string;
}) {
  return (
    <li className={tone}>
      <span className="at">{at ? when(at) : ""}</span>
      <span className="dot" aria-hidden="true" />
      <div>
        <b>{title}</b>
        {note ? <small>{note}</small> : null}
        {box ? (
          <p className="refusal" role="status">
            {box}
          </p>
        ) : null}
      </div>
    </li>
  );
}
