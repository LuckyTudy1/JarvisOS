import { useState } from "react";
import { api, Approval } from "../api";
import { fmtTime, useAction, useSession } from "../hooks";
import { Badge, Button, Empty, Json, Modal, ReauthDialog } from "./ui";

const ACTION_LABELS: Record<string, string> = {
  "email.send": "Send an email",
  "plugins.install": "Install a plugin",
  "permissions.change": "Change permissions",
  "firmware.update": "Update device firmware",
  "updates.install": "Update, roll back or restore",
};

export function ApprovalsDialog(props: {
  approvals?: { pending: Approval[]; recent: Approval[] };
  reload: () => Promise<void>;
  onClose: () => void;
}) {
  const { me } = useSession();
  const { run } = useAction();
  const [approving, setApproving] = useState<Approval | null>(null);
  const [details, setDetails] = useState<string | null>(null);
  const pending = props.approvals?.pending ?? [];
  const recent = (props.approvals?.recent ?? []).filter((a) => a.status !== "pending").slice(0, 8);
  const canDecide = me.role === "owner" || me.role === "admin";

  return (
    <Modal title="Approvals" onClose={props.onClose} wide>
      <p className="muted">
        Sensitive actions wait here until an owner or admin confirms them with their password or PIN. A voice command alone can
        never approve one.
      </p>
      <div className="list mt">
        {pending.length === 0 && <Empty>Nothing is waiting for approval.</Empty>}
        {pending.map((a) => (
          <div className="list-item" key={a.id}>
            <div className="grow stack-sm">
              <div className="row gap wrap">
                <Badge tone="warn">{ACTION_LABELS[a.action] ?? a.action}</Badge>
                <span className="muted small">
                  requested by {a.requested_by} · expires {fmtTime(a.expires, true)}
                </span>
              </div>
              <div>{a.summary}</div>
              {details === a.id && <Json value={a.details} />}
            </div>
            <Button small variant="ghost" onClick={() => setDetails(details === a.id ? null : a.id)}>
              Details
            </Button>
            {canDecide && (
              <>
                <Button small variant="danger" onClick={() => void run(() => api.post(`/approvals/${a.id}/deny`), "Denied").then(props.reload)}>
                  Deny
                </Button>
                <Button small variant="primary" onClick={() => setApproving(a)}>
                  Approve…
                </Button>
              </>
            )}
          </div>
        ))}
      </div>
      {recent.length > 0 && (
        <>
          <div className="section-label">Recent decisions</div>
          <div className="list">
            {recent.map((a) => (
              <div className="list-item small" key={a.id}>
                <Badge tone={a.status === "approved" ? "ok" : a.status === "failed" ? "bad" : "dim"}>{a.status}</Badge>
                <span className="grow">{a.summary}</span>
                {a.result != null && <span className="muted">{String(a.result).slice(0, 140)}</span>}
              </div>
            ))}
          </div>
        </>
      )}
      {approving && (
        <ReauthDialog
          title="Approve this action"
          description={approving.summary}
          confirmLabel="Approve"
          onClose={() => setApproving(null)}
          onConfirm={async (cred) => {
            const r = await run(() => api.post<Approval>(`/approvals/${approving.id}/approve`, cred));
            if (!r) return false;
            await props.reload();
            return true;
          }}
        />
      )}
    </Modal>
  );
}
