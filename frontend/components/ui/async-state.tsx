import { AlertCircle, LoaderCircle, SearchX } from "lucide-react";

export function LoadingState({ label = "Loading project data…" }: { label?: string }) {
  return (
    <div
      role="status"
      className="flex min-h-40 flex-col items-center justify-center gap-3 text-sm text-slate-500"
    >
      <LoaderCircle aria-hidden className="h-5 w-5 animate-spin text-emerald-700" />
      <span>{label}</span>
    </div>
  );
}

export function ErrorState({
  message,
  onRetry,
}: {
  message: string;
  onRetry?: () => void;
}) {
  return (
    <div
      role="alert"
      className="flex min-h-40 flex-col items-center justify-center gap-3 rounded-xl border border-rose-200 bg-rose-50 px-5 text-center"
    >
      <AlertCircle aria-hidden className="h-5 w-5 text-rose-700" />
      <p className="max-w-xl text-sm text-rose-800">{message}</p>
      {onRetry ? (
        <button
          className="rounded-lg border border-rose-300 bg-white px-3 py-1.5 text-sm font-medium text-rose-800 hover:bg-rose-100"
          onClick={onRetry}
          type="button"
        >
          Try again
        </button>
      ) : null}
    </div>
  );
}

export function EmptyState({
  title = "No data available",
  description = "The API does not currently provide data for this view.",
}: {
  title?: string;
  description?: string;
}) {
  return (
    <div className="flex min-h-40 flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-slate-300 bg-slate-50 p-6 text-center">
      <SearchX aria-hidden className="h-5 w-5 text-slate-400" />
      <p className="text-sm font-semibold text-slate-700">{title}</p>
      <p className="max-w-md text-sm text-slate-500">{description}</p>
    </div>
  );
}
