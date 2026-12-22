import { useEffect, useMemo, useState } from "react";
import type {
  AudioRegionAnnotation, ImageBoxAnnotation, MediaAnnotation,
  MediaAnnotationDocument, VideoRegionAnnotation, VideoTrackAnnotation,
} from "@/api/annotations";
import type { TaskAnswerType, TaskContentType } from "@/api/tasks";
import { Button } from "@/components/ui/button";
import { AudioRegionEditor } from "./media-annotation/AudioRegionEditor";
import { ImageBoxEditor } from "./media-annotation/ImageBoxEditor";
import { VideoEditor } from "./media-annotation/VideoEditor";
import type { Resource } from "./media-annotation/types";

type MediaAnnotationEditorProps = {
  contentType: TaskContentType;
  answerType: TaskAnswerType;
  resources: Resource[];
  labels: string[];
  value: MediaAnnotationDocument | undefined;
  readOnly: boolean;
  onChange: (value: MediaAnnotationDocument) => void;
};

const emptyDocument: MediaAnnotationDocument = { version: 1, items: [] };

export default function MediaAnnotationEditor({
  contentType,
  answerType,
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
          mode={answerType === "box_annotation" ? "box" : answerType === "range_annotation" ? "range" : "both"}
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
