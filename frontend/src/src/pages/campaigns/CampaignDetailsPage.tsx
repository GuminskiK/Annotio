import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import {
  activateCampaign,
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
  const [publishPending, setPublishPending] = useState(false);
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
      .catch(() => setError("Could not load campaign details."))
      .finally(() => setLoading(false));
  }, [campaignId]);

  const loadAuditors = useCallback(async () => {
    if (!campaignId || !isOwner) return;
    try {
      setAuditors(await getCampaignAuditors(campaignId));
    } catch {
      toast.error("Could not load the campaign auditor list.");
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
      toast.success("The auditor was assigned to the campaign.");
      await loadAuditors();
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Could not add the auditor.");
    } finally {
      setInvitePending(false);
    }
  };

  const handleRemoveAuditor = async (auditor: CampaignAuditor) => {
    if (!campaignId || !window.confirm(`Remove ${auditor.username} from this campaign?`)) return;
    try {
      await removeCampaignAuditor(campaignId, auditor.auditor_id);
      toast.success("The auditor was removed from the campaign.");
      await loadAuditors();
    } catch {
      toast.error("Could not remove the auditor.");
    }
  };

  const handlePublish = async () => {
    if (!campaignId) return;
    setPublishPending(true);
    try {
      setCampaign(await activateCampaign(campaignId));
      toast.success("The campaign has been published.");
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Could not publish the campaign.");
    } finally {
      setPublishPending(false);
    }
  };

  const handleCampaignExport = async () => {
    if (!campaignId) return;
    try {
      const results = await exportCampaignResults(campaignId);
      if (results.results.length === 0) {
        toast.info("The campaign has no successfully completed tasks with results yet.");
        return;
      }
      downloadJson(`campaign-${campaignId}-results.json`, results);
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Could not download campaign results.");
    }
  };

  if (loading) return <main className="p-8 text-center text-muted-foreground">Loading campaign...</main>;
  if (error || !campaign) return <main className="p-8 text-center text-destructive">{error || "Campaign not found."}</main>;

  return (
    <main className="mx-auto w-full max-w-5xl space-y-6 p-6">
      <Card>
        <CardHeader className="flex-row items-start gap-4">
          <div>
            <CardTitle className="text-3xl">{campaign.title}</CardTitle>
            <p className="mt-2 text-sm text-muted-foreground">{campaign.description}</p>
          </div>
        </CardHeader>
        <CardContent className="grid gap-3 text-sm sm:grid-cols-3 items-center">
          <span className="rounded-full bg-muted px-3 py-1 text-sm capitalize">Status: {campaign.status}</span>
          <span className="rounded-full bg-muted px-3 py-1 text-sm capitalize">Acceptance: {campaign.acceptance_strategy}</span>
          <span className="rounded-full bg-muted px-3 py-1 text-sm capitalize">Locked budget: {campaign.locked_budget ?? "—"}</span>
        </CardContent>
      </Card>

      <p className="break-all rounded-full bg-muted px-3 py-1 text-sm capitalize"><span className="text-muted-foreground">ID:</span> {campaign.id}</p>

      {isOwner && campaign.status === "draft" && (
        <Card className="mt-6">
          <CardContent>
            <div className="sm:col-span-2">
              <Button onClick={() => void handlePublish()} disabled={publishPending || tasks.length === 0}>
                {publishPending ? "Publishing..." : "Publish campaign"}
              </Button>
              {tasks.length === 0 && (
                <p className="mt-2 text-xs text-muted-foreground">Add at least one task before publishing.</p>
              )}
            </div>
          </CardContent>
        </Card>
          )}

      {isOwner && (
        <Card className="mt-6">
          <CardHeader><CardTitle className="text-left text-lg">Campaign auditors</CardTitle></CardHeader>
          <CardContent className="space-y-4">
            <p className="text-sm text-muted-foreground pb-2 text-left">
              Add an existing account with the auditor role. Assigned auditors can review submissions for this campaign.
            </p>
            <form className="flex flex-col gap-2 sm:flex-row" onSubmit={(event) => void handleInviteAuditor(event)}>
              <Input
                value={auditorUsername}
                onChange={(event) => setAuditorUsername(event.target.value)}
                placeholder="Auditor username"
                minLength={3}
                maxLength={40}
                required
              />
              <Button type="submit" disabled={invitePending}>
                {invitePending ? "Adding..." : "Add auditor"}
              </Button>
            </form>
            {auditors.length === 0 ? (
              <p className="text-sm text-muted-foreground">No auditors have been assigned to this campaign yet.</p>
            ) : (
              <ul className="space-y-2">
                {auditors.map((auditor) => (
                  <li key={auditor.auditor_id} className="flex items-center justify-between gap-3 rounded-md border p-3">
                    <span>{auditor.username}</span>
                    <Button type="button" variant="outline" size="sm" onClick={() => void handleRemoveAuditor(auditor)}>
                      Remove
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
          <h2 className="text-xl font-semibold">Campaign tasks</h2>
          {isOwner && (
            <div className="flex flex-wrap gap-2">
              <Button onClick={() => navigate(`/tasks/new?campaign_id=${campaign.id}`)}>Add task</Button>
              <Button variant="outline" onClick={() => void handleCampaignExport()}>
                Download completed task results
              </Button>
            </div>
          )}
        </div>
        {tasks.length === 0 ? (
          <Card><CardContent className="p-6 text-sm text-muted-foreground">This campaign has no tasks yet.</CardContent></Card>
        ) : (
          <Card>
            <CardContent className="p-0">
              <div className="overflow-x-auto">
                <table className="w-full min-w-[700px] text-left text-sm">
                  <thead className="border-b text-muted-foreground">
                    <tr>
                      <th className="p-4">Task</th>
                      <th className="p-4">Reward</th>
                      <th className="p-4">Required submissions</th>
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
                        <td className="p-4">{task.required_assignments}</td>
                        <td className="p-4">{task.task_content_type}</td>
                        <td className="p-4">{task.task_answer_type}</td>
                        <td className="p-4">
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => navigate(`/tasks/${task.id}/details`)}
                          >
                            Details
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
