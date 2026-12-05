import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { getRanking, type RankingEntry } from "@/api/ranking";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";

export default function AdminRanking() {
  const [ranking, setRanking] = useState<RankingEntry[]>([]);
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const navigate = useNavigate();

  useEffect(() => {
    let active = true;
    getRanking()
      .then((results) => {
        if (active) setRanking(results);
      })
      .catch(() => {
        if (active) toast.error("Nie udało się pobrać rankingu.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const filteredRanking = useMemo(() => {
    const query = search.trim().toLocaleLowerCase();
    if (!query) return ranking;
    return ranking.filter((entry) =>
      entry.username.toLocaleLowerCase().includes(query)
      || entry.user_id.toLocaleLowerCase().includes(query),
    );
  }, [ranking, search]);

  return (
    <div className="flex h-full w-full flex-col gap-4 text-left">
      <div>
        <h1 className="text-2xl font-semibold">Ranking użytkowników</h1>
        <p className="text-sm text-muted-foreground">
          Użytkownicy z minimalną liczbą zakończonych zadań, sortowani po odsetku odrzuceń.
        </p>
      </div>
      <Input
        value={search}
        onChange={(event) => setSearch(event.target.value)}
        placeholder="Szukaj po nazwie użytkownika lub ID"
        aria-label="Szukaj użytkownika w rankingu"
      />
      <Card className="min-h-0 flex-1">
        <CardContent className="h-full overflow-auto p-0">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Miejsce</TableHead>
                <TableHead>Użytkownik</TableHead>
                <TableHead>Odrzucone</TableHead>
                <TableHead>Łącznie</TableHead>
                <TableHead>Odsetek odrzuceń</TableHead>
                <TableHead className="text-right">Akcja</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {loading ? (
                <TableRow><TableCell colSpan={6} className="py-8 text-center">Ładowanie rankingu...</TableCell></TableRow>
              ) : filteredRanking.length === 0 ? (
                <TableRow><TableCell colSpan={6} className="py-8 text-center text-muted-foreground">Brak pasujących użytkowników.</TableCell></TableRow>
              ) : filteredRanking.map((entry) => (
                <TableRow key={entry.user_id}>
                  <TableCell>{ranking.indexOf(entry) + 1}</TableCell>
                  <TableCell>
                    <div className="font-medium">{entry.username}</div>
                    <div className="font-mono text-xs text-muted-foreground">{entry.user_id}</div>
                  </TableCell>
                  <TableCell>{entry.rejected_tasks}</TableCell>
                  <TableCell>{entry.total_tasks}</TableCell>
                  <TableCell>{(entry.rejection_rate * 100).toFixed(1)}%</TableCell>
                  <TableCell className="text-right">
                    <Button size="sm" variant="outline" onClick={() => navigate(`/user/settings/${entry.user_id}`)}>
                      Szczegóły użytkownika
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </div>
  );
}
