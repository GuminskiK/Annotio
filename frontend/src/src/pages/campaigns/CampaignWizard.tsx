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
      setError(requestError.response?.data?.detail || "Could not create the campaign.");
    }
  };

  return (
    <main className="flex min-h-screen items-center justify-center bg-background p-4">
      <Card className="w-full max-w-2xl">
        <CardHeader>
          <CardTitle>Campaign wizard</CardTitle>
          <CardDescription>
            Enter the basic details, then add tasks. The budget will be calculated from the
            rewards and required submissions when the campaign is published.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form className="space-y-3" onSubmit={submit}>
            <div>
              <Label className = "mb-2" htmlFor="title">Title</Label>
              <Input id="title" value={form.title} onChange={(event) => update("title", event.target.value)} required />
            </div>
            <div>
              <Label className = "mb-2" htmlFor="description">Description</Label>
              <textarea
                id="description"
                className="min-h-28 w-full rounded-md border bg-background px-3 py-2 text-sm"
                value={form.description}
                onChange={(event) => update("description", event.target.value)}
                required
              />
            </div>
            <div>
              <Label className = "mb-2">Acceptance strategy</Label>
              <select
                className="h-9 w-full rounded-md border bg-background px-3 text-sm"
                value={form.acceptance_strategy}
                onChange={(event) => update("acceptance_strategy", event.target.value)}
              >
                <option value="auto_48h">Automatic after 48 hours</option>
                <option value="auditor_required">Auditor required</option>
              </select>
            </div>
            {error && <p className="text-sm text-destructive">{error}</p>}
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => navigate("/tasks")}>Cancel</Button>
              <Button type="submit">Save and add task</Button>
            </div>
          </form>
        </CardContent>
      </Card>
    </main>
  );
}
