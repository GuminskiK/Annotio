import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { getMyCampaigns, type Campaign } from "@/api/campaigns";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";

export default function MyCampaignsPage() {
  const navigate = useNavigate();
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    getMyCampaigns()
      .then(setCampaigns)
      .catch(() => setError("Could not load campaigns."))
      .finally(() => setLoading(false));
  }, []);

  return (
    <main className="mx-auto w-full max-w-7xl space-y-6 p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">My campaigns</h1>
        </div>
        <Button onClick={() => navigate("/campaigns/new")}>Create campaign</Button>
      </div>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {loading ? (
        <p className="text-muted-foreground">Loading campaigns...</p>
      ) : campaigns.length === 0 ? (
        <Card><CardContent className="p-8 text-center text-muted-foreground">You don't have any campaigns yet.</CardContent></Card>
      ) : (
        <Card>
          <CardContent className="p-0">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[700px] text-left text-sm">
                <thead className="border-b text-muted-foreground">
                  <tr>
                    <th className="p-4">Campaign</th>
                    <th className="p-4">Status</th>
                    <th className="p-4">Acceptance strategy</th>
                    <th className="p-4">Locked budget</th>
                    <th className="p-4" />
                  </tr>
                </thead>
                <tbody>
                  {campaigns.map((campaign) => (
                    <tr key={campaign.id} className="border-b last:border-0">
                      <td className="max-w-md p-4">
                        <p className="font-medium">{campaign.title}</p>
                        <p className="mt-1 line-clamp-2 text-xs text-muted-foreground">
                          {campaign.description}
                        </p>
                      </td>
                      <td className="p-4 capitalize">
                        <p>{campaign.status}</p>
                        {campaign.status === "pausing" && (
                          <p className="mt-1 text-xs normal-case text-muted-foreground">
                            {campaign.pause_estimated_at
                              ? `Expected no later than ${new Date(campaign.pause_estimated_at).toLocaleString()}.`
                              : `${campaign.pause_pending_assignments} assignments are still being completed or reviewed.`}
                          </p>
                        )}
                        {campaign.status === "paused" && campaign.paused_at && (
                          <p className="mt-1 text-xs normal-case text-muted-foreground">
                            Paused {new Date(campaign.paused_at).toLocaleString()}
                          </p>
                        )}
                      </td>
                      <td className="p-4">{campaign.acceptance_strategy}</td>
                      <td className="p-4">{campaign.locked_budget}</td>
                      <td className="p-4">
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => navigate(`/campaigns/${campaign.id}`)}
                        >
                          Details
                        </Button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>
      )}
    </main>
  );
}
