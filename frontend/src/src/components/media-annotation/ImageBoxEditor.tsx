import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import { Layer, Rect, Stage, Text } from "react-konva";
import type { ImageBoxAnnotation } from "@/api/annotations";
import { Button } from "@/components/ui/button";
import { normalizeDrawing } from "./geometry";
import type { BoxDrawing, Resource } from "./types";

export function ImageBoxEditor({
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
