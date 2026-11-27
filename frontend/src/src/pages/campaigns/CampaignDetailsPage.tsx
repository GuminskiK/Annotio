import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { getCampaign, type Campaign } from "@/api/campaigns";
import { listTasks, type Task } from "@/api/tasks";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export default function CampaignDetailsPage() {
  const { campaignId } = useParams();
  const navigate = useNavigate();
  const [campaign, setCampaign] = useState<Campaign | null>(null);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!campaignId) return;
    Promise.all([
      getCampaign(campaignId),
      listTasks({ page: 1, page_size: 100, campaign_id: campaignId }),
    ])
      .then(([campaignData, taskPage]) => {
        setCampaign(campaignData);
        setTasks(taskPage.items);
      })
      .catch(() => setError("Nie udało się pobrać szczegółów kampanii."))
      .finally(() => setLoading(false));
  }, [campaignId]);

  if (loading) return <main className="p-8 text-center text-muted-foreground">Ładowanie kampanii...</main>;
  if (error || !campaign) return <main className="p-8 text-center text-destructive">{error || "Nie znaleziono kampanii."}</main>;

  return (
    <main className="mx-auto w-full max-w-5xl space-y-6 p-6">
      <Button variant="ghost" onClick={() => navigate("/campaigns/mine")}>← Moje kampanie</Button>
      <Card>
        <CardHeader className="flex-row items-start justify-between gap-4">
          <div>
            <CardTitle className="text-2xl">{campaign.title}</CardTitle>
            <p className="mt-2 text-sm text-muted-foreground">{campaign.description}</p>
          </div>
          <span className="rounded-full bg-muted px-3 py-1 text-sm capitalize">{campaign.status}</span>
        </CardHeader>
        <CardContent className="grid gap-3 text-sm sm:grid-cols-2">
          <p><span className="text-muted-foreground">Akceptacja:</span> {campaign.acceptance_strategy}</p>
          <p><span className="text-muted-foreground">Zablokowany budżet:</span> {campaign.locked_budget ?? "—"}</p>
          <p className="break-all sm:col-span-2"><span className="text-muted-foreground">ID:</span> {campaign.id}</p>
        </CardContent>
      </Card>
      <section className="space-y-3">
        <h2 className="text-xl font-semibold">Taski kampanii</h2>
        {tasks.length === 0 ? (
          <Card><CardContent className="p-6 text-sm text-muted-foreground">Ta kampania nie ma jeszcze tasków.</CardContent></Card>
        ) : tasks.map((task) => (
          <Card key={task.id}>
            <CardContent className="flex flex-wrap items-center justify-between gap-4 p-4">
              <div>
                <p className="font-medium">{String(task.data_json.instruction || "Task bez tytułu")}</p>
                <p className="mt-1 text-xs text-muted-foreground">
                  {task.reward} · {task.required_assignments} wymaganych wykonań · {task.task_content_type}
                </p>
              </div>
              <Button variant="outline" onClick={() => navigate(`/tasks/${task.id}/details`)}>
                Szczegóły taska
              </Button>
            </CardContent>
          </Card>
        ))}
        <Button onClick={() => navigate(`/tasks/new?campaign_id=${campaign.id}`)}>Dodaj task</Button>
      </section>
    </main>
  );
}
