import { useEffect, useRef, useState } from "react";

/**
 * Theme and density, in a menu on the top bar.
 *
 * They sat at the foot of the navigation rail until 2026-11-28, as two
 * buttons that cycled through values without showing what the others were.
 * The review moved them: preferences are not places to go, so they do not
 * belong in the list of places — and below 900px the rail hides its foot,
 * so on a phone they could not be reached at all. Radios, because every
 * choice is visible and the current one is marked.
 */
export interface Choice<T extends string> {
  value: T;
  set: (value: T) => void;
  options: [T, string][];
}

export function DisplayMenu({
  theme,
  density,
}: {
  theme: Choice<"system" | "light" | "dark">;
  density: Choice<"comfortable" | "compact">;
}) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const onPointer = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        button.current?.focus();
      }
    };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div className="display" ref={root}>
      <button
        ref={button}
        type="button"
        className="display__button"
        aria-expanded={open}
        aria-controls="display-menu"
        onClick={() => setOpen((v) => !v)}
      >
        Display
      </button>
      {open && (
        <div className="display__menu" id="display-menu" role="group" aria-label="Display">
          <Radios legend="Theme" name="theme" choice={theme} />
          <Radios legend="Density" name="density" choice={density} />
        </div>
      )}
    </div>
  );
}

function Radios<T extends string>({
  legend,
  name,
  choice,
}: {
  legend: string;
  name: string;
  choice: Choice<T>;
}) {
  return (
    <fieldset className="display__set">
      <legend>{legend}</legend>
      {choice.options.map(([value, label]) => (
        <label key={value} className="display__option">
          <input
            type="radio"
            name={name}
            value={value}
            checked={choice.value === value}
            onChange={() => choice.set(value)}
          />
          {label}
        </label>
      ))}
    </fieldset>
  );
}
