import { useEffect, useState } from "react";
import type React from "react";
import { useNavigate } from "react-router-dom";
import {
  createCampaign,
  getCampaignAcceptancePolicyConfig,
  type CampaignAcceptancePolicyConfig,
} from "@/api/campaigns";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";

export default function CampaignWizard() {
  const navigate = useNavigate();
  const [error, setError] = useState("");
  const [policyConfig, setPolicyConfig] =
    useState<CampaignAcceptancePolicyConfig | null>(null);
  const [form, setForm] = useState({
    title: "",
    description: "",
    auto_accept_delay_hours: "48",
  });
  const update = (key: string, value: string) => setForm((current) => ({ ...current, [key]: value }));

  useEffect(() => {
    getCampaignAcceptancePolicyConfig()
      .then((config) => {
        setPolicyConfig(config);
        setForm((current) => ({
          ...current,
          auto_accept_delay_hours: String(config.default_auto_accept_delay_hours),
        }));
      })
      .catch((requestError: any) =>
        setError(
          requestError.response?.data?.detail ||
            "Could not load campaign approval settings.",
        ),
      );
  }, []);

  const submit = async (event: React.SubmitEvent) => {
    event.preventDefault();
    setError("");
    try {
      const campaign = await createCampaign({
        title: form.title,
        description: form.description,
        auto_accept_delay_hours: Number(form.auto_accept_delay_hours),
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
          <CardTitle className = "text-2xl">Campaign wizard</CardTitle>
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
            <div className="space-y-1">
              <Label className="mb-2" htmlFor="auto-accept-delay">
                Auto-approve delay (hours)
              </Label>
              <Input
                id="auto-accept-delay"
                type="number"
                min={0}
                max={policyConfig?.max_auto_accept_delay_hours}
                step={1}
                value={form.auto_accept_delay_hours}
                onChange={(event) =>
                  update("auto_accept_delay_hours", event.target.value)
                }
                required
                disabled={!policyConfig}
              />
              {policyConfig && (
                <p className="text-xs text-muted-foreground">
                  Auditors can approve or reject earlier. Maximum:{" "}
                  {policyConfig.max_auto_accept_delay_hours} hours.
                </p>
              )}
            </div>
            {error && <p className="text-sm text-destructive">{error}</p>}
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => navigate("/tasks")}>Cancel</Button>
              <Button type="submit" disabled={!policyConfig}>
                Save and add task
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>
    </main>
  );
}
