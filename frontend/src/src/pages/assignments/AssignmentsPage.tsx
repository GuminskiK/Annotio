import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { disputeAssignment, getMyAssignmentStats, getMyAssignments, type AssignmentHistory, type AssignmentStats } from "@/api/assignments";
import { getMyRanking } from "@/api/ranking";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

const statLabels: { key: keyof AssignmentStats; label: string }[] = [
  { key: "total", label: "Łącznie" },
  { key: "active", label: "Aktywne" },
  { key: "completed", label: "Zakończone" },
  { key: "disputed", label: "W sporze" },
  { key: "rejected", label: "Odrzucone" },
  { key: "expired", label: "Wygasłe" },
];

const statusLabels: Record<string, string> = {
  RESERVED: "Zarezerwowane",
  SUBMITTED: "Wysłane do oceny",
  ACCEPTED: "Zatwierdzone",
  REJECTED_PENDING: "Odrzucone — można odwołać",
  REJECTED: "Odrzucone",
  DISPUTED: "Spór w toku",
  EXPIRED: "Wygasłe",
};

export default function AssignmentsPage() {
  const navigate = useNavigate();
  const [stats, setStats] = useState<AssignmentStats | null>(null);
  const [assignments, setAssignments] = useState<AssignmentHistory[]>([]);
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState<string | null>(null);
  const [rankingRate, setRankingRate] = useState<number | null>(null);
  const [rankingLoaded, setRankingLoaded] = useState(false);

  const loadAssignments = useCallback(async () => {
    setLoading(true);
    try {
      const [statsResult, assignmentResult] = await Promise.all([
        getMyAssignmentStats(),
        getMyAssignments(),
      ]);
      setStats(statsResult);
      setAssignments(assignmentResult);
    } catch {
      toast.error("Nie udało się pobrać historii assignmentów.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAssignments();
  }, [loadAssignments]);

  useEffect(() => {
    getMyRanking()
      .then((ranking) => setRankingRate(ranking.rejection_rate))
      .catch(() => toast.error("Nie udało się pobrać Twojego rankingu."))
      .finally(() => setRankingLoaded(true));
  }, []);

  const activeAssignments = assignments.filter(isActiveReservation);
  const historyAssignments = assignments.filter((assignment) => !isActiveReservation(assignment));

  const submitDispute = async (assignmentId: string) => {
    const reason = reasons[assignmentId]?.trim();
    if (!reason) {
      toast.error("Opisz powód odwołania.");
      return;
    }
    setSubmitting(assignmentId);
    try {
      await disputeAssignment(assignmentId, reason);
      toast.success("Odwołanie zostało zgłoszone.");
      setReasons((previous) => ({ ...previous, [assignmentId]: "" }));
      await loadAssignments();
    } catch {
      toast.error("Nie udało się zgłosić odwołania.");
    } finally {
      setSubmitting(null);
    }
  };

  return (
    <main className="mx-auto w-full max-w-7xl space-y-6 p-6 text-left">
      <div>
        <h1 className="text-2xl font-semibold">Moje assignmenty</h1>
      </div>
      {stats && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {statLabels.map(({ key, label }) => (
            <Card key={key}>
              <CardHeader className="pb-2"><CardTitle className="text-sm font-medium text-muted-foreground">{label}</CardTitle></CardHeader>
              <CardContent className="text-2xl font-semibold">{stats[key]}</CardContent>
            </Card>
          ))}
        </div>
      )}
      <Card className="sm:max-w-sm">
        <CardHeader className="pb-2">
          <CardTitle className="text-sm font-medium text-muted-foreground">Mój wynik rankingowy</CardTitle>
        </CardHeader>
        <CardContent className="text-2xl font-semibold">
          {rankingLoaded
            ? rankingRate === null ? "—" : `${(rankingRate * 100).toFixed(1)}%`
            : "Ładowanie..."}
        </CardContent>
      </Card>
      <section className="space-y-4">
        <h2 className="text-lg font-semibold">Aktywne zadania</h2>
        {loading ? <p className="text-sm text-muted-foreground">Ładowanie aktywnych zadań...</p> : activeAssignments.length === 0 ? (
          <Card><CardContent className="py-6 text-sm text-muted-foreground">Nie masz zadań oczekujących na wykonanie.</CardContent></Card>
        ) : activeAssignments.map((assignment) => (
          <Card key={assignment.id}>
            <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
              <div>
                <CardTitle className="text-base">{assignment.task_title}</CardTitle>
                <p className="mt-2 text-sm text-muted-foreground">
                  Termin: {new Date(assignment.expires_at).toLocaleString()}
                </p>
              </div>
              <Button onClick={() => navigate(`/tasks/${assignment.task_id}/execute`)}>
                Wróć do wykonywania
              </Button>
            </CardHeader>
          </Card>
        ))}
      </section>
      <section className="space-y-4">
        <h2 className="text-lg font-semibold">Historia</h2>
        {loading ? <p className="text-sm text-muted-foreground">Ładowanie historii...</p> : historyAssignments.length === 0 ? (
          <Card><CardContent className="py-6 text-sm text-muted-foreground">Brak wcześniejszych assignmentów.</CardContent></Card>
        ) : historyAssignments.map((assignment) => (
          <AssignmentCard
            key={assignment.id}
            assignment={assignment}
            reason={reasons[assignment.id] ?? ""}
            submitting={submitting === assignment.id}
            onReasonChange={(value) => setReasons((previous) => ({ ...previous, [assignment.id]: value }))}
            onSubmitDispute={() => void submitDispute(assignment.id)}
          />
        ))}
      </section>
    </main>
  );
}

function isActiveReservation(assignment: AssignmentHistory) {
  return assignment.status === "RESERVED" && new Date(assignment.expires_at).getTime() > Date.now();
}

function AssignmentCard({
  assignment,
  reason,
  submitting,
  onReasonChange,
  onSubmitDispute,
}: {
  assignment: AssignmentHistory;
  reason: string;
  submitting: boolean;
  onReasonChange: (value: string) => void;
  onSubmitDispute: () => void;
}) {
  return (
    <Card>
      <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-2">
        <div>
          <CardTitle className="text-base text-lg">{assignment.task_title}</CardTitle>
          {/* <p className="mt-1 text-xs text-muted-foreground">Zadanie ID: {assignment.task_id}</p>
          <p className="mt-1 text-xs text-muted-foreground">Assignment: {assignment.id}</p> */}
        </div>
        <span className="rounded-full bg-muted px-3 py-1 text-sm">{statusLabels[assignment.status] ?? assignment.status}</span>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="grid gap-2 text-sm sm:grid-cols-3">
          <p>Rezerwacja: {new Date(assignment.reserved_at).toLocaleString()}</p>
          <p>Termin: {new Date(assignment.expires_at).toLocaleString()}</p>
          <p>{assignment.submitted_at ? `Wysłano: ${new Date(assignment.submitted_at).toLocaleString()}` : "Nie wysłano wyniku"}</p>
        </div>
        {assignment.dispute_id && (
          <div className="rounded-md border bg-muted/30 p-3 text-sm">
            <p className="font-medium">Odwołanie: {assignment.dispute_status ?? "w toku"}</p>
            {assignment.dispute_reason && <p className="mt-1 whitespace-pre-wrap text-muted-foreground">{assignment.dispute_reason}</p>}
          </div>
        )}
        {assignment.status === "REJECTED_PENDING" && (
          <div className="space-y-2 border-t pt-3">
            <label htmlFor={`dispute-${assignment.id}`} className="text-sm font-medium">Uzasadnienie odwołania</label>
            <textarea
              id={`dispute-${assignment.id}`}
              value={reason}
              onChange={(event) => onReasonChange(event.target.value)}
              placeholder="Opisz, dlaczego decyzja powinna zostać ponownie rozpatrzona."
              maxLength={4000}
              className="min-h-24 w-full rounded-md border bg-background px-3 py-2 text-sm mt-2"
            />
            <Button onClick={onSubmitDispute} disabled={submitting}>{submitting ? "Wysyłanie..." : "Zgłoś odwołanie"}</Button>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
