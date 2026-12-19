import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";
import { getAuditorReviewQueue, type AuditorReviewQueueItem } from "@/api/assignments";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ChevronDown, ChevronUp, SlidersHorizontal } from "lucide-react";
import { filterAndSortReviewQueue, formatTimeRemaining, timestamp, type ReviewQueueSort } from "./reviewQueueHelpers";

const PAGE_SIZE = 12;

export default function AuditorReviewQueuePage() {
  const navigate = useNavigate();
  const [items, setItems] = useState<AuditorReviewQueueItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);
  const [filtersOpen, setFiltersOpen] = useState(true);
  const [campaignName, setCampaignName] = useState("");
  const [sort, setSort] = useState<ReviewQueueSort>("submitted_asc");
  const [page, setPage] = useState(1);
  const [now, setNow] = useState(() => Date.now());
  const filteredItems = useMemo(
    () => filterAndSortReviewQueue(items, campaignName, sort),
    [items, campaignName, sort],
  );
  const pages = Math.max(1, Math.ceil(filteredItems.length / PAGE_SIZE));
  const currentPage = Math.min(page, pages);
  const visibleItems = filteredItems.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE);

  const loadQueue = useCallback(async () => {
    setLoading(true);
    setLoadError(false);
    try {
      setItems(await getAuditorReviewQueue());
    } catch {
      setLoadError(true);
      toast.error("Could not load tasks for review.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadQueue();
  }, [loadQueue]);

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 60_000);
    return () => window.clearInterval(timer);
  }, []);

  return (
    <main className="mx-auto w-full max-w-7xl space-y-6 p-6 text-left">
      <div>
        <h1 className="text-2xl font-semibold">Tasks for review</h1>
      </div>
      <Card>
        <CardHeader className="flex flex-row items-center justify-between space-y-0">
          <CardTitle className="flex items-center gap-2 text-base"><SlidersHorizontal className="h-4 w-4" />Filters</CardTitle>
          <Button variant="ghost" size="icon" aria-label={filtersOpen ? "Collapse filters" : "Expand filters"} onClick={() => setFiltersOpen((open) => !open)}>
            {filtersOpen ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
          </Button>
        </CardHeader>
        {filtersOpen && (
          <CardContent className="grid gap-4 sm:grid-cols-2">
            <div>
              <Label htmlFor="review-campaign" className="mb-2">Campaign name</Label>
              <Input id="review-campaign" value={campaignName} onChange={(event) => {
                setCampaignName(event.target.value);
                setPage(1);
              }} />
            </div>
            <div>
              <Label htmlFor="review-sort" className="mb-2">Sort by</Label>
              <select id="review-sort" className="h-9 w-full rounded-md border bg-background px-3 text-sm" value={sort} onChange={(event) => {
                setSort(event.target.value as ReviewQueueSort);
                setPage(1);
              }}>
                <option value="submitted_asc">Submitted: oldest first</option>
                <option value="submitted_desc">Submitted: newest first</option>
                <option value="deadline_asc">Auto-approval: least time left</option>
                <option value="deadline_desc">Auto-approval: most time left</option>
              </select>
            </div>
          </CardContent>
        )}
      </Card>
      <Card>
        <CardContent className="p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b text-muted-foreground">
                <tr>
                  <th scope="col" className="p-4">Task</th>
                  <th scope="col" className="p-4">Campaign</th>
                  <th scope="col" className="p-4">Submitted</th>
                  <th scope="col" className="p-4">Time until auto-approval</th>
                  <th scope="col" className="p-4"><span className="sr-only">Action</span></th>
                </tr>
              </thead>
              <tbody>
                {visibleItems.map((item) => {
                  const submitted = timestamp(item.submitted_at);
                  return (
                    <tr key={item.assignment_id} className="border-b last:border-0">
                      <td className="max-w-sm p-4"><p className="line-clamp-2 font-medium">{item.instruction || `Task ${item.task_id}`}</p></td>
                      <td className="p-4">{item.campaign_title}</td>
                      <td className="whitespace-nowrap p-4">{submitted === null ? "—" : new Date(submitted).toLocaleString("en-US")}</td>
                      <td className="p-4">{formatTimeRemaining(item.auto_accept_at, now)}</td>
                      <td className="p-4">
                        <Button size="sm" onClick={() => navigate(`/assignments/${item.assignment_id}/review`)}>Review submission</Button>
                      </td>
                    </tr>
                  );
                })}
                {(loading || loadError || visibleItems.length === 0) && (
                  <tr><td className="p-8 text-center text-muted-foreground" colSpan={5}>
                    {loading ? "Loading review queue..." : loadError ? "Could not load tasks for review." : items.length === 0 ? "No tasks are waiting for your review." : "No tasks match the selected filters."}
                  </td></tr>
                )}
              </tbody>
            </table>
          </div>
        </CardContent>
      </Card>
      {!loading && !loadError && (
        <div className="flex items-center justify-between">
          <span className="text-sm text-muted-foreground">Page {currentPage} of {pages}</span>
          <div className="flex gap-2">
            <Button variant="outline" disabled={currentPage <= 1} onClick={() => setPage(currentPage - 1)}>Previous</Button>
            <Button variant="outline" disabled={currentPage >= pages} onClick={() => setPage(currentPage + 1)}>Next</Button>
          </div>
        </div>
      )}
    </main>
  );
}
