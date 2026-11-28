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
      .catch(() => setError("Nie udało się pobrać kampanii."))
      .finally(() => setLoading(false));
  }, []);

  return (
    <main className="mx-auto w-full max-w-7xl space-y-6 p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">Moje kampanie</h1>
        </div>
        <Button onClick={() => navigate("/campaigns/new")}>Utwórz kampanię</Button>
      </div>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {loading ? (
        <p className="text-muted-foreground">Ładowanie kampanii...</p>
      ) : campaigns.length === 0 ? (
        <Card><CardContent className="p-8 text-center text-muted-foreground">Nie masz jeszcze kampanii.</CardContent></Card>
      ) : (
        <Card>
          <CardContent className="p-0">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[700px] text-left text-sm">
                <thead className="border-b text-muted-foreground">
                  <tr>
                    <th className="p-4">Kampania</th>
                    <th className="p-4">Status</th>
                    <th className="p-4">Strategia akceptacji</th>
                    <th className="p-4">Zablokowany budżet</th>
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
                      <td className="p-4 capitalize">{campaign.status}</td>
                      <td className="p-4">{campaign.acceptance_strategy}</td>
                      <td className="p-4">{campaign.locked_budget}</td>
                      <td className="p-4">
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => navigate(`/campaigns/${campaign.id}`)}
                        >
                          Szczegóły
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
