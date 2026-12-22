import { ChevronDown } from "lucide-react";
import { Select } from "radix-ui";

type Props = {
  id?: string;
  "aria-label"?: string;
  value: string;
  onValueChange: (value: string) => void;
  options: { value: string; label: string }[];
  placeholder?: string;
  disabled?: boolean;
  required?: boolean;
};

const placeholderValue = "__task_wizard_placeholder__";

export function TaskWizardSelect({ id, "aria-label": ariaLabel, value, onValueChange, options, placeholder, disabled, required }: Props) {
  return (
    <Select.Root value={value} onValueChange={(next) => onValueChange(next === placeholderValue ? "" : next)} disabled={disabled} required={required}>
      <Select.Trigger
        id={id}
        aria-label={ariaLabel}
        className="flex h-9 w-full min-w-0 items-center justify-between gap-2 rounded-md border bg-background px-3 text-left text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-50 [&>span]:truncate"
      >
        <Select.Value placeholder={placeholder} />
        <Select.Icon><ChevronDown className="size-4 shrink-0" /></Select.Icon>
      </Select.Trigger>
      <Select.Portal>
        <Select.Content
          position="popper"
          sideOffset={4}
          className="z-50 flex max-h-[var(--radix-select-content-available-height)] w-[var(--radix-select-trigger-width)] max-w-[var(--radix-select-content-available-width)] flex-col overflow-hidden rounded-md border bg-popover text-popover-foreground shadow-md"
        >
          <Select.Viewport className="min-h-0 p-1">
            {placeholder && (
              <Select.Item value={placeholderValue} className="relative flex cursor-default select-none items-center rounded-sm px-2 py-1.5 text-sm outline-none data-[highlighted]:bg-accent data-[highlighted]:text-accent-foreground">
                <Select.ItemText>{placeholder}</Select.ItemText>
              </Select.Item>
            )}
            {options.map((option) => (
              <Select.Item key={option.value} value={option.value} className="relative flex cursor-default select-none items-center rounded-sm px-2 py-1.5 text-sm outline-none data-[highlighted]:bg-accent data-[highlighted]:text-accent-foreground [&>span]:truncate">
                <Select.ItemText>{option.label}</Select.ItemText>
              </Select.Item>
            ))}
          </Select.Viewport>
        </Select.Content>
      </Select.Portal>
    </Select.Root>
  );
}
