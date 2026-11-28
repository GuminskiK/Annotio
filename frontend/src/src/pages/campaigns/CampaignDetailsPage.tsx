import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import {
  getCampaign,
  getCampaignAuditors,
  inviteCampaignAuditor,
  removeCampaignAuditor,
  type Campaign,
  type CampaignAuditor,
} from "@/api/campaigns";
import { exportCampaignResults, listTasks, type Task } from "@/api/tasks";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { downloadJson } from "@/lib/downloadJson";
import { useAuth } from "@/context/AuthContext";

export default function CampaignDetailsPage() {
  const { campaignId } = useParams();
  const navigate = useNavigate();
  const { user } = useAuth();
  const [campaign, setCampaign] = useState<Campaign | null>(null);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [auditors, setAuditors] = useState<CampaignAuditor[]>([]);
  const [auditorUsername, setAuditorUsername] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [invitePending, setInvitePending] = useState(false);
  const isOwner = campaign?.client_id === user?.id;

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

  const loadAuditors = useCallback(async () => {
    if (!campaignId || !isOwner) return;
    try {
      setAuditors(await getCampaignAuditors(campaignId));
    } catch {
      toast.error("Nie udało się pobrać listy audytorów kampanii.");
    }
  }, [campaignId, isOwner]);

  useEffect(() => {
    void loadAuditors();
  }, [loadAuditors]);

  const handleInviteAuditor = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!campaignId || !auditorUsername.trim()) return;
    setInvitePending(true);
    try {
      await inviteCampaignAuditor(campaignId, auditorUsername.trim());
      setAuditorUsername("");
      toast.success("Audytor został przypisany do kampanii.");
      await loadAuditors();
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Nie udało się dodać audytora.");
    } finally {
      setInvitePending(false);
    }
  };

  const handleRemoveAuditor = async (auditor: CampaignAuditor) => {
    if (!campaignId || !window.confirm(`Usunąć ${auditor.username} z kampanii?`)) return;
    try {
      await removeCampaignAuditor(campaignId, auditor.auditor_id);
      toast.success("Audytor został usunięty z kampanii.");
      await loadAuditors();
    } catch {
      toast.error("Nie udało się usunąć audytora.");
    }
  };

  const handleCampaignExport = async () => {
    if (!campaignId) return;
    try {
      const results = await exportCampaignResults(campaignId);
      if (results.results.length === 0) {
        toast.info("Kampania nie ma jeszcze pozytywnie zakończonych tasków z wynikami.");
        return;
      }
      downloadJson(`kampania-${campaignId}-wyniki.json`, results);
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Nie udało się pobrać wyników kampanii.");
    }
  };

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
      {isOwner && (
        <Card>
          <CardHeader><CardTitle>Audytorzy kampanii</CardTitle></CardHeader>
          <CardContent className="space-y-4">
            <p className="text-sm text-muted-foreground">
              Dodaj istniejące konto z rolą auditor. Przypisany audytor może oceniać przesłane wyniki tej kampanii.
            </p>
            <form className="flex flex-col gap-2 sm:flex-row" onSubmit={(event) => void handleInviteAuditor(event)}>
              <Input
                value={auditorUsername}
                onChange={(event) => setAuditorUsername(event.target.value)}
                placeholder="Nazwa użytkownika audytora"
                minLength={3}
                maxLength={40}
                required
              />
              <Button type="submit" disabled={invitePending}>
                {invitePending ? "Dodawanie..." : "Dodaj audytora"}
              </Button>
            </form>
            {auditors.length === 0 ? (
              <p className="text-sm text-muted-foreground">Do kampanii nie przypisano jeszcze audytorów.</p>
            ) : (
              <ul className="space-y-2">
                {auditors.map((auditor) => (
                  <li key={auditor.auditor_id} className="flex items-center justify-between gap-3 rounded-md border p-3">
                    <span>{auditor.username}</span>
                    <Button type="button" variant="outline" size="sm" onClick={() => void handleRemoveAuditor(auditor)}>
                      Usuń
                    </Button>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>
      )}
      <section className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-xl font-semibold">Taski kampanii</h2>
          {isOwner && (
            <Button variant="outline" onClick={() => void handleCampaignExport()}>
              Pobierz wyniki zakończonych tasków
            </Button>
          )}
        </div>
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
