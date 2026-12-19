import type { AuditorReviewQueueItem } from "@/api/assignments";

export type ReviewQueueSort = "submitted_asc" | "submitted_desc" | "deadline_asc" | "deadline_desc";

export function timestamp(value: string | null): number | null {
  if (!value) return null;
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? parsed : null;
}

export function filterAndSortReviewQueue(
  items: AuditorReviewQueueItem[],
  campaignName: string,
  sort: ReviewQueueSort,
): AuditorReviewQueueItem[] {
  const query = campaignName.trim().toLocaleLowerCase();
  const key = sort.startsWith("submitted") ? "submitted_at" : "auto_accept_at";
  const direction = sort.endsWith("_asc") ? 1 : -1;
  return items
    .filter((item) => item.campaign_title.toLocaleLowerCase().includes(query))
    .sort((a, b) => {
      const first = timestamp(a[key]);
      const second = timestamp(b[key]);
      if (first === null) return second === null ? 0 : 1;
      if (second === null) return -1;
      return direction * (first - second);
    });
}

export function formatTimeRemaining(deadline: string | null, now: number): string {
  const due = timestamp(deadline);
  if (due === null) return "—";
  if (due <= now) return "Due (awaiting auto-approval)";
  const minutes = Math.ceil((due - now) / 60_000);
  const days = Math.floor(minutes / 1440);
  const hours = Math.floor((minutes % 1440) / 60);
  const remainingMinutes = minutes % 60;
  return [
    days ? `${days}d` : "",
    hours ? `${hours}h` : "",
    remainingMinutes ? `${remainingMinutes}m` : "",
  ].filter(Boolean).join(" ");
}
