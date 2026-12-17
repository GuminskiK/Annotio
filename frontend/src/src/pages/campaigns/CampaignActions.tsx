import type { Campaign } from "@/api/campaigns";
import type { Task } from "@/api/tasks";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";

type Props = {
  campaign: Campaign;
  tasks: Task[];
  publishPending: boolean;
  pausePending: boolean;
  resumePending: boolean;
  deletePending: boolean;
  handlePublish: () => void;
  handlePause: () => void;
  handleResume: () => void;
  handleEndCampaign: () => void;
  handleDeleteCampaign: () => void;
};

export function CampaignActions({
  campaign, tasks, publishPending, pausePending, resumePending, deletePending,
  handlePublish, handlePause, handleResume, handleEndCampaign, handleDeleteCampaign,
}: Props) {
  return (
    <Card className="mt-6">
      <CardContent className="flex flex-wrap gap-2 p-4">
        {campaign.status === "draft" && (
          <Button onClick={() => void handlePublish()} disabled={publishPending || tasks.length === 0}>
            {publishPending ? "Publishing..." : "Publish campaign"}
          </Button>
        )}
        {campaign.status === "active" && (
          <Button variant="outline" onClick={() => void handlePause()} disabled={pausePending}>
            {pausePending ? "Pausing..." : "Pause campaign"}
          </Button>
        )}
        {campaign.status === "paused" && (
          <>
            <Button onClick={() => void handleResume()} disabled={resumePending || tasks.every((task) => !task.active)}>
              {resumePending ? "Resuming..." : "Resume campaign"}
            </Button>
            <Button variant="destructive" onClick={() => void handleEndCampaign()} disabled={deletePending}>
              {deletePending ? "Ending..." : "End campaign"}
            </Button>
          </>
        )}
        {campaign.status === "draft" && (
          <Button variant="destructive" onClick={() => void handleDeleteCampaign()} disabled={deletePending}>
            {deletePending ? "Deleting..." : "Delete campaign"}
          </Button>
        )}
        {campaign.status === "draft" && tasks.length === 0 && (
          <p className="basis-full text-xs text-muted-foreground">
            Add at least one task before publishing.
          </p>
        )}
      </CardContent>
    </Card>
  );
}
