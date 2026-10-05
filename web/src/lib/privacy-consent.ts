export const CONSENT_STORAGE_KEY = "laninglab-privacy-v1";
export const CONSENT_CHANGED_EVENT = "laninglab:privacy-consent-changed";
export const OPEN_CONSENT_EVENT = "laninglab:open-privacy-settings";

export type PrivacyConsent = {
  version: 1;
  performance: boolean;
  decidedAt: string;
};

export function readPrivacyConsent(): PrivacyConsent | null {
  if (typeof window === "undefined") return null;
  try {
    const parsed = JSON.parse(
      window.localStorage.getItem(CONSENT_STORAGE_KEY) ?? "null"
    ) as Partial<PrivacyConsent> | null;
    if (
      parsed?.version !== 1 ||
      typeof parsed.performance !== "boolean" ||
      typeof parsed.decidedAt !== "string"
    ) {
      return null;
    }
    return parsed as PrivacyConsent;
  } catch {
    return null;
  }
}

export function savePrivacyConsent(performance: boolean): PrivacyConsent {
  const consent: PrivacyConsent = {
    version: 1,
    performance,
    decidedAt: new Date().toISOString(),
  };
  window.localStorage.setItem(CONSENT_STORAGE_KEY, JSON.stringify(consent));
  window.dispatchEvent(
    new CustomEvent(CONSENT_CHANGED_EVENT, { detail: consent })
  );
  return consent;
}
