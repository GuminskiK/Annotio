import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import {
  activateCampaign,
  deleteCampaign,
  endCampaign,
  getCampaign,
  getCampaignAuditors,
  inviteCampaignAuditor,
  pauseCampaign,
  removeCampaignAuditor,
  resumeCampaign,
  updateCampaign,
  type Campaign,
  type CampaignAuditor,
} from "@/api/campaigns";
import {
  createCampaignZipExport,
  exportCampaignResults,
  listTasks,
  type Task,
} from "@/api/tasks";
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
  const [pausePending, setPausePending] = useState(false);
  const [resumePending, setResumePending] = useState(false);
  const [deletePending, setDeletePending] = useState(false);
  const [editPending, setEditPending] = useState(false);
  const [exportNewOnly, setExportNewOnly] = useState(false);
  const [zipExportPending, setZipExportPending] = useState(false);
  const [editForm, setEditForm] = useState({
    title: "",
    description: "",
    auto_accept_delay_hours: "48",
  });
  const isOwner = campaign?.requester_id === user?.id;
  const isEditable = campaign?.status === "draft" || campaign?.status === "paused";

  useEffect(() => {
    if (!campaignId) return;
    Promise.all([
      getCampaign(campaignId),
      listTasks({ page: 1, page_size: 100, campaign_id: campaignId }),
    ])
      .then(([campaignData, taskPage]) => {
        setCampaign(campaignData);
        setEditForm({
          title: campaignData.title,
          description: campaignData.description,
          auto_accept_delay_hours: String(campaignData.auto_accept_delay_hours),
        });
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
    if (
      !campaignId ||
      !window.confirm(
        "Publish this campaign? It will become read-only, and the required budget will be locked.",
      )
    ) return;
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

  const handlePause = async () => {
    if (
      !campaignId ||
      !window.confirm(
        "Pause this campaign now? New reservations will stop immediately, but existing assignments can still finish.",
      )
    ) return;
    setPausePending(true);
    try {
      const updated = await pauseCampaign(campaignId);
      setCampaign(updated);
      toast.success("New reservations are stopped; existing assignments can finish.");
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Could not pause the campaign.");
    } finally {
      setPausePending(false);
    }
  };

  const handleEndCampaign = async () => {
    if (
      !campaignId ||
      !window.confirm(
        "End this campaign? It cannot be resumed. Existing assignments will be settled before final completion.",
      )
    ) return;
    setDeletePending(true);
    try {
      const updated = await endCampaign(campaignId);
      setCampaign(updated);
      toast.success(
        updated.status === "finished"
          ? "The campaign has ended."
          : "The campaign is ending after its open assignments are settled.",
      );
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Could not end the campaign.");
    } finally {
      setDeletePending(false);
    }
  };

  const handleResume = async () => {
    if (!campaignId) return;
    setResumePending(true);
    try {
      setCampaign(await resumeCampaign(campaignId));
      toast.success("The campaign has been resumed.");
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Could not resume the campaign.");
    } finally {
      setResumePending(false);
    }
  };

  const handleCampaignUpdate = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!campaignId) return;
    setEditPending(true);
    try {
      const update = {
        title: editForm.title,
        description: editForm.description,
        auto_accept_delay_hours: Number(editForm.auto_accept_delay_hours),
      };
      setCampaign(await updateCampaign(campaignId, update));
      toast.success("Campaign details updated.");
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Could not update the campaign.");
    } finally {
      setEditPending(false);
    }
  };

  const handleDeleteCampaign = async () => {
    if (
      !campaignId ||
      !window.confirm(
        "Delete this campaign and its tasks? Assignment history will be retained.",
      )
    ) {
      return;
    }
    setDeletePending(true);
    try {
      await deleteCampaign(campaignId);
      toast.success("The campaign was deleted.");
      navigate("/campaigns/mine");
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Could not delete the campaign.");
      setDeletePending(false);
    }
  };

  const handleCampaignExport = async () => {
    if (!campaignId) return;
    try {
      const results = await exportCampaignResults(campaignId, exportNewOnly);
      if (results.results.length === 0) {
        toast.info(
          exportNewOnly
            ? "There are no new accepted responses to download."
            : "The campaign has no successfully completed tasks with results yet.",
        );
        return;
      }
      downloadJson(`campaign-${campaignId}-results.json`, results);
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Could not download campaign results.");
    }
  };

  const handleCampaignZipExport = async () => {
    if (!campaignId) return;
    setZipExportPending(true);
    try {
      const job = await createCampaignZipExport(campaignId, exportNewOnly);
      toast.success("ZIP export queued. Track its progress on the exports page.");
      navigate(`/exports?job=${job.id}`);
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Could not prepare the campaign ZIP export.");
    } finally {
      setZipExportPending(false);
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
          <span className="rounded-full bg-muted px-3 py-1 text-sm">
            Auto-approve after: {campaign.auto_accept_delay_hours} hours
          </span>
          <span className="rounded-full bg-muted px-3 py-1 text-sm capitalize">Locked budget: {campaign.locked_budget ?? "—"}</span>
          {campaign.status === "paused" && campaign.paused_at && (
            <p className="text-muted-foreground sm:col-span-3">
              Paused at {new Date(campaign.paused_at).toLocaleString()}.
            {campaign.pause_pending_assignments > 0 &&
              ` ${campaign.pause_pending_assignments} existing assignments are still being settled.`}
            </p>
          )}
          {campaign.status === "ending" && (
          <p className="text-muted-foreground sm:col-span-3">
            New reservations are permanently stopped. Waiting for{" "}
            {campaign.ending_pending_assignments} open assignments to settle before the 30-day retention period begins.
          </p>
          )}
        </CardContent>
      </Card>

      <p className="break-all rounded-full bg-muted px-3 py-1 text-sm capitalize"><span className="text-muted-foreground">ID:</span> {campaign.id}</p>

      {isOwner && (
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
                <Button
                  variant="destructive"
                  onClick={() => void handleEndCampaign()}
                  disabled={deletePending}
                >
                  {deletePending ? "Ending..." : "End campaign"}
                </Button>
              </>
            )}
            {campaign.status === "draft" && (
              <Button
                variant="destructive"
                onClick={() => void handleDeleteCampaign()}
                disabled={deletePending}
              >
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
      )}

      {isOwner && isEditable && (
        <Card>
          <CardHeader><CardTitle className="text-lg">Campaign details</CardTitle></CardHeader>
          <CardContent>
            <form
              className="space-y-3"
              onSubmit={(event) => void handleCampaignUpdate(event)}
            >
              <label className="block space-y-1 text-sm">
                <span>Title</span>
                <Input
                  required
                  value={editForm.title}
                  onChange={(event) =>
                    setEditForm((current) => ({ ...current, title: event.target.value }))
                  }
                />
              </label>
              <label className="block space-y-1 text-sm">
                <span>Description</span>
                <textarea
                  required
                  className="min-h-24 w-full rounded-md border bg-background px-3 py-2"
                  value={editForm.description}
                  onChange={(event) =>
                    setEditForm((current) => ({ ...current, description: event.target.value }))
                  }
                />
              </label>
              <label className="block space-y-1 text-sm">
                <span>Auto-approve delay (hours)</span>
                <Input
                  type="number"
                  min={0}
                  max={campaign.max_auto_accept_delay_hours}
                  step={1}
                  required
                  value={editForm.auto_accept_delay_hours}
                  onChange={(event) =>
                    setEditForm((current) => ({
                      ...current,
                      auto_accept_delay_hours: event.target.value,
                    }))
                  }
                />
                <span className="text-xs text-muted-foreground">
                  Auditors can approve or reject earlier. The maximum is{" "}
                  {campaign.max_auto_accept_delay_hours} hours.
                </span>
              </label>
              <Button type="submit" disabled={editPending}>
                {editPending ? "Saving..." : "Save campaign"}
              </Button>
            </form>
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
            {campaign.status === "draft" && (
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
            )}
            {auditors.length === 0 ? (
              <p className="text-sm text-muted-foreground">No auditors have been assigned to this campaign yet.</p>
            ) : (
              <ul className="space-y-2">
                {auditors.map((auditor) => (
                  <li key={auditor.auditor_id} className="flex items-center justify-between gap-3 rounded-md border p-3">
                    <span>{auditor.username}</span>
                    {campaign.status === "draft" && (
                      <Button type="button" variant="outline" size="sm" onClick={() => void handleRemoveAuditor(auditor)}>
                        Remove
                      </Button>
                    )}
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
              {isEditable && (
                <Button onClick={() => navigate(`/tasks/new?campaign_id=${campaign.id}`)}>
                  Add task
                </Button>
              )}
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={exportNewOnly}
                  onChange={(event) => setExportNewOnly(event.target.checked)}
                />
                Only new
              </label>
              <Button variant="outline" onClick={() => void handleCampaignExport()}>
                Download JSON
              </Button>
              <Button onClick={() => void handleCampaignZipExport()} disabled={zipExportPending}>
                {zipExportPending ? "Preparing..." : "Prepare full ZIP"}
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
                      <th className="p-4">Availability</th>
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
                        <td className="p-4">{task.active ? "Active" : "Ended"}</td>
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
