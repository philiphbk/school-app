// Render's private-service hostport has no scheme ("gisl-api:10000"), while
// local development uses a full URL. Accept both.
export function apiBaseUrl(): string | undefined {
  const value = process.env.GISL_API_URL?.trim();
  if (!value) return undefined;
  return /^https?:\/\//.test(value) ? value : `http://${value}`;
}
