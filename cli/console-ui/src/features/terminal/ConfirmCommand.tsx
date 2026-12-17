import type { ReactNode } from "react";
import { ConfirmDialog } from "@/ui";
import { commandText } from "./args";

export interface CommandRequest {
  /** The question, without the question mark: "Restart the models". */
  title: string;
  args: string[];
  slow?: boolean;
  /** What it does, when the default sentence is not specific enough. */
  note?: ReactNode;
  danger?: boolean;
  /** The confirm button's word; "Run" unless given. */
  confirmLabel?: string;
}

/** Ask before a command that changes what is running or stored. Shows exactly what will run. */
export function ConfirmCommand({
  request,
  onClose,
  onConfirm,
}: {
  request: CommandRequest | null;
  onClose: () => void;
  onConfirm: (request: CommandRequest) => void;
}) {
  return (
    <ConfirmDialog
      open={request !== null}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={request ? `${request.title}?` : ""}
      confirmLabel={request?.confirmLabel ?? "Run"}
      danger={request?.danger === true}
      onConfirm={() => {
        if (request) onConfirm(request);
      }}
    >
      {request && (
        <>
          <p className="mono rounded-md border border-line bg-surface px-2.5 py-1.5 text-xs break-all text-ink">
            utinix {commandText(request.args)}
          </p>
          <p className="pt-3">
            {request.note ?? "This changes what is running or stored on this machine."}
            {request.slow === true && " It usually takes more than 10 seconds."}
          </p>
        </>
      )}
    </ConfirmDialog>
  );
}
