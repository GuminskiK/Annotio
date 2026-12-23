import { useState } from "react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";

type Props = {
  review: boolean;
  submitError: string;
  fileError: string;
  uploadProgress: number | null;
  draftSaving: boolean;
  draftError: string;
  draftSavedAt: string | null;
  canSaveDraft: boolean;
  uploadingFiles: boolean;
  hasUnsavedChanges: boolean;
  saveDraft: () => void;
  onReview?: (action: "accept" | "reject", reason?: string) => Promise<void>;
  disputeReview?: boolean;
  onResolveDispute?: (decision: "worker_won" | "auditor_won") => Promise<void>;
  submit: () => void;
  canSubmit: boolean;
  submitting: boolean;
};

export function AssignmentActions({
  review, submitError, fileError, uploadProgress, draftSaving, draftError,
  draftSavedAt, canSaveDraft, uploadingFiles, hasUnsavedChanges, saveDraft,
  onReview, disputeReview = false, onResolveDispute, submit, canSubmit, submitting,
}: Props) {
  const [rejectOpen, setRejectOpen] = useState(false);
  const [rejectReason, setRejectReason] = useState("");
  const [reviewPending, setReviewPending] = useState(false);
  const [reviewError, setReviewError] = useState("");

  const reject = async () => {
    const reason = rejectReason.trim();
    if (!reason || !onReview) return;
    setReviewPending(true);
    setReviewError("");
    try {
      await onReview("reject", reason);
      setRejectOpen(false);
      setRejectReason("");
    } catch {
      setReviewError("Could not reject this submission. Please try again.");
    } finally {
      setReviewPending(false);
    }
  };

  const resolveDispute = async (decision: "worker_won" | "auditor_won") => {
    if (!onResolveDispute) return;
    setReviewPending(true);
    setReviewError("");
    try {
      await onResolveDispute(decision);
    } catch {
      setReviewError("Could not resolve this dispute. Please try again.");
    } finally {
      setReviewPending(false);
    }
  };

  return (
    <>
      {!review && submitError && (
        <p className="text-sm text-destructive">{submitError}</p>
      )}
      {!review && fileError && (
        <p className="text-sm text-destructive">{fileError}</p>
      )}
      {!review && uploadProgress !== null && (
        <div className="space-y-1">
          <progress
            className="w-full"
            max={100}
            value={uploadProgress}
            aria-label="Response upload progress"
          />
          <p className="text-xs text-muted-foreground">
            Uploading response files: {Math.round(uploadProgress)}%
          </p>
        </div>
      )}
      {review ? (
        <>
          {disputeReview ? (
            <>
              {reviewError && <p className="text-sm text-destructive">{reviewError}</p>}
              <div className="flex flex-wrap justify-end gap-3">
                <Button
                  type="button"
                  variant="outline"
                  disabled={reviewPending}
                  onClick={() => void resolveDispute("auditor_won")}
                >
                  {reviewPending ? "Resolving..." : "Uphold rejection"}
                </Button>
                <Button
                  type="button"
                  disabled={reviewPending}
                  onClick={() => void resolveDispute("worker_won")}
                >
                  {reviewPending ? "Resolving..." : "Accept worker appeal"}
                </Button>
              </div>
            </>
          ) : (
            <>
              <div className="flex justify-end gap-3">
                <Button variant="destructive" onClick={() => {
                  setReviewError("");
                  setRejectOpen(true);
                }}>Reject</Button>
                <Button onClick={() => onReview?.("accept")}>Approve</Button>
              </div>
              <Dialog open={rejectOpen} onOpenChange={setRejectOpen}>
                <DialogContent>
                  <DialogHeader>
                    <DialogTitle>Reject submission?</DialogTitle>
                    <DialogDescription>
                      Explain what needs to be improved. The worker will see this reason before submitting an appeal.
                    </DialogDescription>
                  </DialogHeader>
                  <label className="block space-y-2 text-sm font-medium" htmlFor="rejection-reason">
                    Rejection reason
                    <textarea
                      id="rejection-reason"
                      className="min-h-28 w-full rounded-md border bg-background px-3 py-2 font-normal"
                      value={rejectReason}
                      onChange={(event) => setRejectReason(event.target.value)}
                      maxLength={4000}
                      required
                    />
                  </label>
                  {reviewError && <p className="text-sm text-destructive">{reviewError}</p>}
                  <DialogFooter>
                    <Button type="button" variant="outline" onClick={() => setRejectOpen(false)} disabled={reviewPending}>
                      Cancel
                    </Button>
                    <Button
                      type="button"
                      variant="destructive"
                      onClick={() => void reject()}
                      disabled={!rejectReason.trim() || reviewPending}
                    >
                      {reviewPending ? "Rejecting..." : "Reject submission"}
                    </Button>
                  </DialogFooter>
                </DialogContent>
              </Dialog>
            </>
          )}
        </>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-3 border-t pt-4">
          <div aria-live="polite" className="text-sm text-muted-foreground">
            {draftSaving
              ? "Saving progress..."
              : draftError
                ? draftError
                : draftSavedAt
                  ? `Saved at ${new Date(draftSavedAt).toLocaleTimeString()}`
                  : "Progress not saved yet"}
          </div>
          <div className="ml-auto flex items-center gap-3">
            <Button
              type="button"
              variant="outline"
              disabled={
                !canSaveDraft ||
                draftSaving ||
                uploadingFiles ||
                !hasUnsavedChanges
              }
              onClick={saveDraft}
            >
              Save now
            </Button>
            <Button
              onClick={submit}
              disabled={!canSubmit || submitting || uploadingFiles}
            >
              {submitting ? "Submitting..." : "Submit response"}
            </Button>
          </div>
        </div>
      )}
    </>
  );
}
