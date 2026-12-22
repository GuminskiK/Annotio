import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  confirmExportJob,
  downloadExportJob,
  listExportJobs,
  retryExportJob,
  type ExportJob,
} from "@/api/tasks";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { toast } from "sonner";

function formatBytes(size: number | null): string {
  if (size === null) return "—";
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  if (size < 1024 * 1024 * 1024) return `${(size / (1024 * 1024)).toFixed(1)} MB`;
  return `${(size / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function formatDate(value: string | null): string {
  if (!value) return "—";
  return new Date(value).toLocaleString();
}

type ExportJobRowProps = {
  job: ExportJob;
  highlighted: boolean;
  pending: boolean;
  onRetry: (job: ExportJob) => void;
  onConfirmDownload: (job: ExportJob) => void;
};

export function ExportJobRow({ job, highlighted, pending, onRetry, onConfirmDownload }: ExportJobRowProps) {
  const busy = job.status === "QUEUED" || job.status === "PROCESSING";
  const canDownload =
    job.status === "READY" &&
    Boolean(job.expires_at) &&
    Date.parse(job.expires_at || "") > Date.now();
  const expired = job.status === "READY" && job.expires_at !== null && Date.parse(job.expires_at) <= Date.now();
  const sourcePath = job.campaign_id
    ? `/campaigns/${job.campaign_id}`
    : job.task_id ? `/tasks/${job.task_id}/details` : null;

  return (
    <tr className={`border-b last:border-0 ${highlighted ? "bg-primary/10" : ""}`}>
      <th scope="row" className="p-4 align-middle font-medium">
        <p className="text-base">{job.campaign_id ? "Campaign ZIP" : "Task ZIP"}</p>
        {sourcePath && (
          <Link className="mt-1 inline-block text-xs font-normal text-primary underline" to={sourcePath}>
            View {job.campaign_id ? "campaign" : "task"}
          </Link>
        )}
      </th>
      <td className="min-w-40 p-4 align-middle">
        <p className="whitespace-nowrap text-muted-foreground">
          Preparation: {job.progress_percentage}% · <span className="font-medium capitalize text-foreground">{expired ? "expired" : job.status.toLowerCase()}</span>
        </p>
        {job.error_message && <p className="mt-1 text-xs text-destructive">{job.error_message}</p>}
        {job.downloaded_at && (
          <p className="mt-1 text-xs text-muted-foreground">
            Download confirmed: {formatDate(job.downloaded_at)}
          </p>
        )}
      </td>
      <td className="p-4 align-middle">{job.new_only ? "Only new" : "All accepted"}</td>
      <td className="p-4 align-middle">{formatBytes(job.size_bytes)}</td>
      <td className="p-4 align-middle">{formatDate(job.created_at)}</td>
      <td className="p-4 align-middle">{formatDate(job.expires_at)}</td>
      <td className="p-4 align-middle">
        <div className="flex items-center gap-2">
          {canDownload && (
            <Button size="sm" onClick={() => downloadExportJob(job.id)}>
              Download ZIP
            </Button>
          )}
          {!job.downloaded_at && (job.status === "READY" || job.status === "EXPIRED") && (
            <Button size="sm" variant="outline" disabled={pending} onClick={() => onConfirmDownload(job)}>
              Confirm download
            </Button>
          )}
          {!busy && !canDownload && (
            <Button size="sm" variant="outline" disabled={pending} onClick={() => onRetry(job)}>
              {pending ? "Preparing..." : "Generate again"}
            </Button>
          )}
        </div>
      </td>
    </tr>
  );
}

export default function ExportJobsPage() {
  const [searchParams] = useSearchParams();
  const [jobs, setJobs] = useState<ExportJob[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [pendingJobId, setPendingJobId] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const currentJobs = await listExportJobs();
      setJobs(currentJobs);
      setError("");
    } catch (requestError: any) {
      setError(requestError.response?.data?.detail || "Could not load exports.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
    const intervalId = window.setInterval(() => void refresh(), 5000);
    return () => window.clearInterval(intervalId);
  }, [refresh]);

  const retry = async (job: ExportJob) => {
    setPendingJobId(job.id);
    try {
      await retryExportJob(job.id);
      toast.success("Export queued again.");
      await refresh();
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Could not restart this export.");
    } finally {
      setPendingJobId(null);
    }
  };

  const confirmDownload = async (job: ExportJob) => {
    if (!window.confirm("Confirm that you have downloaded this export? Its responses will no longer appear in 'Only new' exports.")) return;
    setPendingJobId(job.id);
    try {
      await confirmExportJob(job.id);
      toast.success("Download confirmed.");
      await refresh();
    } catch (requestError: any) {
      toast.error(requestError.response?.data?.detail || "Could not confirm the download.");
    } finally {
      setPendingJobId(null);
    }
  };

  const highlightedJobId = searchParams.get("job");

  return (
    <main className="mx-auto w-full max-w-7xl space-y-6 p-6">
      <header>
        <h1 className="text-2xl font-semibold">Exports</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          ZIP files remain available for 1, 6, or 24 hours depending on their size.
          Confirm completed downloads to exclude their responses from future &quot;Only new&quot; exports.
          This list updates automatically.
        </p>
      </header>

      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {loading ? (
        <p className="text-center text-muted-foreground">Loading exports...</p>
      ) : jobs.length === 0 ? (
        !error && <Card>
          <CardContent className="p-6 text-sm text-muted-foreground">
            No exports have been requested yet.
          </CardContent>
        </Card>
      ) : (
        <Card>
          <CardContent className="p-0">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[1050px] text-left text-sm">
                <thead className="border-b text-muted-foreground">
                  <tr>
                    <th scope="col" className="p-4">Export</th>
                    <th scope="col" className="p-4">Status</th>
                    <th scope="col" className="p-4">Mode</th>
                    <th scope="col" className="p-4">Archive size</th>
                    <th scope="col" className="p-4">Created</th>
                    <th scope="col" className="p-4">Expires</th>
                    <th scope="col" className="p-4">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {jobs.map((job) => (
                    <ExportJobRow
                      key={job.id}
                      job={job}
                      highlighted={job.id === highlightedJobId}
                      pending={pendingJobId === job.id}
                      onRetry={(item) => void retry(item)}
                      onConfirmDownload={(item) => void confirmDownload(item)}
                    />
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
