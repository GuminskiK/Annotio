import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  confirmExportJob,
  downloadExportJob,
  listExportJobs,
  retryExportJob,
  type ExportJob,
} from "@/api/tasks";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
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
    <main className="mx-auto w-full max-w-5xl space-y-6 p-6">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-3xl font-semibold">Exports</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            ZIP files remain available for 1, 6, or 24 hours depending on their size.
            Confirm completed downloads to exclude their responses from future &quot;Only new&quot; exports.
          </p>
        </div>
        <Button variant="outline" onClick={() => void refresh()}>Refresh</Button>
      </header>

      {error && <p className="text-sm text-destructive">{error}</p>}
      {loading ? (
        <p className="text-center text-muted-foreground">Loading exports...</p>
      ) : jobs.length === 0 ? (
        <Card>
          <CardContent className="p-6 text-sm text-muted-foreground">
            No exports have been requested yet.
          </CardContent>
        </Card>
      ) : (
        <div className="space-y-4">
          {jobs.map((job) => {
            const busy = job.status === "QUEUED" || job.status === "PROCESSING";
            const canDownload =
              job.status === "READY" &&
              Boolean(job.expires_at) &&
              Date.parse(job.expires_at || "") > Date.now();
            return (
              <Card
                key={job.id}
                className={job.id === highlightedJobId ? "border-primary" : undefined}
              >
                <CardHeader className="flex-row items-start justify-between gap-3">
                  <div>
                    <CardTitle className="text-lg">
                      {job.campaign_id ? "Campaign ZIP" : "Task ZIP"}
                    </CardTitle>
                    <p className="mt-1 break-all text-xs text-muted-foreground">
                      {job.campaign_id || job.task_id}
                    </p>
                  </div>
                  <span className="rounded-full bg-muted px-3 py-1 text-xs font-medium">
                    {job.status}
                  </span>
                </CardHeader>
                <CardContent className="space-y-4">
                  {(busy || job.status === "READY") && (
                    <div className="space-y-1">
                      <progress
                        className="w-full"
                        max={100}
                        value={job.progress_percentage}
                        aria-label="Export preparation progress"
                      />
                      <p className="text-xs text-muted-foreground">
                        Preparation: {job.progress_percentage}%
                      </p>
                    </div>
                  )}
                  <dl className="grid gap-2 text-sm sm:grid-cols-2">
                    <div><dt className="text-muted-foreground">Mode</dt><dd>{job.new_only ? "Only new" : "All accepted"}</dd></div>
                    <div><dt className="text-muted-foreground">Archive size</dt><dd>{formatBytes(job.size_bytes)}</dd></div>
                    <div><dt className="text-muted-foreground">Created</dt><dd>{formatDate(job.created_at)}</dd></div>
                    <div><dt className="text-muted-foreground">Expires</dt><dd>{formatDate(job.expires_at)}</dd></div>
                  </dl>
                  {job.error_message && (
                    <p className="text-sm text-destructive">{job.error_message}</p>
                  )}
                  {job.downloaded_at && (
                    <p className="text-sm text-muted-foreground">
                      Download confirmed: {formatDate(job.downloaded_at)}
                    </p>
                  )}
                  <div className="flex flex-wrap gap-2">
                    {canDownload && (
                      <Button onClick={() => downloadExportJob(job.id)}>
                        Download ZIP
                      </Button>
                    )}
                    {!job.downloaded_at && (job.status === "READY" || job.status === "EXPIRED") && (
                      <Button
                        variant="outline"
                        disabled={pendingJobId === job.id}
                        onClick={() => void confirmDownload(job)}
                      >
                        Confirm download
                      </Button>
                    )}
                    {!busy && !canDownload && (
                      <Button
                        variant="outline"
                        disabled={pendingJobId === job.id}
                        onClick={() => void retry(job)}
                      >
                        {pendingJobId === job.id
                          ? "Preparing..."
                          : "Generate again"}
                      </Button>
                    )}
                  </div>
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}
    </main>
  );
}
