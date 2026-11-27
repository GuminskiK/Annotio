import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { getMyCampaigns, type Campaign } from "@/api/campaigns";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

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
          <p className="text-sm text-muted-foreground">Kampanie utworzone przez Ciebie.</p>
        </div>
        <Button onClick={() => navigate("/campaigns/new")}>Utwórz kampanię</Button>
      </div>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {loading ? (
        <p className="text-muted-foreground">Ładowanie kampanii...</p>
      ) : campaigns.length === 0 ? (
        <Card><CardContent className="p-8 text-center text-muted-foreground">Nie masz jeszcze kampanii.</CardContent></Card>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {campaigns.map((campaign) => (
            <Card key={campaign.id}>
              <CardHeader>
                <CardTitle>{campaign.title}</CardTitle>
                <span className="w-fit rounded-full bg-muted px-2 py-1 text-xs capitalize">{campaign.status}</span>
              </CardHeader>
              <CardContent className="space-y-4">
                <p className="line-clamp-3 text-sm text-muted-foreground">{campaign.description}</p>
                <p className="text-xs text-muted-foreground">Strategia: {campaign.acceptance_strategy}</p>
                <Button variant="outline" onClick={() => navigate(`/campaigns/${campaign.id}`)}>
                  Szczegóły kampanii
                </Button>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </main>
  );
}
