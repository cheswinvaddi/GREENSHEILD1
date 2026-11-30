export function formatNumber(
  value: number | null | undefined,
  maximumFractionDigits = 1,
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "Unavailable";
  }
  return new Intl.NumberFormat("en-IN", {
    maximumFractionDigits,
  }).format(value);
}

export function formatArea(value: number | null | undefined): string {
  const formatted = formatNumber(value, 2);
  return formatted === "Unavailable" ? formatted : `${formatted} km²`;
}

export function formatPercent(value: number | null | undefined): string {
  const formatted = formatNumber(value, 1);
  return formatted === "Unavailable" ? formatted : `${formatted}%`;
}

export function formatTemperature(value: number | null | undefined): string {
  const formatted = formatNumber(value, 1);
  return formatted === "Unavailable" ? formatted : `${formatted}°C`;
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "Unavailable";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Unavailable";
  return new Intl.DateTimeFormat("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  }).format(date);
}

export function titleCase(value: string): string {
  return value
    .replaceAll("_", " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}
