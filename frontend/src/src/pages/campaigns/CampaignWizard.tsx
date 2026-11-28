import { useState } from "react";
import type React from "react";
import { useNavigate } from "react-router-dom";
import { createCampaign } from "@/api/campaigns";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

export default function CampaignWizard() {
  const navigate = useNavigate();
  const [error, setError] = useState("");
  const [form, setForm] = useState({ title: "", description: "", acceptance_strategy: "auto_48h" });
  const update = (key: string, value: string) => setForm((current) => ({ ...current, [key]: value }));

  const submit = async (event: React.SubmitEvent) => {
    event.preventDefault();
    setError("");
    try {
      const campaign = await createCampaign({
        ...form,
        acceptance_strategy: form.acceptance_strategy as "auto_48h" | "auditor_required",
      });
      navigate(`/tasks/new?campaign_id=${campaign.id}`);
    } catch (requestError: any) {
      setError(requestError.response?.data?.detail || "Nie udało się utworzyć kampanii.");
    }
  };

  return (
    <main className="flex min-h-screen items-center justify-center bg-background p-4">
      <Card className="w-full max-w-2xl">
        <CardHeader>
          <CardTitle>Kreator kampanii</CardTitle>
          <CardDescription>
            Uzupełnij podstawowe informacje, a następnie dodaj taski. Budżet zostanie wyliczony
            z nagród i liczby wymaganych wykonań przy publikacji kampanii.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form className="space-y-3" onSubmit={submit}>
            <div>
              <Label className = "mb-2" htmlFor="title">Tytuł</Label>
              <Input id="title" value={form.title} onChange={(event) => update("title", event.target.value)} required />
            </div>
            <div>
              <Label className = "mb-2" htmlFor="description">Opis</Label>
              <textarea
                id="description"
                className="min-h-28 w-full rounded-md border bg-background px-3 py-2 text-sm"
                value={form.description}
                onChange={(event) => update("description", event.target.value)}
                required
              />
            </div>
            <div>
              <Label className = "mb-2">Strategia akceptacji</Label>
              <select
                className="h-9 w-full rounded-md border bg-background px-3 text-sm"
                value={form.acceptance_strategy}
                onChange={(event) => update("acceptance_strategy", event.target.value)}
              >
                <option value="auto_48h">Automatycznie po 48h</option>
                <option value="auditor_required">Wymagany audytor</option>
              </select>
            </div>
            {error && <p className="text-sm text-destructive">{error}</p>}
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => navigate("/tasks")}>Anuluj</Button>
              <Button type="submit">Zapisz i dodaj task</Button>
            </div>
          </form>
        </CardContent>
      </Card>
    </main>
  );
}
