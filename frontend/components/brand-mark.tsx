import { Network } from "lucide-react";

/** MARA logosu: degrade zemin üstünde ajan ağı simgesi. */
export function BrandMark({ className = "" }: { className?: string }) {
  return (
    <span
      aria-hidden
      className={`brand-gradient inline-flex size-9 items-center justify-center rounded-xl text-white shadow-md shadow-primary/30 ${className}`}
    >
      <Network className="size-5" strokeWidth={2.2} />
    </span>
  );
}
