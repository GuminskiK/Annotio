import type { VideoRegionAnnotation, VideoTrackAnnotation } from "@/api/annotations";
import { Button } from "@/components/ui/button";
import { TimeRangeTimeline } from "./TimeRangeTimeline";

type VideoItem = VideoRegionAnnotation | VideoTrackAnnotation;

export function VideoAnnotationControls({
  resourceId, mode, items, tracks, regions, label, duration, currentTime, readOnly,
  selectedTrackId, selectedTrack, interpolation, setSelectedTrackId, setInterpolation, onChange,
}: {
  resourceId: string;
  mode: "box" | "range" | "both";
  items: VideoItem[];
  tracks: VideoTrackAnnotation[];
  regions: VideoRegionAnnotation[];
  label: string;
  duration: number;
  currentTime: number;
  readOnly: boolean;
  selectedTrackId: string;
  selectedTrack: VideoTrackAnnotation | undefined;
  interpolation: "hold" | "linear";
  setSelectedTrackId: (id: string) => void;
  setInterpolation: (mode: "hold" | "linear") => void;
  onChange: (items: VideoItem[]) => void;
}) {
  return (
    <>
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="text-muted-foreground">
          {currentTime.toFixed(2)} / {duration ? duration.toFixed(2) : "—"} s
        </span>
        {!readOnly && mode !== "range" && (
          <>
            <label className="flex items-center gap-2">
              Track
              <select
                className="h-9 rounded-md border bg-background px-2"
                value={selectedTrackId}
                onChange={(event) => setSelectedTrackId(event.target.value)}
              >
                <option value="">New object</option>
                {tracks.map((track) => (
                  <option key={track.id} value={track.id}>{track.label}</option>
                ))}
              </select>
            </label>
            <label className="flex items-center gap-2">
              Between keyframes
              <select
                className="h-9 rounded-md border bg-background px-2"
                value={selectedTrack?.interpolation || interpolation}
                onChange={(event) => {
                  const mode = event.target.value as "hold" | "linear";
                  setInterpolation(mode);
                  if (selectedTrack) {
                    onChange(items.map((item) =>
                      item.id === selectedTrack.id ? { ...selectedTrack, interpolation: mode } : item,
                    ));
                  }
                }}
              >
                <option value="hold">Keep previous box</option>
                <option value="linear">Interpolate between boxes</option>
              </select>
            </label>
            {selectedTrack && (
              <Button
                variant="outline"
                size="sm"
                disabled={
                  currentTime <= selectedTrack.keyframes[0].time_seconds ||
                  currentTime <
                    selectedTrack.keyframes[selectedTrack.keyframes.length - 1].time_seconds
                }
                onClick={() =>
                  onChange(items.map((item) =>
                    item.id === selectedTrack.id
                      ? { ...selectedTrack, end_seconds: currentTime }
                      : item,
                  ))
                }
              >
                End track here
              </Button>
            )}
          </>
        )}
      </div>
      {mode !== "box" && <section className="space-y-2 rounded-md border p-3">
        {!readOnly && <h3 className="text-sm font-medium">Label a time range</h3>}
        <TimeRangeTimeline
          resourceId={resourceId}
          kind="video_region"
          items={regions}
          label={label}
          duration={duration}
          currentTime={currentTime}
          readOnly={readOnly}
          onChange={(nextRegions) =>
            onChange([
              ...tracks,
              ...nextRegions.filter(
                (item): item is VideoRegionAnnotation => item.kind === "video_region",
              ),
            ])
          }
        />
      </section>}
      {mode !== "range" && tracks.length > 0 && (
        <ul className="space-y-2">
          {tracks.map((track) => (
            <li key={track.id} className="flex items-center justify-between rounded border px-3 py-2 text-sm">
              <button
                type="button"
                className="text-left"
                disabled={readOnly}
                onClick={() => setSelectedTrackId(track.id)}
              >
                {track.label} · {track.keyframes.length} keyframe(s) · {track.interpolation}
              </button>
              {!readOnly && (
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    onChange(items.filter((item) => item.id !== track.id));
                    if (selectedTrackId === track.id) setSelectedTrackId("");
                  }}
                >
                  Remove
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {!readOnly && mode !== "range" && (
        <p className="text-xs text-muted-foreground">
          Pause the video on a frame and draw a box. Add boxes for the same track at later points to create keyframes.
          Intermediate boxes are held or linearly interpolated; no automatic object tracking is performed.
        </p>
      )}
    </>
  );
}
