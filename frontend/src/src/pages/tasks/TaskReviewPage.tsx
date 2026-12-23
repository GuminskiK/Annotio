import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import TaskAssignmentSurface from "@/components/TaskAssignmentSurface";
import { getAssignmentView, reviewAssignment, type AssignmentView } from "@/api/tasks";
import { useAuth } from "@/context/AuthContext";

export default function TaskReviewPage() {
  const { assignmentId } = useParams();
  const navigate = useNavigate();
  const { user } = useAuth();
  const [view, setView] = useState<AssignmentView | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!assignmentId) return;
    getAssignmentView(assignmentId).then(setView).catch((requestError: any) => setError(requestError.response?.data?.detail || "Could not load the submission."));
  }, [assignmentId]);

  if (error) return <main className="p-8 text-center text-destructive">{error}</main>;
  if (!view) return <main className="p-8 text-center text-muted-foreground">Loading submission...</main>;

  const returnPath = user?.roles?.includes("auditor") ? "/auditor/reviews" : "/my-tasks";
  return <TaskAssignmentSurface view={view} review onSubmit={async () => undefined} onReview={async (action, reason) => { if (assignmentId) await reviewAssignment(assignmentId, action, reason); navigate(returnPath); }} />;
}
