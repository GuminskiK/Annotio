import { useCallback, useEffect, useMemo, useState } from "react";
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
import { Input } from "@/components/ui/input";

type PrivacyTab = "overview" | "file-access" | "wallet" | "account-closures";

export default function AdminPrivacy() {
  const [monitoring, setMonitoring] = useState<PrivacyMonitoring | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [systemWallet, setSystemWallet] = useState<Wallet | null>(null);
  const [walletError, setWalletError] = useState("");
  const [transfers, setTransfers] = useState<SystemWalletTransfer[]>([]);
  const [stripeClosures, setStripeClosures] = useState<StripeClosure[]>([]);
  const [stripeError, setStripeError] = useState("");
  const [activeTab, setActiveTab] = useState<PrivacyTab>("overview");
  const [fileAccessSearch, setFileAccessSearch] = useState("");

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

  const filteredFileAccesses = useMemo(() => {
    const query = fileAccessSearch.trim().toLocaleLowerCase();
    if (!monitoring) return [];
    if (!query) return monitoring.recent_file_accesses;
    return monitoring.recent_file_accesses.filter((access) =>
      access.file_id.toLocaleLowerCase().includes(query)
      || access.user_id?.toLocaleLowerCase().includes(query)
      || access.username?.toLocaleLowerCase().includes(query),
    );
  }, [fileAccessSearch, monitoring]);

  const failedAccountClosures = monitoring?.recent_runs.filter(
    (run) => run.job_name === "confirmed_account_closure" && run.status === "failed",
  ) ?? [];

  const tabs: { id: PrivacyTab; label: string }[] = [
    { id: "overview", label: "Overview" },
    { id: "file-access", label: "File access" },
    { id: "wallet", label: "System wallet" },
    { id: "account-closures", label: "Account closures" },
  ];

  return (
    <div className="flex h-full min-h-0 flex-col gap-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">Retention and anonymization</h1>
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
        <div className="min-h-0 flex-1 flex flex-col gap-5">
          <div className="flex flex-wrap gap-2 border-b pb-3">
            {tabs.map((tab) => (
              <Button
                key={tab.id}
                type="button"
                size="sm"
                variant={activeTab === tab.id ? "default" : "outline"}
                onClick={() => setActiveTab(tab.id)}
              >
                {tab.label}
              </Button>
            ))}
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto space-y-5">
            {activeTab === "overview" && (
              <>
                <Card>
                  <CardHeader><CardTitle>Configuration and queue</CardTitle></CardHeader>
                  <CardContent className="grid gap-3 text-sm sm:grid-cols-2">
                    <p className="rounded-full bg-muted px-3 py-1 text-sm capitalize w-3/4 justify-self-end">Task retention: {monitoring.task_retention_days} days</p>
                    <p className="rounded-full bg-muted px-3 py-1 text-sm capitalize w-3/4">Account anonymization delay: {monitoring.account_anonymization_delay_days} days</p>
                    <p className="rounded-full bg-muted px-3 py-1 text-sm capitalize w-3/4 justify-self-end">Pending anonymizations: {monitoring.pending_account_anonymizations}</p>
                    <p className="rounded-full bg-muted px-3 py-1 text-sm capitalize w-3/4">Campaigns pending retention: {monitoring.pending_campaign_retention}</p>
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
              </>
            )}

            {activeTab === "file-access" && (
              <Card>
                <CardHeader><CardTitle>Recent file accesses</CardTitle></CardHeader>
                <CardContent className="space-y-4">
                  <Input
                    value={fileAccessSearch}
                    onChange={(event) => setFileAccessSearch(event.target.value)}
                    placeholder="Search by username, user ID, or file ID"
                    aria-label="Search file accesses"
                  />
                  <div className="max-h-[32rem] space-y-2 overflow-y-auto text-sm">
                    {filteredFileAccesses.length === 0 ? (
                      <p className="text-muted-foreground">
                        {monitoring.recent_file_accesses.length === 0 ? "No file accesses recorded." : "No matching file accesses."}
                      </p>
                    ) : filteredFileAccesses.map((access, index) => (
                      <p key={`${access.file_id}-${access.timestamp}-${index}`} className="flex flex-wrap justify-between gap-2 border-b pb-2 last:border-0">
                        <span>
                          <span className="font-mono text-xs">{access.file_id}</span>
                          <span className="ml-2">{access.username ?? "Anonymized account"}</span>
                        </span>
                        <span className="text-muted-foreground">
                          {new Date(access.timestamp).toLocaleString("en-US")}
                        </span>
                      </p>
                    ))}
                  </div>
                </CardContent>
              </Card>
            )}

            {activeTab === "wallet" && (
              <div>
                <Card className = "mb-3">
                  <CardHeader><CardTitle>System wallet</CardTitle></CardHeader>
                  <CardContent className="space-y-5 text-sm">
                    {systemWallet ? (
                      <div className="grid gap-3 sm:grid-cols-2">
                        <p className="rounded-full bg-muted px-3 py-1 capitalize w-1/2 sm:justify-self-end">Available: {systemWallet.available_balance} PLN</p>
                        <p className="rounded-full bg-muted px-3 py-1 text-sm capitalize w-1/2">Locked: {systemWallet.locked_balance} PLN</p>
                      </div>
                    ) : (
                      <p className="text-muted-foreground">No system wallet data available.</p>
                    )}
                  </CardContent>
                </Card>
                <Card>
                  <CardHeader><CardTitle>Account closure transfers</CardTitle></CardHeader>
                  <CardContent className="space-y-5 text-sm">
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
              </div>
            )}

            {activeTab === "account-closures" && (
              <div className="space-y-5">
                <Card>
                  <CardHeader><CardTitle>Account closure issues</CardTitle></CardHeader>
                  <CardContent className="space-y-2 text-sm">
                    {failedAccountClosures.length === 0 ? (
                      <p className="text-muted-foreground">No recent account closure failures.</p>
                    ) : failedAccountClosures.map((run) => (
                      <p key={run.id} className="border-b pb-2 text-destructive last:border-0">
                        {new Date(run.started_at).toLocaleString("en-US")} ·
                        {run.error_type ?? "Unknown closure error"} · {run.processed_count} changes
                      </p>
                    ))}
                  </CardContent>
                </Card>
                <Card>
                  <CardHeader><CardTitle>Pending Stripe account closures</CardTitle></CardHeader>
                  <CardContent className="max-h-72 space-y-2 overflow-y-auto text-sm">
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
              </div>
            )}
          </div>
        </div>
      ) : (
        <p className="text-muted-foreground">No monitoring data available.</p>
      )}
    </div>
  );
}
