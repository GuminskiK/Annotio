import { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import {
  getPrivacyMonitoring,
  getStripeClosures,
  type PrivacyMonitoring,
  type StripeClosure,
} from "@/api/monitoring";
import {
  getSystemWallet,
  getSystemWalletTransfers,
  type SystemWalletTransfer,
  type Wallet,
} from "@/api/finance";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export default function AdminPrivacy() {
  const [monitoring, setMonitoring] = useState<PrivacyMonitoring | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [systemWallet, setSystemWallet] = useState<Wallet | null>(null);
  const [walletError, setWalletError] = useState("");
  const [transfers, setTransfers] = useState<SystemWalletTransfer[]>([]);
  const [stripeClosures, setStripeClosures] = useState<StripeClosure[]>([]);
  const [stripeError, setStripeError] = useState("");

  const refresh = useCallback(async () => {
    setLoading(true);
    setError("");
    setWalletError("");
    setStripeError("");
    try {
      const [monitoringResult, walletResult, transfersResult, closuresResult] = await Promise.allSettled([
        getPrivacyMonitoring(),
        getSystemWallet(),
        getSystemWalletTransfers(),
        getStripeClosures(),
      ]);
      if (monitoringResult.status === "fulfilled") {
        setMonitoring(monitoringResult.value);
      } else {
        setError("Could not load the retention and anonymization status.");
      }
      if (walletResult.status === "fulfilled") {
        setSystemWallet(walletResult.value);
      } else {
        setWalletError("Could not load the system wallet.");
      }
      if (transfersResult.status === "fulfilled") {
        setTransfers(transfersResult.value);
      } else {
        setWalletError("Could not load the system wallet or its transfer history.");
      }
      if (closuresResult.status === "fulfilled") {
        setStripeClosures(closuresResult.value);
      } else {
        setStripeError("Could not load pending Stripe account closures.");
      }
    } catch {
      setError("Could not load the retention and anonymization status.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  return (
    <div className="flex h-full min-h-0 flex-col gap-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">Retention and anonymization</h1>
          <p className="text-sm text-muted-foreground">
            Data retention schedule, anonymization activity, and file access audit.
          </p>
        </div>
        <Button variant="outline" onClick={() => void refresh()} disabled={loading}>
          <RefreshCw className="mr-2 h-4 w-4" />
          {loading ? "Refreshing..." : "Refresh"}
        </Button>
      </div>

      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {walletError && <p role="alert" className="text-sm text-destructive">{walletError}</p>}
      {stripeError && <p role="alert" className="text-sm text-destructive">{stripeError}</p>}
      {loading && !monitoring ? (
        <p className="text-muted-foreground">Loading status...</p>
      ) : monitoring ? (
        <div className="min-h-0 space-y-5 overflow-y-auto">
          <Card>
            <CardHeader><CardTitle>Pending Stripe account closures</CardTitle></CardHeader>
            <CardContent className="max-h-72 space-y-2 overflow-y-auto text-sm">
              <p>Find the connected account in Stripe Dashboard to investigate or contact its owner.</p>
              {stripeClosures.length === 0 ? (
                <p className="text-muted-foreground">No pending Stripe account closures.</p>
              ) : stripeClosures.map((closure) => (
                <div key={closure.id} className="border-b pb-2 last:border-0">
                  <p className="font-mono">{closure.account_id} · {closure.id}</p>
                  <p>{closure.last_error ?? "Waiting for first attempt"} · Errors: {closure.failure_count}</p>
                  <p>Queued: {new Date(closure.created_at).toLocaleString("en-US")} · Next attempt: {closure.next_attempt_at ? new Date(closure.next_attempt_at).toLocaleString("en-US") : "pending"}</p>
                </div>
              ))}
            </CardContent>
          </Card>
          {systemWallet && (
            <Card>
              <CardHeader><CardTitle>System wallet</CardTitle></CardHeader>
              <CardContent className="grid gap-3 text-sm sm:grid-cols-2">
                <p>Available: {systemWallet.available_balance} PLN</p>
                <p>Locked: {systemWallet.locked_balance} PLN</p>
              </CardContent>
              <CardContent className="max-h-48 space-y-2 overflow-y-auto text-sm">
                <h3 className="font-medium">Account closure transfers</h3>
                {transfers.length === 0 ? (
                  <p className="text-muted-foreground">No transfers recorded.</p>
                ) : transfers.map((transfer) => (
                  <p key={transfer.id} className="border-b pb-2 last:border-0">
                    {new Date(transfer.created_at).toLocaleString("en-US")} ·
                    Available: {transfer.available_amount} PLN · Locked: {transfer.locked_amount} PLN
                  </p>
                ))}
              </CardContent>
            </Card>
          )}
          <Card>
            <CardHeader><CardTitle>Configuration and queue</CardTitle></CardHeader>
            <CardContent className="grid gap-3 text-sm sm:grid-cols-2">
              <p>Task retention: {monitoring.task_retention_days} days</p>
              <p>Account anonymization delay: {monitoring.account_anonymization_delay_days} days</p>
              <p>Pending anonymizations: {monitoring.pending_account_anonymizations}</p>
              <p>Campaigns pending retention: {monitoring.pending_campaign_retention}</p>
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle>Recent runs</CardTitle></CardHeader>
            <CardContent className="max-h-72 space-y-2 overflow-y-auto text-sm">
              {monitoring.recent_runs.length === 0 ? (
                <p className="text-muted-foreground">The worker has not recorded any runs yet.</p>
              ) : monitoring.recent_runs.map((run) => (
                <p key={run.id} className="flex flex-wrap justify-between gap-2 border-b pb-2 last:border-0">
                  <span>{run.job_name} — {run.status}{run.error_type ? ` (${run.error_type})` : ""}</span>
                  <span className="text-muted-foreground">
                    {new Date(run.started_at).toLocaleString("en-US")} · {run.processed_count} changes
                  </span>
                </p>
              ))}
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle>Recent file accesses</CardTitle></CardHeader>
            <CardContent className="max-h-72 space-y-2 overflow-y-auto text-sm">
              {monitoring.recent_file_accesses.length === 0 ? (
                <p className="text-muted-foreground">No file accesses recorded.</p>
              ) : monitoring.recent_file_accesses.map((access, index) => (
                <p key={`${access.file_id}-${access.timestamp}-${index}`} className="flex flex-wrap justify-between gap-2 border-b pb-2 last:border-0">
                  <span className="font-mono text-xs">
                    {access.file_id} · {access.user_id ?? "anonymized account"}
                  </span>
                  <span className="text-muted-foreground">
                    {new Date(access.timestamp).toLocaleString("en-US")}
                  </span>
                </p>
              ))}
            </CardContent>
          </Card>
        </div>
      ) : (
        <p className="text-muted-foreground">No monitoring data available.</p>
      )}
    </div>
  );
}
