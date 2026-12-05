import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Layer, Rect, Stage, Text } from "react-konva";
import type {
  AnnotationBox,
  AudioRegionAnnotation,
  ImageBoxAnnotation,
  MediaAnnotation,
  MediaAnnotationDocument,
  VideoRegionAnnotation,
  VideoTrackAnnotation,
} from "@/api/annotations";
import { Button } from "@/components/ui/button";
import type { TaskContentType } from "@/api/tasks";

type Resource = {
  id: string;
  original_name: string;
  url: string;
};

type MediaAnnotationEditorProps = {
  contentType: TaskContentType;
  resources: Resource[];
  labels: string[];
  value: MediaAnnotationDocument | undefined;
  readOnly: boolean;
  onChange: (value: MediaAnnotationDocument) => void;
};

const emptyDocument: MediaAnnotationDocument = { version: 1, items: [] };

type TimeRangeAnnotation = AudioRegionAnnotation | VideoRegionAnnotation;
type BoxDrawing = { x: number; y: number; width: number; height: number };

function normalizeDrawing(
  drawing: BoxDrawing,
  size: { width: number; height: number },
): AnnotationBox | null {
  const left = Math.max(0, Math.min(size.width, Math.min(drawing.x, drawing.x + drawing.width)));
  const top = Math.max(0, Math.min(size.height, Math.min(drawing.y, drawing.y + drawing.height)));
  const right = Math.max(0, Math.min(size.width, Math.max(drawing.x, drawing.x + drawing.width)));
  const bottom = Math.max(0, Math.min(size.height, Math.max(drawing.y, drawing.y + drawing.height)));
  const width = right - left;
  const height = bottom - top;
  if (width < 5 || height < 5) return null;
  return {
    x: left / size.width,
    y: top / size.height,
    width: width / size.width,
    height: height / size.height,
  };
}

function TimeRangeTimeline({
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
        </div>
      ))}
    </div>
  );
}

function boxAtTime(track: VideoTrackAnnotation, time: number): AnnotationBox | null {
  if (
    time < track.keyframes[0].time_seconds ||
    time > track.end_seconds
  ) {
    return null;
  }
  const nextIndex = track.keyframes.findIndex(
    (keyframe) => keyframe.time_seconds >= time,
  );
  if (nextIndex === 0) return track.keyframes[0].box;
  if (nextIndex < 0) return track.keyframes[track.keyframes.length - 1].box;

  const previous = track.keyframes[nextIndex - 1];
  const next = track.keyframes[nextIndex];
  if (track.interpolation === "hold") return previous.box;

  const progress =
    (time - previous.time_seconds) /
    (next.time_seconds - previous.time_seconds);
  return {
    x: previous.box.x + (next.box.x - previous.box.x) * progress,
    y: previous.box.y + (next.box.y - previous.box.y) * progress,
    width:
      previous.box.width +
      (next.box.width - previous.box.width) * progress,
    height:
      previous.box.height +
      (next.box.height - previous.box.height) * progress,
  };
}

