import { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import {
  getPrivacyMonitoring,
  type PrivacyMonitoring,
} from "@/api/monitoring";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export default function AdminPrivacy() {
  const [monitoring, setMonitoring] = useState<PrivacyMonitoring | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const refresh = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setMonitoring(await getPrivacyMonitoring());
    } catch {
      setError("Nie udało się pobrać statusu retencji i anonimizacji.");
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
          <h1 className="text-2xl font-semibold">Retencja i anonimizacja</h1>
          <p className="text-sm text-muted-foreground">
            Harmonogram retencji danych, anonimizacje oraz audyt dostępu do plików.
          </p>
        </div>
        <Button variant="outline" onClick={() => void refresh()} disabled={loading}>
          <RefreshCw className="mr-2 h-4 w-4" />
          {loading ? "Odświeżanie..." : "Odśwież"}
        </Button>
      </div>

      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {loading && !monitoring ? (
        <p className="text-muted-foreground">Pobieranie statusu...</p>
      ) : monitoring ? (
        <div className="min-h-0 space-y-5 overflow-y-auto">
          <Card>
            <CardHeader><CardTitle>Konfiguracja i kolejka</CardTitle></CardHeader>
            <CardContent className="grid gap-3 text-sm sm:grid-cols-2">
              <p>Retencja zadań: {monitoring.task_retention_days} dni</p>
              <p>Opóźnienie anonimizacji konta: {monitoring.account_anonymization_delay_days} dni</p>
              <p>Oczekujące anonimizacje: {monitoring.pending_account_anonymizations}</p>
              <p>Kampanie oczekujące na retencję: {monitoring.pending_campaign_retention}</p>
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle>Ostatnie uruchomienia</CardTitle></CardHeader>
            <CardContent className="max-h-72 space-y-2 overflow-y-auto text-sm">
              {monitoring.recent_runs.length === 0 ? (
                <p className="text-muted-foreground">Worker nie zapisał jeszcze uruchomień.</p>
              ) : monitoring.recent_runs.map((run) => (
                <p key={run.id} className="flex flex-wrap justify-between gap-2 border-b pb-2 last:border-0">
                  <span>{run.job_name} — {run.status}{run.error_type ? ` (${run.error_type})` : ""}</span>
                  <span className="text-muted-foreground">
                    {new Date(run.started_at).toLocaleString()} · {run.processed_count} zmian
                  </span>
                </p>
              ))}
            </CardContent>
          </Card>
          <Card>
            <CardHeader><CardTitle>Ostatnie odczyty plików</CardTitle></CardHeader>
            <CardContent className="max-h-72 space-y-2 overflow-y-auto text-sm">
              {monitoring.recent_file_accesses.length === 0 ? (
                <p className="text-muted-foreground">Brak zarejestrowanych odczytów.</p>
              ) : monitoring.recent_file_accesses.map((access, index) => (
                <p key={`${access.file_id}-${access.timestamp}-${index}`} className="flex flex-wrap justify-between gap-2 border-b pb-2 last:border-0">
                  <span className="font-mono text-xs">
                    {access.file_id} · {access.user_id ?? "konto zanonimizowane"}
                  </span>
                  <span className="text-muted-foreground">
                    {new Date(access.timestamp).toLocaleString()}
                  </span>
                </p>
              ))}
            </CardContent>
          </Card>
        </div>
      ) : (
        <p className="text-muted-foreground">Brak danych monitorowania.</p>
      )}
    </div>
  );
}
