import type { AnnotationBox, VideoTrackAnnotation } from "@/api/annotations";
import type { BoxDrawing } from "./types";

export function normalizeDrawing(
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

export function boxAtTime(track: VideoTrackAnnotation, time: number): AnnotationBox | null {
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
