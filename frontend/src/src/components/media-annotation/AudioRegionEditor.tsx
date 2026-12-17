import { useRef, useState } from "react";
import type { AudioRegionAnnotation } from "@/api/annotations";
import { TimeRangeTimeline } from "./TimeRangeTimeline";
import type { Resource } from "./types";

export function AudioRegionEditor({
  resource,
  items,
  label,
  readOnly,
  onChange,
}: {
  resource: Resource;
  items: AudioRegionAnnotation[];
  label: string;
  readOnly: boolean;
  onChange: (items: AudioRegionAnnotation[]) => void;
}) {
  const audioRef = useRef<HTMLAudioElement>(null);
  const [duration, setDuration] = useState(0);
  const [currentTime, setCurrentTime] = useState(0);

  return (
    <div className="space-y-3">
      <audio
        ref={audioRef}
        controls
        preload="metadata"
        src={resource.url}
        className="w-full"
        onLoadedMetadata={(event) => {
          const mediaDuration = event.currentTarget.duration;
          setDuration(Number.isFinite(mediaDuration) ? mediaDuration : 0);
        }}
        onTimeUpdate={(event) => setCurrentTime(event.currentTarget.currentTime)}
        onSeeked={(event) => setCurrentTime(event.currentTarget.currentTime)}
      />
      <TimeRangeTimeline
        resourceId={resource.id}
        kind="audio_region"
        items={items}
        label={label}
        duration={duration}
        currentTime={currentTime}
        readOnly={readOnly}
        onChange={(next) =>
          onChange(next.filter(
            (item): item is AudioRegionAnnotation => item.kind === "audio_region",
          ))
        }
      />
    </div>
  );
}
