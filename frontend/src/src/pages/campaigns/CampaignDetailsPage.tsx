import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { toast } from "sonner";
import { Pencil } from "lucide-react";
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
import { downloadJson } from "@/lib/downloadJson";
import { useAuth } from "@/context/AuthContext";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { CampaignAuditors } from "./CampaignAuditors";
import { CampaignActions } from "./CampaignActions";
import { CampaignDetailsEditForm } from "./CampaignDetailsEditForm";
import { CampaignTaskList } from "./CampaignTaskList";
import { CampaignSummary } from "./CampaignSummary";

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
  const [statusOpen, setStatusOpen] = useState(false);
  const [delayOpen, setDelayOpen] = useState(false);
  const [delayPending, setDelayPending] = useState(false);
  const [delayHours, setDelayHours] = useState("");
  const [exportNewOnly, setExportNewOnly] = useState(false);
  const [zipExportPending, setZipExportPending] = useState(false);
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
      setStatusOpen(false);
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
      setStatusOpen(false);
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
      setStatusOpen(false);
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
      setStatusOpen(false);
      toast.success("The campaign has been resumed.");
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Could not resume the campaign.");
    } finally {
      setResumePending(false);
    }
  };

  const handleCampaignUpdate = async (field: "title" | "description", value: string) => {
    if (!campaignId) return false;
    try {
      setCampaign(await updateCampaign(campaignId, { [field]: value }));
      toast.success("Campaign details updated.");
      return true;
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Could not update the campaign.");
      return false;
    }
  };

  const handleDelayUpdate = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!campaignId) return;
    setDelayPending(true);
    try {
      setCampaign(await updateCampaign(campaignId, {
        auto_accept_delay_hours: Number(delayHours),
      }));
      setDelayOpen(false);
      toast.success("Auto-approve delay updated.");
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Could not update the auto-approve delay.");
    } finally {
      setDelayPending(false);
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
      <CampaignSummary
        campaign={campaign}
        titleEditor={isOwner && isEditable && (
          <CampaignDetailsEditForm field="title" value={campaign.title} onSave={handleCampaignUpdate} />
        )}
        descriptionEditor={isOwner && isEditable && (
          <CampaignDetailsEditForm field="description" value={campaign.description} onSave={handleCampaignUpdate} />
        )}
        statusEditor={isOwner && (campaign.status === "draft" || campaign.status === "active" || campaign.status === "paused") && (
          <CampaignActions {...{
            campaign, tasks, publishPending, pausePending, resumePending, deletePending,
            handlePublish, handlePause, handleResume, handleEndCampaign, handleDeleteCampaign,
          }} open={statusOpen} onOpenChange={setStatusOpen} />
        )}
        delayEditor={isOwner && isEditable && (
          <Dialog open={delayOpen} onOpenChange={(open) => {
            if (open) setDelayHours(String(campaign.auto_accept_delay_hours));
            setDelayOpen(open);
          }}>
            <DialogTrigger asChild>
              <Button type="button" variant="ghost" size="icon-xs" aria-label="Edit auto-approve delay">
                <Pencil />
              </Button>
            </DialogTrigger>
            <DialogContent>
              <DialogHeader>
                <DialogTitle>Auto-approve delay</DialogTitle>
                <DialogDescription>
                  Auditors can approve or reject earlier. The maximum is {campaign.max_auto_accept_delay_hours} hours.
                </DialogDescription>
              </DialogHeader>
              <form className="space-y-4" onSubmit={(event) => void handleDelayUpdate(event)}>
                <label className="block space-y-1 text-sm">
                  <span>Delay (hours)</span>
                  <Input
                    type="number"
                    min={0}
                    max={campaign.max_auto_accept_delay_hours}
                    step={1}
                    required
                    value={delayHours}
                    onChange={(event) => setDelayHours(event.target.value)}
                  />
                </label>
                <Button type="submit" disabled={delayPending}>
                  {delayPending ? "Saving..." : "Save delay"}
                </Button>
              </form>
            </DialogContent>
          </Dialog>
        )}
      />

      <p className="break-all rounded-full bg-muted px-3 py-1 text-sm capitalize"><span className="text-muted-foreground">ID:</span> {campaign.id}</p>

      {isOwner && (
        <CampaignAuditors {...{ campaign, auditors, auditorUsername, setAuditorUsername, invitePending, handleInviteAuditor, handleRemoveAuditor }} />
      )}
      <CampaignTaskList {...{ campaign, tasks, isOwner, isEditable, exportNewOnly, setExportNewOnly, handleCampaignExport, handleCampaignZipExport, zipExportPending }} />
    </main>
  );
}
