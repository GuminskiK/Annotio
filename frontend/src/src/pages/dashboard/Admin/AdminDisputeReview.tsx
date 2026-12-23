import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  getAdminDispute,
  type AdminDispute,
  resolveAdminDispute,
} from "@/api/assignments";
import { getAssignmentView, type AssignmentView } from "@/api/tasks";
import TaskAssignmentSurface from "@/components/TaskAssignmentSurface";
import { Button } from "@/components/ui/button";

export default function AdminDisputeReview() {
  const { assignmentId } = useParams();
  const navigate = useNavigate();
  const [dispute, setDispute] = useState<AdminDispute | null>(null);
  const [view, setView] = useState<AssignmentView | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!assignmentId) return;
    let active = true;
    Promise.all([getAdminDispute(assignmentId), getAssignmentView(assignmentId)])
      .then(([disputeDetails, assignmentView]) => {
        if (!active) return;
        setDispute(disputeDetails);
        setView(assignmentView);
      })
      .catch(() => {
        if (active) setError("Could not load this dispute or its assignment.");
      });
    return () => {
      active = false;
    };
  }, [assignmentId]);

  if (error) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-4 text-center">
        <p className="text-destructive">{error}</p>
        <Button type="button" variant="outline" onClick={() => navigate("/admin/disputes")}>
          Back to disputes
        </Button>
      </div>
    );
  }

  if (!dispute || !view || !assignmentId) {
    return <p className="p-8 text-center text-muted-foreground">Loading dispute...</p>;
  }

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto flex max-w-4xl items-center justify-between gap-4 px-6 pt-6">
        <div>
          <h1 className="text-xl font-semibold text-left">Resolve dispute</h1>
          <p className="text-sm text-muted-foreground text-left">
            {dispute.campaign_title}
          </p>
        </div>
      </div>
      <TaskAssignmentSurface
        view={view}
        review
        onSubmit={async () => undefined}
        disputeContext={{
          rejectionReason: dispute.rejection_reason,
          workerReason: dispute.worker_reason,
        }}
        onResolveDispute={async (decision) => {
          await resolveAdminDispute(assignmentId, decision);
          navigate("/admin/disputes");
        }}
      />
    </div>
  );
}
