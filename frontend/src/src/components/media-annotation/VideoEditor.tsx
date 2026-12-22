import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import { Layer, Rect, Stage, Text } from "react-konva";
import type {
  AnnotationBox, VideoRegionAnnotation, VideoTrackAnnotation,
} from "@/api/annotations";
import { Button } from "@/components/ui/button";
import { boxAtTime, normalizeDrawing } from "./geometry";
import { VideoAnnotationControls } from "./VideoAnnotationControls";
import type { BoxDrawing, Resource } from "./types";

export function VideoEditor({
  resource,
  mode,
  items,
  label,
  readOnly,
  onChange,
}: {
  resource: Resource;
  mode: "box" | "range" | "both";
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
          {mode !== "range" && size.width > 0 && size.height > 0 && (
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

      <VideoAnnotationControls
        resourceId={resource.id}
        mode={mode}
        items={items}
        tracks={tracks}
        regions={regions}
        label={label}
        duration={duration}
        currentTime={currentTime}
        readOnly={readOnly}
        selectedTrackId={selectedTrackId}
        selectedTrack={selectedTrack}
        interpolation={interpolation}
        setSelectedTrackId={setSelectedTrackId}
        setInterpolation={setInterpolation}
        onChange={onChange}
      />
    </div>
  );
}
