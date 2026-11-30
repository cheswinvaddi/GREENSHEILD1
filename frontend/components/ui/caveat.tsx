import { Info } from "lucide-react";

export function Caveat({
  title = "Scientific interpretation",
  children,
}: {
  title?: string;
  children: string;
}) {
  return (
    <aside className="flex gap-3 rounded-xl border border-sky-200 bg-sky-50/80 p-4 text-sm leading-6 text-sky-950">
      <Info aria-hidden className="mt-0.5 h-4 w-4 shrink-0 text-sky-700" />
      <div>
        <p className="font-semibold">{title}</p>
        <p className="mt-1 text-sky-900/90">{children}</p>
      </div>
    </aside>
  );
}
