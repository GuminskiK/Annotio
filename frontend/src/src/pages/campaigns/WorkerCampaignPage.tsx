import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { getWorkerCampaignView, type WorkerCampaignView } from "@/api/campaigns";
import { listTasks, type Task } from "@/api/tasks";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export default function WorkerCampaignPage() {
  const { campaignId } = useParams();
  const navigate = useNavigate();
  const [campaign, setCampaign] = useState<WorkerCampaignView | null>(null);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!campaignId) return;
    let active = true;
    Promise.all([
      getWorkerCampaignView(campaignId),
      listTasks({ page: 1, page_size: 100, campaign_id: campaignId, available_only: true }),
    ])
      .then(([campaignView, taskPage]) => {
        if (!active) return;
        setCampaign(campaignView);
        setTasks(taskPage.items);
      })
      .catch(() => {
        if (active) setError("Could not load campaign information.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [campaignId]);

  if (loading) {
    return <main className="p-8 text-center text-muted-foreground">Loading campaign...</main>;
  }
  if (error || !campaign) {
    return <main className="p-8 text-center text-destructive">{error || "Campaign not found."}</main>;
  }

  const stats = campaign.stats;
  const statItems = [
    { label: "Tasks", value: stats.total_tasks },
    { label: "Required submissions", value: stats.total_required_assignments },
    { label: "Accepted", value: stats.total_accepted_assignments },
    { label: "Submitted for review", value: stats.total_submitted_assignments },
    { label: "Reserved", value: stats.total_reserved_assignments },
    { label: "Progress", value: `${stats.overall_progress_percentage.toFixed(1)}%` },
  ];

  return (
    <main className="mx-auto w-full max-w-7xl space-y-6 p-6">
      
      <Card>
        <CardHeader className="flex-row items-start gap-4">
          <div>
            <CardTitle className="text-3xl">{campaign.title}</CardTitle>
            <p className="mt-2 text-sm text-muted-foreground">{campaign.description}</p>
          </div>
        </CardHeader>
        <CardContent className="grid gap-3 text-sm sm:grid-cols-2 items-center">
          <span className="rounded-full bg-muted px-3 py-1 text-sm capitalize">Creator: {campaign.creator_username}</span>
          <span className="rounded-full bg-muted px-3 py-1 text-sm capitalize">Creator rejection rate:
            {campaign.creator_rejection_rate === null
                ? " No ranking data"
                : `${(campaign.creator_rejection_rate * 100).toFixed(1)}%`}</span>
        </CardContent>
      </Card>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Campaign statistics</h2>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {statItems.map((item) => (
            <Card key={item.label}>
              <CardHeader className="pb-2">
                <CardTitle className="text-sm font-medium text-muted-foreground">{item.label}</CardTitle>
              </CardHeader>
              <CardContent className="text-2xl font-semibold">{item.value}</CardContent>
            </Card>
          ))}
        </div>
      </section>

      <section className="space-y-3">
        <h2 className="text-lg font-semibold">Available tasks</h2>
        {tasks.length === 0 ? (
          <Card>
            <CardContent className="p-6 text-sm text-muted-foreground">
              No tasks are available in this campaign.
            </CardContent>
          </Card>
        ) : (
          <Card>
            <CardContent className="p-0">
              <div className="overflow-x-auto">
                <table className="w-full min-w-[700px] text-left text-sm">
                  <thead className="border-b text-muted-foreground">
                    <tr>
                      <th className="p-4">Task</th>
                      <th className="p-4">Reward</th>
                      <th className="p-4">Time</th>
                      <th className="p-4">Content</th>
                      <th className="p-4">Response</th>
                      <th className="p-4" />
                    </tr>
                  </thead>
                  <tbody>
                    {tasks.map((task) => (
                      <tr key={task.id} className="border-b last:border-0">
                        <td className="max-w-sm p-4">
                          <p className="line-clamp-2 font-medium">
                            {String(task.data_json.instruction || "Untitled task")}
                          </p>
                        </td>
                        <td className="p-4">{task.reward}</td>
                        <td className="p-4">{task.time_limit_minutes} min</td>
                        <td className="p-4">{task.task_content_type}</td>
                        <td className="p-4">{task.task_answer_type}</td>
                        <td className="p-4">
                          <Button size="sm" onClick={() => navigate(`/tasks/${task.id}/execute`)}>
                            Start task
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </CardContent>
          </Card>
        )}
      </section>
    </main>
  );
}