function ImageBoxEditor({
  resource,
  items,
  label,
  readOnly,
  onChange,
}: {
  resource: Resource;
  items: ImageBoxAnnotation[];
  label: string;
  readOnly: boolean;
  onChange: (items: ImageBoxAnnotation[]) => void;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const imageRef = useRef<HTMLImageElement>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  const [drawing, setDrawing] = useState<BoxDrawing | null>(null);

  const measureImage = useCallback(() => {
    const image = imageRef.current;
    if (!image?.naturalWidth || !image.naturalHeight) return;
    const maxWidth = containerRef.current?.clientWidth || image.naturalWidth;
    const scale = Math.min(maxWidth / image.naturalWidth, 448 / image.naturalHeight, 1);
    setSize({
      width: Math.round(image.naturalWidth * scale),
      height: Math.round(image.naturalHeight * scale),
    });
  }, []);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const observer = new ResizeObserver(measureImage);
    observer.observe(container);
    return () => observer.disconnect();
  }, [measureImage]);

  const updateDrawing = (event: {
    target: { getStage: () => { getPointerPosition: () => { x: number; y: number } | null } | null };
  }) => {
    const stage = event.target.getStage();
    const point = stage?.getPointerPosition();
    if (!point) return;
    setDrawing((current) =>
      current
        ? { ...current, width: point.x - current.x, height: point.y - current.y }
        : current,
    );
  };

  const finishDrawing = () => {
    if (!drawing || !size.width || !size.height || !label) {
      setDrawing(null);
      return;
    }
    const box = normalizeDrawing(drawing, size);
    if (!box) {
      setDrawing(null);
      return;
    }
    onChange([
      ...items,
      {
        id: crypto.randomUUID(),
        resource_id: resource.id,
        kind: "image_box",
        label,
        box,
      },
    ]);
    setDrawing(null);
  };

  const updateBox = (item: ImageBoxAnnotation, x: number, y: number) => {
    const nextBox = {
      ...item.box,
      x: Math.max(0, Math.min(1 - item.box.width, x / size.width)),
      y: Math.max(0, Math.min(1 - item.box.height, y / size.height)),
    };
    onChange(items.map((current) =>
      current.id === item.id ? { ...current, box: nextBox } : current,
    ));
  };

  const drawingBox =
    drawing && size.width && size.height
      ? {
          x: Math.min(drawing.x, drawing.x + drawing.width),
          y: Math.min(drawing.y, drawing.y + drawing.height),
          width: Math.abs(drawing.width),
          height: Math.abs(drawing.height),
        }
      : null;

  return (
    <div ref={containerRef} className="w-full">
      <div
        className="relative mx-auto"
        style={{ width: size.width || "100%", height: size.height || "auto" }}
      >
        <img
          ref={imageRef}
          src={resource.url}
          alt={resource.original_name}
          onLoad={measureImage}
          className="block max-w-full object-contain"
          style={{ width: size.width || undefined, height: size.height || undefined }}
        />
        {size.width > 0 && size.height > 0 && (
          <Stage
            width={size.width}
            height={size.height}
            onMouseDown={(event) => {
              if (readOnly || event.target !== event.target.getStage()) return;
              const point = event.target.getStage()?.getPointerPosition();
              if (point) setDrawing({ x: point.x, y: point.y, width: 0, height: 0 });
            }}
            onMouseMove={updateDrawing}
            onMouseUp={finishDrawing}
            style={{ position: "absolute", inset: 0 }}
          >
            <Layer>
              {items.map((item) => (
                <Fragment key={item.id}>
                  <Rect
                    x={item.box.x * size.width}
                    y={item.box.y * size.height}
                    width={item.box.width * size.width}
                    height={item.box.height * size.height}
                    stroke="#2563eb"
                    strokeWidth={2}
                    fill="rgba(37, 99, 235, 0.16)"
                    draggable={!readOnly}
                    onDragEnd={(event) =>
                      updateBox(item, event.target.x(), event.target.y())
                    }
                  />
                  <Text
                    x={item.box.x * size.width + 2}
                    y={item.box.y * size.height + 2}
                    text={item.label}
                    fontSize={14}
                    fill="#ffffff"
                    stroke="#1e3a8a"
                    strokeWidth={0.5}
                    listening={false}
                  />
                </Fragment>
              ))}
              {drawingBox && (
                <Rect
                  {...drawingBox}
                  stroke="#f59e0b"
                  strokeWidth={2}
                  fill="rgba(245, 158, 11, 0.18)"
                  listening={false}
                />
              )}
            </Layer>
          </Stage>
        )}
      </div>
      {items.length > 0 && (
        <ul className="mt-3 space-y-2">
          {items.map((item, index) => (
            <li key={item.id} className="flex items-center justify-between rounded border px-3 py-2 text-sm">
              <span>{index + 1}. {item.label}</span>
              {!readOnly && (
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => onChange(items.filter((current) => current.id !== item.id))}
                >
                  Remove
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {!readOnly && (
        <p className="mt-2 text-xs text-muted-foreground">
          Drag on the image to draw a rectangle. Drag an existing rectangle to move it.
        </p>
      )}
    </div>
  );
}

function AudioRegionEditor({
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

function VideoEditor({
  resource,
  items,
  label,
  readOnly,
  onChange,
}: {
  resource: Resource;
  items: (VideoRegionAnnotation | VideoTrackAnnotation)[];
  label: string;
  readOnly: boolean;
  onChange: (items: (VideoRegionAnnotation | VideoTrackAnnotation)[]) => void;
}) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  const [duration, setDuration] = useState(0);
  const [currentTime, setCurrentTime] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [drawing, setDrawing] = useState<BoxDrawing | null>(null);
  const [selectedTrackId, setSelectedTrackId] = useState("");
  const [interpolation, setInterpolation] = useState<"hold" | "linear">("hold");

  const tracks = items.filter(
    (item): item is VideoTrackAnnotation => item.kind === "video_track",
  );
  const regions = items.filter(
    (item): item is VideoRegionAnnotation => item.kind === "video_region",
  );
  const measureVideo = useCallback(() => {
    const video = videoRef.current;
    if (!video?.videoWidth || !video.videoHeight) return;
    const maxWidth = containerRef.current?.clientWidth || video.videoWidth;
    const scale = Math.min(maxWidth / video.videoWidth, 448 / video.videoHeight, 1);
    setSize({
      width: Math.round(video.videoWidth * scale),
      height: Math.round(video.videoHeight * scale),
    });
  }, []);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const observer = new ResizeObserver(measureVideo);
    observer.observe(container);
    return () => observer.disconnect();
  }, [measureVideo]);

  useEffect(() => {
    const video = videoRef.current;
    if (!video || typeof video.requestVideoFrameCallback !== "function") return;
    let callbackId = 0;
    const updateTime = () => {
      setCurrentTime(video.currentTime);
      callbackId = video.requestVideoFrameCallback(updateTime);
    };
    callbackId = video.requestVideoFrameCallback(updateTime);
    return () => video.cancelVideoFrameCallback(callbackId);
  }, []);

  const selectedTrack = tracks.find((track) => track.id === selectedTrackId);

  useEffect(() => {
    if (selectedTrack) setInterpolation(selectedTrack.interpolation);
  }, [selectedTrack?.id, selectedTrack?.interpolation]);

  const addVideoBox = (box: AnnotationBox) => {
    const videoTime = videoRef.current?.currentTime ?? currentTime;
    if (selectedTrack) {
      const keyframes = [
        ...selectedTrack.keyframes.filter(
          (keyframe) => Math.abs(keyframe.time_seconds - videoTime) > 0.02,
        ),
        { time_seconds: videoTime, box },
      ].sort((first, second) => first.time_seconds - second.time_seconds);
      onChange(
        items.map((item) =>
          item.id === selectedTrack.id
            ? {
                ...selectedTrack,
                interpolation,
                end_seconds: Math.max(selectedTrack.end_seconds, videoTime),
                keyframes,
              }
            : item,
        ),
      );
      return;
    }

    const trackId = crypto.randomUUID();
    const track: VideoTrackAnnotation = {
      id: trackId,
      resource_id: resource.id,
      kind: "video_track",
      label,
      interpolation,
      end_seconds: Math.max(duration, videoTime),
      keyframes: [{ time_seconds: videoTime, box }],
    };
    onChange([...items, track]);
    setSelectedTrackId(trackId);
  };

  const finishDrawing = () => {
    if (!drawing || !size.width || !size.height || !label || !duration) {
      setDrawing(null);
      return;
    }
    const box = normalizeDrawing(drawing, size);
    if (!box) {
      setDrawing(null);
      return;
    }
    addVideoBox(box);
    setDrawing(null);
  };

  const updateVideoBox = (track: VideoTrackAnnotation, x: number, y: number) => {
    const box = boxAtTime(track, currentTime);
    if (!box || !size.width || !size.height) return;
    const nextBox = {
      ...box,
      x: Math.max(0, Math.min(1 - box.width, x / size.width)),
      y: Math.max(0, Math.min(1 - box.height, y / size.height)),
    };
    const videoTime = videoRef.current?.currentTime ?? currentTime;
    const keyframes = [
      ...track.keyframes.filter(
        (keyframe) => Math.abs(keyframe.time_seconds - videoTime) > 0.02,
      ),
      { time_seconds: videoTime, box: nextBox },
    ].sort((first, second) => first.time_seconds - second.time_seconds);
    onChange(
      items.map((item) =>
        item.id === track.id
          ? { ...track, keyframes, end_seconds: Math.max(track.end_seconds, videoTime) }
          : item,
      ),
    );
  };

  const drawingBox =
    drawing && size.width && size.height
      ? {
          x: Math.min(drawing.x, drawing.x + drawing.width),
          y: Math.min(drawing.y, drawing.y + drawing.height),
          width: Math.abs(drawing.width),
          height: Math.abs(drawing.height),
        }
      : null;

  return (
    <div className="space-y-4">
      <div ref={containerRef} className="w-full">
        <div className="relative mx-auto" style={{ width: size.width || "100%", height: size.height || "auto" }}>
          <video
            ref={videoRef}
            src={resource.url}
            preload="metadata"
            className="block max-w-full rounded-md bg-black"
            style={{ width: size.width || undefined, height: size.height || undefined }}
            onLoadedMetadata={(event) => {
              const mediaDuration = event.currentTarget.duration;
              setDuration(Number.isFinite(mediaDuration) ? mediaDuration : 0);
              setCurrentTime(event.currentTarget.currentTime);
              measureVideo();
            }}
            onTimeUpdate={(event) => setCurrentTime(event.currentTarget.currentTime)}
            onSeeked={(event) => setCurrentTime(event.currentTarget.currentTime)}
            onPlay={() => setPlaying(true)}
            onPause={() => setPlaying(false)}
          />
          {size.width > 0 && size.height > 0 && (
            <Stage
              width={size.width}
              height={size.height}
              onMouseDown={(event) => {
                if (
                  readOnly ||
                  event.target !== event.target.getStage() ||
                  !duration
                ) return;
                const point = event.target.getStage()?.getPointerPosition();
                if (point) setDrawing({ x: point.x, y: point.y, width: 0, height: 0 });
              }}
              onMouseMove={(event) => {
                const point = event.target.getStage()?.getPointerPosition();
                if (point) {
                  setDrawing((current) =>
                    current
                      ? { ...current, width: point.x - current.x, height: point.y - current.y }
                      : current,
                  );
                }
              }}
              onMouseUp={finishDrawing}
              style={{ position: "absolute", inset: 0 }}
            >
              <Layer>
                {tracks.map((track) => {
                  const box = boxAtTime(track, currentTime);
                  if (!box) return null;
                  return (
                    <Fragment key={track.id}>
                      <Rect
                        x={box.x * size.width}
                        y={box.y * size.height}
                        width={box.width * size.width}
                        height={box.height * size.height}
                        stroke={track.id === selectedTrackId ? "#f59e0b" : "#2563eb"}
                        strokeWidth={2}
                        fill="rgba(37, 99, 235, 0.16)"
                        draggable={!readOnly}
                        onDragEnd={(event) => updateVideoBox(track, event.target.x(), event.target.y())}
                      />
                      <Text
                        x={box.x * size.width + 2}
                        y={box.y * size.height + 2}
                        text={track.label}
                        fontSize={14}
                        fill="#ffffff"
                        stroke="#1e3a8a"
                        strokeWidth={0.5}
                        listening={false}
                      />
                    </Fragment>
                  );
                })}
                {drawingBox && (
                  <Rect
                    {...drawingBox}
                    stroke="#f59e0b"
                    strokeWidth={2}
                    fill="rgba(245, 158, 11, 0.18)"
                    listening={false}
                  />
                )}
              </Layer>
            </Stage>
          )}
        </div>
      </div>

      <div className="flex items-center gap-3">
        <Button
          variant="outline"
          size="sm"
          disabled={!duration}
          onClick={() => {
            const video = videoRef.current;
            if (!video) return;
            if (video.paused) void video.play();
            else video.pause();
          }}
        >
          {playing ? "Pause" : "Play"}
        </Button>
        <input
          aria-label="Video position"
          className="min-w-0 flex-1"
          type="range"
          min="0"
          max={duration || 1}
          step="0.01"
          value={Math.min(currentTime, duration || 0)}
          disabled={!duration}
          onChange={(event) => {
            const time = Number(event.target.value);
            if (videoRef.current) videoRef.current.currentTime = time;
            setCurrentTime(time);
          }}
        />
      </div>

      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="text-muted-foreground">
          {currentTime.toFixed(2)} / {duration ? duration.toFixed(2) : "—"} s
        </span>
        {!readOnly && (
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

      <section className="space-y-2 rounded-md border p-3">
        {!readOnly && <h3 className="text-sm font-medium">Label a time range</h3>}
        <TimeRangeTimeline
          resourceId={resource.id}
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
      </section>

      {tracks.length > 0 && (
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
      {!readOnly && (
        <p className="text-xs text-muted-foreground">
          Pause the video on a frame and draw a box. Add boxes for the same track at later points to create keyframes.
          Intermediate boxes are held or linearly interpolated; no automatic object tracking is performed.
        </p>
      )}
    </div>
  );
}

export default function MediaAnnotationEditor({
  contentType,
  resources,
  labels,
  value,
  readOnly,
  onChange,
}: MediaAnnotationEditorProps) {
  const document = value || emptyDocument;
  const [resourceId, setResourceId] = useState(resources[0]?.id || "");
  const [label, setLabel] = useState(labels[0] || "");
  const items = document.items;

  useEffect(() => {
    if (!resources.some((resource) => resource.id === resourceId)) {
      setResourceId(resources[0]?.id || "");
    }
  }, [resourceId, resources]);

  useEffect(() => {
    if (!labels.includes(label)) setLabel(labels[0] || "");
  }, [label, labels]);

  const resource = resources.find((item) => item.id === resourceId);
  const resourceItems = useMemo(
    () => items.filter((item) => item.resource_id === resourceId),
    [items, resourceId],
  );
  const replaceResourceItems = (nextItems: MediaAnnotation[]) => {
    const unaffectedItems = items.filter((item) => item.resource_id !== resourceId);
    onChange({ version: 1, items: [...unaffectedItems, ...nextItems] });
  };

  if (!resource) return <p className="text-sm text-muted-foreground">No media file is available.</p>;

  return (
    <div className="space-y-4">
      {resources.length > 1 && (
        <div className="flex flex-wrap gap-2">
          {resources.map((item, index) => (
            <Button
              key={item.id}
              variant={item.id === resourceId ? "default" : "outline"}
              size="sm"
              onClick={() => setResourceId(item.id)}
            >
              {index + 1}. {item.original_name}
            </Button>
          ))}
        </div>
      )}
      {!readOnly && labels.length > 0 && (
        <label className="flex items-center gap-2 text-sm">
          Label
          <select
            className="h-9 rounded-md border bg-background px-3"
            value={label}
            onChange={(event) => setLabel(event.target.value)}
          >
            {labels.map((item) => <option key={item} value={item}>{item}</option>)}
          </select>
        </label>
      )}

      {contentType === "image" && (
        <ImageBoxEditor
          key={resource.id}
          resource={resource}
          items={resourceItems.filter(
            (item): item is ImageBoxAnnotation => item.kind === "image_box",
          )}
          label={label}
          readOnly={readOnly}
          onChange={(next) =>
            replaceResourceItems([
              ...resourceItems.filter((item) => item.kind !== "image_box"),
              ...next,
            ])
          }
        />
      )}
      {contentType === "audio" && (
        <AudioRegionEditor
          key={resource.id}
          resource={resource}
          items={resourceItems.filter(
            (item): item is AudioRegionAnnotation => item.kind === "audio_region",
          )}
          label={label}
          readOnly={readOnly}
          onChange={(next) =>
            replaceResourceItems([
              ...resourceItems.filter((item) => item.kind !== "audio_region"),
              ...next,
            ])
          }
        />
      )}
      {contentType === "video" && (
        <VideoEditor
          key={resource.id}
          resource={resource}
          items={resourceItems.filter(
            (item): item is VideoRegionAnnotation | VideoTrackAnnotation =>
              item.kind === "video_region" || item.kind === "video_track",
          )}
          label={label}
          readOnly={readOnly}
          onChange={(next) =>
            replaceResourceItems([
              ...resourceItems.filter(
                (item) => item.kind !== "video_region" && item.kind !== "video_track",
              ),
              ...next,
            ])
          }
        />
      )}
      {readOnly && items.length === 0 && (
        <p className="text-sm text-muted-foreground">No annotations were submitted.</p>
      )}
    </div>
  );
}
