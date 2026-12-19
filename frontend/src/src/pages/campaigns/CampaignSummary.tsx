import type { Campaign } from "@/api/campaigns";
import type { ReactNode } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

export function CampaignSummary({ campaign, titleEditor, descriptionEditor, statusEditor, delayEditor }: {
  campaign: Campaign;
  titleEditor?: ReactNode;
  descriptionEditor?: ReactNode;
  statusEditor?: ReactNode;
  delayEditor?: ReactNode;
}) {
  return (
    <Card>
      <CardHeader>
        <div className="min-w-0">
          <div className="grid grid-cols-[minmax(2rem,1fr)_minmax(0,auto)_minmax(2rem,1fr)] items-center">
            <CardTitle className="col-start-2 min-w-0 break-words text-center text-3xl">{campaign.title}</CardTitle>
            <span className="col-start-3 ml-2 justify-self-start">{titleEditor}</span>
          </div>
          <div className="mt-2 grid grid-cols-[minmax(2rem,1fr)_minmax(0,auto)_minmax(2rem,1fr)] items-center">
            <p className="col-start-2 min-w-0 break-words text-center text-sm text-muted-foreground">{campaign.description}</p>
            <span className="col-start-3 ml-2 justify-self-start">{descriptionEditor}</span>
          </div>
        </div>
      </CardHeader>
      <CardContent className="grid gap-3 text-sm sm:grid-cols-3 items-center">
        <span className="flex items-center justify-between gap-2 rounded-full bg-muted px-3 py-1 text-sm">
          <span>Status: <span className="capitalize">{campaign.status}</span></span>
          {statusEditor}
        </span>
        <span className="flex items-center justify-between gap-2 rounded-full bg-muted px-3 py-1 text-sm">
          <span>Auto-approve after: {campaign.auto_accept_delay_hours} hours</span>
          {delayEditor}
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
