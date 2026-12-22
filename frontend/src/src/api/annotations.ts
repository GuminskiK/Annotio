export type AnnotationBox = {
  x: number;
  y: number;
  width: number;
  height: number;
};

export type VideoKeyframe = {
  time_seconds: number;
  box: AnnotationBox;
};

type AnnotationItemBase = {
  id: string;
  resource_id: string;
  label: string;
};

export type ImageBoxAnnotation = AnnotationItemBase & {
  kind: "image_box";
  box: AnnotationBox;
};

export type AudioRegionAnnotation = AnnotationItemBase & {
  kind: "audio_region";
  start_seconds: number;
  end_seconds: number;
  text?: string;
};

export type VideoRegionAnnotation = AnnotationItemBase & {
  kind: "video_region";
  start_seconds: number;
  end_seconds: number;
  text?: string;
};

export type VideoTrackAnnotation = AnnotationItemBase & {
  kind: "video_track";
  interpolation: "hold" | "linear";
  end_seconds: number;
  keyframes: VideoKeyframe[];
};

export type MediaAnnotation =
  | ImageBoxAnnotation
  | AudioRegionAnnotation
  | VideoRegionAnnotation
  | VideoTrackAnnotation;

export type MediaAnnotationDocument = {
  version: 1;
  items: MediaAnnotation[];
};

export const emptyAnnotationDocument: MediaAnnotationDocument = {
  version: 1,
  items: [],
};

export function isAnnotationAnswer(type: string): boolean {
  return type === "annotation" || type === "box_annotation" || type === "range_annotation";
}
