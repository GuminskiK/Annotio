import { useCallback, useEffect, useState } from "react";
import { RefreshCw, Server } from "lucide-react";
import { toast } from "sonner";
import {
  getContainerLogs,
  getContainers,
  getContainerStats,
  getHealthCheck,
  getPrivacyMonitoring,
  type ContainerInfo,
  type ContainerStats,
  type HealthCheck,
  type PrivacyMonitoring,
} from "@/api/monitoring";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

const ansiColorPattern = new RegExp(`${String.fromCharCode(27)}\\[[0-?]*[ -/]*m`, "g");
const stripAnsi = (value: string) => value.replace(ansiColorPattern, "");

type AggregateStats = {
  cpuPercent: number;
  memoryUsageMb: number;
  memoryLimitMb: number;
  availableCount: number;
  runningCount: number;
};

export default function AdminMonitoring() {
  const [containers, setContainers] = useState<ContainerInfo[]>([]);
  const [selected, setSelected] = useState<string>("");
  const [stats, setStats] = useState<ContainerStats | null>(null);
  const [logs, setLogs] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [logsLoading, setLogsLoading] = useState(false);
  const [error, setError] = useState("");
  const [aggregateStats, setAggregateStats] = useState<AggregateStats | null>(null);
  const [healthCheck, setHealthCheck] = useState<HealthCheck | null>(null);
  const [healthLoading, setHealthLoading] = useState(false);
  const [healthError, setHealthError] = useState("");
  const [privacyMonitoring, setPrivacyMonitoring] = useState<PrivacyMonitoring | null>(null);
  const [privacyLoading, setPrivacyLoading] = useState(false);
  const [privacyError, setPrivacyError] = useState("");

  const loadPrivacyMonitoring = useCallback(async () => {
    setPrivacyLoading(true);
    setPrivacyError("");
    try {
      setPrivacyMonitoring(await getPrivacyMonitoring());
    } catch {
      setPrivacyError("Nie udało się pobrać statusu retencji i anonimizacji.");
    } finally {
      setPrivacyLoading(false);
    }
  }, []);

  const loadAggregateStats = useCallback(async (items: ContainerInfo[]) => {
    const runningContainers = items.filter((container) => container.state.toLowerCase() === "running");
    const results = await Promise.allSettled(
      runningContainers.map((container) => getContainerStats(container.name)),
    );
    const availableStats = results.flatMap((result) =>
      result.status === "fulfilled" ? [result.value] : [],
    );
    setAggregateStats({
      cpuPercent: availableStats.reduce((total, stats) => total + stats.cpu_percent, 0),
      memoryUsageMb: availableStats.reduce((total, stats) => total + stats.memory_usage_mb, 0),
      memoryLimitMb: availableStats.reduce((total, stats) => total + stats.memory_limit_mb, 0),
      availableCount: availableStats.length,
      runningCount: runningContainers.length,
    });
  }, []);

  const loadContainers = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const results = await getContainers();
      setContainers(results);
      await loadAggregateStats(results);
      setSelected((current) =>
        results.some((container) => container.name === current)
          ? current
          : results[0]?.name ?? "",
      );
    } catch {
      setError("Nie udało się pobrać kontenerów. Sprawdź dostęp API do Docker Engine.");
      setContainers([]);
      setSelected("");
    } finally {
      setLoading(false);
    }
  }, [loadAggregateStats]);

  const runHealthCheck = async () => {
    setHealthLoading(true);
    setHealthError("");
    try {
      setHealthCheck(await getHealthCheck());
    } catch {
      setHealthCheck(null);
      setHealthError("Nie udało się wykonać HealthChecka.");
    } finally {
      setHealthLoading(false);
    }
  };

  const loadDetails = useCallback(async (containerName: string) => {
    const container = containers.find((item) => item.name === containerName);
    setLogsLoading(true);
    try {
      const logsResult = await getContainerLogs(containerName, 100);
      setLogs(logsResult.map(stripAnsi));
    } catch {
      setLogs([]);
      toast.error("Nie udało się pobrać logów kontenera.");
    }
    if (container?.state.toLowerCase() === "running") {
      try {
        setStats(await getContainerStats(containerName));
      } catch {
        setStats(null);
        toast.error("Nie udało się pobrać statystyk kontenera.");
      }
    } else {
      setStats(null);
    }
    setLogsLoading(false);
  }, [containers]);

  useEffect(() => {
    void loadContainers();
  }, [loadContainers]);

  useEffect(() => {
    void loadPrivacyMonitoring();
  }, [loadPrivacyMonitoring]);

  useEffect(() => {
    if (selected) void loadDetails(selected);
    else {
      setStats(null);
      setLogs([]);
    }
  }, [selected, loadDetails]);

  const selectedContainer = containers.find((container) => container.name === selected);

  return (
    <div className="flex h-full min-h-0 flex-col gap-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">Monitoring</h1>
          <p className="text-sm text-muted-foreground">Statusy, zasoby i logi kontenerów Annotio.</p>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" onClick={() => void runHealthCheck()} disabled={healthLoading}>
            <RefreshCw className="mr-2 h-4 w-4" />
            {healthLoading ? "Sprawdzanie..." : "HealthCheck"}
          </Button>
          <Button variant="outline" onClick={() => void loadContainers()} disabled={loading}>
            <RefreshCw className="mr-2 h-4 w-4" />Odśwież
          </Button>
        </div>
      </div>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {healthError && <p role="alert" className="text-sm text-destructive">{healthError}</p>}
      {privacyError && <p role="alert" className="text-sm text-destructive">{privacyError}</p>}
      {(healthCheck || aggregateStats) && (
        <div className="grid gap-3 md:grid-cols-2">
          {healthCheck && (
            <Card>
              <CardHeader className="pb-2"><CardTitle className="text-base">HealthCheck: {healthCheck.status}</CardTitle></CardHeader>
              <CardContent className="grid gap-2 text-sm sm:grid-cols-3">
                <p>DB: {healthCheck.checks.db.ok ? "OK" : "Błąd"}</p>
                <p>Redis: {healthCheck.checks.redis.ok ? "OK" : "Błąd"}</p>
                <p>Dysk wolny: {healthCheck.checks.disk.free_percent}%</p>
              </CardContent>
            </Card>
          )}
          {aggregateStats && (
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="text-base">
                  Łączne zasoby ({aggregateStats.availableCount}/{aggregateStats.runningCount} kontenerów)
                </CardTitle>
              </CardHeader>
              <CardContent className="grid gap-2 text-sm sm:grid-cols-2">
                <p>CPU: {aggregateStats.cpuPercent.toFixed(2)}%</p>
                <p>
                  RAM: {aggregateStats.memoryUsageMb.toFixed(2)} / {aggregateStats.memoryLimitMb.toFixed(2)} MB
                </p>
              </CardContent>
            </Card>
          )}
        </div>
      )}
      <Card>
        <CardHeader className="flex-row items-center justify-between">
          <CardTitle className="text-base">Retencja i anonimizacja</CardTitle>
          <Button variant="outline" size="sm" onClick={() => void loadPrivacyMonitoring()} disabled={privacyLoading}>
            <RefreshCw className="mr-2 h-4 w-4" />
            {privacyLoading ? "Odświeżanie..." : "Odśwież"}
          </Button>
        </CardHeader>
        <CardContent className="space-y-3 text-sm">
          {privacyMonitoring ? (
            <>
              <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
                <p>Retencja tasków: {privacyMonitoring.task_retention_days} dni</p>
                <p>Opóźnienie anonimizacji konta: {privacyMonitoring.account_anonymization_delay_days} dni</p>
                <p>Oczekujące anonimizacje: {privacyMonitoring.pending_account_anonymizations}</p>
                <p>Kampanie oczekujące na retencję: {privacyMonitoring.pending_campaign_retention}</p>
              </div>
              <div className="max-h-40 space-y-1 overflow-y-auto border-t pt-2">
                <p className="font-medium">Ostatnie uruchomienia</p>
                {privacyMonitoring.recent_runs.length === 0 ? (
                  <p className="text-muted-foreground">Worker jeszcze nie zapisał uruchomień.</p>
                ) : privacyMonitoring.recent_runs.map((run) => (
                  <p key={run.id} className="flex flex-wrap justify-between gap-2">
                    <span>{run.job_name} — {run.status}{run.error_type ? ` (${run.error_type})` : ""}</span>
                    <span className="text-muted-foreground">
                      {new Date(run.started_at).toLocaleString()} · {run.processed_count} zmian
                    </span>
                  </p>
                ))}
              </div>
              <div className="max-h-32 space-y-1 overflow-y-auto border-t pt-2">
                <p className="font-medium">Ostatnie odczyty plików</p>
                {privacyMonitoring.recent_file_accesses.length === 0 ? (
                  <p className="text-muted-foreground">Brak zarejestrowanych odczytów.</p>
                ) : privacyMonitoring.recent_file_accesses.map((access, index) => (
                  <p key={`${access.file_id}-${access.timestamp}-${index}`} className="flex flex-wrap justify-between gap-2">
                    <span className="font-mono text-xs">{access.file_id} · {access.user_id ?? "konto zanonimizowane"}</span>
                    <span className="text-muted-foreground">{new Date(access.timestamp).toLocaleString()}</span>
                  </p>
                ))}
              </div>
            </>
          ) : privacyLoading ? (
            <p className="text-muted-foreground">Pobieranie statusu zadań prywatności...</p>
          ) : (
            <p className="text-muted-foreground">Brak danych monitorowania.</p>
          )}
        </CardContent>
      </Card>
      {loading ? (
        <p className="text-muted-foreground">Pobieranie kontenerów...</p>
      ) : containers.length === 0 ? (
        <Card><CardContent className="p-6 text-sm text-muted-foreground">Nie znaleziono kontenerów Annotio.</CardContent></Card>
      ) : (
        <div className="grid min-h-0 flex-1 gap-5 lg:grid-cols-[minmax(16rem,0.8fr)_minmax(0,1.5fr)]">
          <Card className="min-h-0">
            <CardHeader><CardTitle className="flex items-center gap-2"><Server className="h-4 w-4" />Kontenery</CardTitle></CardHeader>
            <CardContent className="space-y-2 overflow-y-auto">
              {containers.map((container) => (
                <button
                  key={container.id}
                  className={`w-full rounded-md border p-3 text-left transition-colors hover:bg-muted ${selected === container.name ? "border-primary bg-muted" : ""}`}
                  onClick={() => setSelected(container.name)}
                >
                  <span className="flex items-center justify-between gap-2">
                    <span className="font-medium">{container.name}</span>
                    <span className={`rounded-full px-2 py-0.5 text-xs ${container.state.toLowerCase() === "running" ? "bg-green-100 text-green-800" : "bg-muted text-muted-foreground"}`}>
                      {container.state}
                    </span>
                  </span>
                  <span className="mt-1 block truncate text-xs text-muted-foreground">{container.status}</span>
                  <span className="mt-1 block truncate font-mono text-xs text-muted-foreground">{container.image}</span>
                </button>
              ))}
            </CardContent>
          </Card>
          <div className="flex min-h-0 flex-col gap-5">
            {selectedContainer && (
              <Card>
                <CardHeader><CardTitle>{selectedContainer.name}</CardTitle></CardHeader>
                <CardContent className="grid gap-3 text-sm sm:grid-cols-2">
                  <p><span className="text-muted-foreground">Status:</span> {selectedContainer.status}</p>
                  <p><span className="text-muted-foreground">State:</span> {selectedContainer.state}</p>
                  <p className="truncate sm:col-span-2"><span className="text-muted-foreground">Image:</span> {selectedContainer.image}</p>
                  {stats && <>
                    <p><span className="text-muted-foreground">CPU:</span> {stats.cpu_percent}%</p>
                    <p><span className="text-muted-foreground">RAM:</span> {stats.memory_usage_mb} / {stats.memory_limit_mb} MB ({stats.memory_percent}%)</p>
                  </>}
                </CardContent>
              </Card>
            )}
            <Card className="flex min-h-0 flex-1 flex-col">
              <CardHeader className="flex-row items-center justify-between">
                <CardTitle>Ostatnie logi</CardTitle>
                <Button variant="outline" size="sm" onClick={() => selected && void loadDetails(selected)} disabled={!selected || logsLoading}>
                  <RefreshCw className="mr-2 h-4 w-4" />Odśwież logi
                </Button>
              </CardHeader>
              <CardContent className="min-h-0 flex-1 overflow-auto text-left">
                {logsLoading ? (
                  <p className="w-full text-left text-sm text-muted-foreground">Pobieranie logów...</p>
                ) : (
                  <pre className="min-h-40 w-full whitespace-pre-wrap break-words rounded-md bg-muted p-4 text-left font-mono text-xs">
                    {logs.length ? logs.join("\n") : "Brak logów do wyświetlenia."}
                  </pre>
                )}
              </CardContent>
            </Card>
          </div>
        </div>
      )}
    </div>
  );
}
