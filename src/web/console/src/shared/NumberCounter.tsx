import { animate } from "motion/react";
import { useEffect, useRef, useState } from "react";

/** Number that animates from its previous value to the new one. */
export function NumberCounter({
  value, format, duration = 0.8,
}: { value: number | null | undefined; format: (v: number) => string; duration?: number }) {
  const [shown, setShown] = useState<number>(value ?? 0);
  const prev = useRef<number>(value ?? 0);
  useEffect(() => {
    if (value == null || Number.isNaN(value)) return;
    const from = prev.current;
    prev.current = value;
    if (from === value) {
      setShown(value);
      return;
    }
    const controls = animate(from, value, { duration, ease: [0.22, 1, 0.36, 1], onUpdate: (v) => setShown(v) });
    return () => controls.stop();
  }, [value, duration]);
  if (value == null || Number.isNaN(value)) return <span>n/a</span>;
  return <span style={{ fontVariantNumeric: "tabular-nums" }}>{format(shown)}</span>;
}
