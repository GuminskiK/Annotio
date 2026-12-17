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
import { downloadJson } from "@/lib/downloadJson";
import { useAuth } from "@/context/AuthContext";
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
      <CampaignSummary campaign={campaign} />

      <p className="break-all rounded-full bg-muted px-3 py-1 text-sm capitalize"><span className="text-muted-foreground">ID:</span> {campaign.id}</p>

      {isOwner && (
        <CampaignActions {...{
          campaign, tasks, publishPending, pausePending, resumePending, deletePending,
          handlePublish, handlePause, handleResume, handleEndCampaign, handleDeleteCampaign,
        }} />
      )}

      {isOwner && isEditable && (
        <CampaignDetailsEditForm {...{ campaign, editForm, setEditForm, editPending, handleCampaignUpdate }} />
      )}

      {isOwner && (
        <CampaignAuditors {...{ campaign, auditors, auditorUsername, setAuditorUsername, invitePending, handleInviteAuditor, handleRemoveAuditor }} />
      )}
      <CampaignTaskList {...{ campaign, tasks, isOwner, isEditable, exportNewOnly, setExportNewOnly, handleCampaignExport, handleCampaignZipExport, zipExportPending }} />
    </main>
  );
}
