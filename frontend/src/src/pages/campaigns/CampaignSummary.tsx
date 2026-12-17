import type { Campaign } from "@/api/campaigns";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export function CampaignSummary({ campaign }: { campaign: Campaign }) {
  return (
    <Card>
      <CardHeader className="flex-row items-start gap-4">
        <div>
          <CardTitle className="text-3xl">{campaign.title}</CardTitle>
          <p className="mt-2 text-sm text-muted-foreground">{campaign.description}</p>
        </div>
      </CardHeader>
      <CardContent className="grid gap-3 text-sm sm:grid-cols-3 items-center">
        <span className="rounded-full bg-muted px-3 py-1 text-sm capitalize">Status: {campaign.status}</span>
        <span className="rounded-full bg-muted px-3 py-1 text-sm">
          Auto-approve after: {campaign.auto_accept_delay_hours} hours
        </span>
        <span className="rounded-full bg-muted px-3 py-1 text-sm capitalize">Locked budget: {campaign.locked_budget ?? "—"}</span>
        {campaign.status === "paused" && campaign.paused_at && (
          <p className="text-muted-foreground sm:col-span-3">
            Paused at {new Date(campaign.paused_at).toLocaleString()}.
            {campaign.pause_pending_assignments > 0 &&
              ` ${campaign.pause_pending_assignments} existing assignments are still being settled.`}
          </p>
        )}
        {campaign.status === "ending" && (
          <p className="text-muted-foreground sm:col-span-3">
            New reservations are permanently stopped. Waiting for{" "}
            {campaign.ending_pending_assignments} open assignments to settle before the 30-day retention period begins.
          </p>
        )}
      </CardContent>
    </Card>
  );
}
