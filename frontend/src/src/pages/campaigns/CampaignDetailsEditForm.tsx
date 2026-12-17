import type { Dispatch, FormEvent, SetStateAction } from "react";
import type { Campaign } from "@/api/campaigns";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";

type EditForm = { title: string; description: string; auto_accept_delay_hours: string };
type Props = {
  campaign: Campaign;
  editForm: EditForm;
  setEditForm: Dispatch<SetStateAction<EditForm>>;
  editPending: boolean;
  handleCampaignUpdate: (event: FormEvent<HTMLFormElement>) => void;
};

export function CampaignDetailsEditForm({ campaign, editForm, setEditForm, editPending, handleCampaignUpdate }: Props) {
  return (
    <Card>
      <CardHeader><CardTitle className="text-lg">Campaign details</CardTitle></CardHeader>
      <CardContent>
        <form
          className="space-y-3"
          onSubmit={(event) => void handleCampaignUpdate(event)}
        >
          <label className="block space-y-1 text-sm">
            <span>Title</span>
            <Input
              required
              value={editForm.title}
              onChange={(event) =>
                setEditForm((current) => ({ ...current, title: event.target.value }))
              }
            />
          </label>
          <label className="block space-y-1 text-sm">
            <span>Description</span>
            <textarea
              required
              className="min-h-24 w-full rounded-md border bg-background px-3 py-2"
              value={editForm.description}
              onChange={(event) =>
                setEditForm((current) => ({ ...current, description: event.target.value }))
              }
            />
          </label>
          <label className="block space-y-1 text-sm">
            <span>Auto-approve delay (hours)</span>
            <Input
              type="number"
              min={0}
              max={campaign.max_auto_accept_delay_hours}
              step={1}
              required
              value={editForm.auto_accept_delay_hours}
              onChange={(event) =>
                setEditForm((current) => ({
                  ...current,
                  auto_accept_delay_hours: event.target.value,
                }))
              }
            />
            <span className="text-xs text-muted-foreground">
              Auditors can approve or reject earlier. The maximum is{" "}
              {campaign.max_auto_accept_delay_hours} hours.
            </span>
          </label>
          <Button type="submit" disabled={editPending}>
            {editPending ? "Saving..." : "Save campaign"}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}
