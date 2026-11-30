export function wardIdentifier(
  properties: Record<string, unknown> | null | undefined,
): string | null {
  for (const key of ["ward_id", "@id", "id"]) {
    const value = properties?.[key];
    if (typeof value === "string" && value.length > 0) return value;
  }
  return null;
}

export function wardDisplayName(
  properties: Record<string, unknown> | null | undefined,
): string | null {
  for (const key of ["ward_name", "name"]) {
    const value = properties?.[key];
    if (typeof value === "string" && value.length > 0) return value;
  }
  return null;
}
