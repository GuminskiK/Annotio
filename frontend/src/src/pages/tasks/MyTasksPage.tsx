import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { getMyTasks, type Task } from "@/api/tasks";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export default function MyTasksPage() {
  const navigate = useNavigate();
  const [tasks, setTasks] = useState<Task[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    getMyTasks()
      .then(setTasks)
      .catch(() => setError("Nie udało się pobrać Twoich tasków."))
      .finally(() => setLoading(false));
  }, []);

  return (
    <main className="mx-auto w-full max-w-7xl space-y-6 p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">Moje taski</h1>
          <p className="text-sm text-muted-foreground">Taski utworzone przez Ciebie.</p>
        </div>
        <Button onClick={() => navigate("/tasks/new")}>Utwórz task</Button>
      </div>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {loading ? (
        <p className="text-muted-foreground">Ładowanie tasków...</p>
      ) : tasks.length === 0 ? (
        <Card><CardContent className="p-8 text-center text-muted-foreground">Nie masz jeszcze tasków.</CardContent></Card>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {tasks.map((task) => (
            <Card key={task.id}>
              <CardHeader>
                <CardTitle className="line-clamp-2 text-base">
                  {String(task.data_json.instruction || "Task bez tytułu")}
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-3">
                <p className="text-sm text-muted-foreground">
                  Nagroda: {task.reward} · Wymagane wykonania: {task.required_assignments}
                </p>
                <p className="break-all font-mono text-xs text-muted-foreground">{task.id}</p>
                <Button variant="outline" onClick={() => navigate(`/tasks/${task.id}/details`)}>
                  Szczegóły taska
                </Button>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </main>
  );
}
