import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { getAuditorReviewQueue, type AuditorReviewQueueItem } from "@/api/assignments";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export default function AuditorReviewQueuePage() {
  const navigate = useNavigate();
  const [items, setItems] = useState<AuditorReviewQueueItem[]>([]);
  const [loading, setLoading] = useState(true);

  const loadQueue = useCallback(async () => {
    setLoading(true);
    try {
      setItems(await getAuditorReviewQueue());
    } catch {
      toast.error("Could not load tasks for review.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadQueue();
  }, [loadQueue]);

  return (
    <main className="mx-auto w-full max-w-7xl space-y-6 p-6 text-left">
      <div>
        <h1 className="text-2xl font-semibold">Tasks for review</h1>
        <p className="text-sm text-muted-foreground">Submissions from campaigns you have been assigned to review.</p>
      </div>
      {loading ? <p className="text-sm text-muted-foreground">Loading review queue...</p> : items.length === 0 ? (
        <Card><CardContent className="py-6 text-sm text-muted-foreground">No tasks are waiting for your review.</CardContent></Card>
      ) : items.map((item) => (
        <Card key={item.assignment_id}>
          <CardHeader className="flex flex-row items-start justify-between gap-4">
            <div className="min-w-0">
              <CardTitle className="text-base">{item.instruction || `Task ${item.task_id}`}</CardTitle>
              <p className="mt-1 text-sm text-muted-foreground">{item.campaign_title}</p>
              <p className="mt-1 text-xs text-muted-foreground">
                Submitted: {item.submitted_at ? new Date(item.submitted_at).toLocaleString("en-US") : "—"}
              </p>
            </div>
            <Button onClick={() => navigate(`/assignments/${item.assignment_id}/review`)}>
              Review submission
            </Button>
          </CardHeader>
        </Card>
      ))}
    </main>
  );
}
