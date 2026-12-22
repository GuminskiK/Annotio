import { useRef, type ComponentProps } from "react";
import { Button } from "@/components/ui/button";

type Props = Pick<ComponentProps<"input">, "accept" | "multiple" | "disabled" | "onChange"> & {
  ariaLabel?: string;
};

export function TaskFilePicker({ accept, multiple, disabled, onChange, ariaLabel }: Props) {
  const inputRef = useRef<HTMLInputElement>(null);

  return (
    <>
      <Button
        type="button"
        variant="outline"
        aria-label={ariaLabel}
        className="w-full justify-start border-input bg-transparent text-sm font-normal"
        disabled={disabled}
        onClick={() => inputRef.current?.click()}
      >
        {multiple ? "Choose files" : "Choose file"}
      </Button>
      <input
        ref={inputRef}
        type="file"
        className="hidden"
        accept={accept}
        multiple={multiple}
        disabled={disabled}
        onChange={onChange}
      />
    </>
  );
}
