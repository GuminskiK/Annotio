import type { Dispatch, FormEvent, SetStateAction } from "react";
import type { Campaign, CampaignAuditor } from "@/api/campaigns";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";

type Props = {
  campaign: Campaign;
  auditors: CampaignAuditor[];
  auditorUsername: string;
  setAuditorUsername: Dispatch<SetStateAction<string>>;
  invitePending: boolean;
  handleInviteAuditor: (event: FormEvent<HTMLFormElement>) => void;
  handleRemoveAuditor: (auditor: CampaignAuditor) => void;
};

export function CampaignAuditors({ campaign, auditors, auditorUsername, setAuditorUsername, invitePending, handleInviteAuditor, handleRemoveAuditor }: Props) {
  return (
    <Card className="mt-6">
      <CardHeader><CardTitle className="text-left text-lg">Campaign auditors</CardTitle></CardHeader>
      <CardContent className="space-y-4">
        <p className="text-sm text-muted-foreground pb-2 text-left">
          Add an existing account with the auditor role. Assigned auditors can review submissions for this campaign.
        </p>
        {campaign.status === "draft" && (
          <form className="flex flex-col gap-2 sm:flex-row" onSubmit={(event) => void handleInviteAuditor(event)}>
            <Input
              value={auditorUsername}
              onChange={(event) => setAuditorUsername(event.target.value)}
              placeholder="Auditor username"
              minLength={3}
              maxLength={40}
              required
            />
            <Button type="submit" disabled={invitePending}>
              {invitePending ? "Adding..." : "Add auditor"}
            </Button>
          </form>
        )}
        {auditors.length === 0 ? (
          <p className="text-sm text-muted-foreground text-left">No auditors have been assigned to this campaign yet.</p>
        ) : (
          <ul className="space-y-2">
            {auditors.map((auditor) => (
              <li key={auditor.auditor_id} className="flex items-center justify-between gap-3 rounded-md border p-3">
                <span>{auditor.username}</span>
                {campaign.status === "draft" && (
                  <Button type="button" variant="outline" size="sm" onClick={() => void handleRemoveAuditor(auditor)}>
                    Remove
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
