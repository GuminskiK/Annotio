import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { getMyTasks, type Task } from "@/api/tasks";
import { getMyCampaigns, type Campaign } from "@/api/campaigns";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";

export default function MyTasksPage() {
  const navigate = useNavigate();
  const [tasks, setTasks] = useState<Task[]>([]);
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    Promise.all([getMyTasks(), getMyCampaigns()])
      .then(([myTasks, myCampaigns]) => {
        setTasks(myTasks);
        setCampaigns(myCampaigns);
      })
      .catch(() => setError("Nie udało się pobrać tasków lub kampanii."))
      .finally(() => setLoading(false));
  }, []);

  const campaignNames = new Map(campaigns.map((campaign) => [campaign.id, campaign.title]));

  return (
    <main className="mx-auto w-full max-w-7xl space-y-6 p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">Moje taski</h1>
        </div>
        <Button onClick={() => navigate("/tasks/new")}>Utwórz task</Button>
      </div>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {loading ? (
        <p className="text-muted-foreground">Ładowanie tasków...</p>
      ) : tasks.length === 0 ? (
        <Card><CardContent className="p-8 text-center text-muted-foreground">Nie masz jeszcze tasków.</CardContent></Card>
      ) : (
        <Card>
          <CardContent className="p-0">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[850px] text-left text-sm">
                <thead className="border-b text-muted-foreground">
                  <tr>
                    <th className="p-4">Task</th>
                    <th className="p-4">Reward</th>
                    <th className="p-4">Wymagane wykonania</th>
                    <th className="p-4">Treść</th>
                    <th className="p-4">Odpowiedź</th>
                    <th className="p-4">Campaign</th>
                    <th className="p-4" />
                  </tr>
                </thead>
                <tbody>
                  {tasks.map((task) => (
                    <tr key={task.id} className="border-b last:border-0">
                      <td className="max-w-sm p-4">
                        <p className="line-clamp-2 font-medium">
                          {String(task.data_json.instruction || "Task bez tytułu")}
                        </p>
                      </td>
                      <td className="p-4">{task.reward}</td>
                      <td className="p-4">{task.required_assignments}</td>
                      <td className="p-4">{task.task_content_type}</td>
                      <td className="p-4">{task.task_answer_type}</td>
                      <td className="max-w-40 p-4">{campaignNames.get(task.campaign_id) || "—"}</td>
                      <td className="p-4">
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => navigate(`/tasks/${task.id}/details`)}
                        >
                          Szczegóły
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
    </main>
  );
}
