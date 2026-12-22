import { useRef, useState } from "react";
import type { AudioRegionAnnotation, VideoRegionAnnotation } from "@/api/annotations";
import { Button } from "@/components/ui/button";

type TimeRangeAnnotation = AudioRegionAnnotation | VideoRegionAnnotation;

export function TimeRangeTimeline({
  resourceId,
  kind,
  items,
  label,
  duration,
  currentTime,
  readOnly,
  onChange,
}: {
  resourceId: string;
  kind: "audio_region" | "video_region";
  items: TimeRangeAnnotation[];
  label: string;
  duration: number;
  currentTime: number;
  readOnly: boolean;
  onChange: (items: TimeRangeAnnotation[]) => void;
}) {
  const timelineRef = useRef<HTMLDivElement>(null);
  const dragStartRef = useRef<number | null>(null);
  const [draft, setDraft] = useState<{ start: number; end: number } | null>(null);

  const timeAtPointer = (clientX: number) => {
    const bounds = timelineRef.current?.getBoundingClientRect();
    if (!bounds || !duration) return 0;
    return Math.max(0, Math.min(duration, ((clientX - bounds.left) / bounds.width) * duration));
  };

  const addRange = (start: number, end: number) => {
    if (readOnly || !label || end - start < 0.05) return;
    onChange([
      ...items,
      {
        id: crypto.randomUUID(),
        resource_id: resourceId,
        kind,
        label,
        start_seconds: start,
        end_seconds: end,
      },
    ]);
  };

  const changeRange = (
    item: TimeRangeAnnotation,
    field: "start_seconds" | "end_seconds",
    rawValue: string,
  ) => {
    const nextValue = Number(rawValue);
    if (!Number.isFinite(nextValue) || nextValue < 0 || nextValue > duration) return;
    const start = field === "start_seconds" ? nextValue : item.start_seconds;
    const end = field === "end_seconds" ? nextValue : item.end_seconds;
    if (end <= start) return;
    onChange(items.map((current) =>
      current.id === item.id ? { ...item, [field]: nextValue } : current,
    ));
  };

  return (
    <div className="space-y-3">
      <div
        ref={timelineRef}
        className={`relative h-16 touch-none overflow-hidden rounded-md border bg-muted/60 ${readOnly ? "" : "cursor-crosshair"}`}
        onPointerDown={(event) => {
          if (readOnly || !duration) return;
          event.currentTarget.setPointerCapture(event.pointerId);
          const time = timeAtPointer(event.clientX);
          dragStartRef.current = time;
          setDraft({ start: time, end: time });
        }}
        onPointerMove={(event) => {
          if (dragStartRef.current === null) return;
          const start = dragStartRef.current;
          setDraft({
            start: Math.min(start, timeAtPointer(event.clientX)),
            end: Math.max(start, timeAtPointer(event.clientX)),
          });
        }}
        onPointerUp={(event) => {
          if (dragStartRef.current === null) return;
          const start = dragStartRef.current;
          const end = timeAtPointer(event.clientX);
          addRange(Math.min(start, end), Math.max(start, end));
          dragStartRef.current = null;
          setDraft(null);
        }}
        onPointerCancel={() => {
          dragStartRef.current = null;
          setDraft(null);
        }}
      >
        {duration > 0 && items.map((item) => (
          <div
            key={item.id}
            className="pointer-events-none absolute bottom-2 top-2 rounded-sm border border-blue-700 bg-blue-500/40"
            style={{
              left: `${(item.start_seconds / duration) * 100}%`,
              width: `${((item.end_seconds - item.start_seconds) / duration) * 100}%`,
            }}
            title={`${item.label}: ${item.start_seconds.toFixed(2)}–${item.end_seconds.toFixed(2)} s`}
          />
        ))}
        {duration > 0 && draft && (
          <div
            className="pointer-events-none absolute bottom-1 top-1 rounded-sm border border-amber-600 bg-amber-400/40"
            style={{
              left: `${(draft.start / duration) * 100}%`,
              width: `${((draft.end - draft.start) / duration) * 100}%`,
            }}
          />
        )}
        {duration > 0 && (
          <div
            className="pointer-events-none absolute bottom-0 top-0 z-10 w-px bg-red-600"
            style={{ left: `${(currentTime / duration) * 100}%` }}
          />
        )}
      </div>
      <div className="flex justify-between text-xs text-muted-foreground">
        <span>0.00 s</span>
        <span>{duration ? `${duration.toFixed(2)} s` : "Loading duration..."}</span>
      </div>
      {!readOnly && (
        <p className="text-xs text-muted-foreground">
          Drag across the timeline to add a range, then adjust its start and end times below.
        </p>
      )}
      {items.map((item) => (
        <div key={item.id} className="flex flex-wrap items-center gap-2 rounded border px-3 py-2 text-sm">
          <span className="min-w-24 flex-1">{item.label}</span>
          <label className="flex items-center gap-1 text-xs">
            Start
            <input
              className="h-8 w-24 rounded-md border bg-background px-2 text-sm"
              type="number"
              min="0"
              max={duration || undefined}
              step="0.01"
              value={item.start_seconds}
              disabled={readOnly}
              onChange={(event) => changeRange(item, "start_seconds", event.target.value)}
            />
          </label>
          <label className="flex items-center gap-1 text-xs">
            End
            <input
              className="h-8 w-24 rounded-md border bg-background px-2 text-sm"
              type="number"
              min="0"
              max={duration || undefined}
              step="0.01"
              value={item.end_seconds}
              disabled={readOnly}
              onChange={(event) => changeRange(item, "end_seconds", event.target.value)}
            />
          </label>
          {!readOnly && (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => onChange(items.filter((current) => current.id !== item.id))}
            >
              Remove
            </Button>
          )}
          <label className="w-full space-y-1 text-xs">
            <span>Text / transcription</span>
            <textarea
              className="min-h-16 w-full rounded-md border bg-background p-2 text-sm"
              value={item.text ?? ""}
              readOnly={readOnly}
              placeholder="Optional text for this time range"
              onChange={(event) => {
                const text = event.target.value;
                onChange(items.map((current) =>
                  current.id === item.id ? { ...current, text } : current,
                ));
              }}
            />
          </label>
        </div>
      ))}
    </div>
  );
}
