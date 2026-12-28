/**
 * Phrases of suggested voice commands. They follow the spoken language of the
 * app, which can differ from the language the author reads the builder in, so
 * they are not part of the message catalogues.
 */
import type { VoiceTexts } from "./model";

const TEXTS: Readonly<Record<"de" | "en", VoiceTexts>> = {
  de: { read: "{name} vorlesen", fill: "{name} eintragen", thisMonth: "Dieser Monat", last7Days: "Letzte sieben Tage" },
  en: { read: "read {name}", fill: "enter {name}", thisMonth: "This month", last7Days: "Last seven days" },
};

export function voiceTexts(language: "de" | "en"): VoiceTexts {
  return TEXTS[language];
}
