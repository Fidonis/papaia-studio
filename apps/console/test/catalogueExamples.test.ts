/**
 * Examples, addresses and setting names that interface texts show verbatim
 * are passed in as placeholder values, so the catalogues carry no markup,
 * file names or identifiers (glossary word check, stage W5). The shown
 * wording stays complete in both languages.
 */
import { describe, expect, it } from "vitest";

import { ENROL_ADDRESS } from "../src/features/admin/kiosk/KioskDevicesPage";
import { SCOPE_PATTERN_EXAMPLE } from "../src/features/admin/killswitch/KillSwitchesPage";
import { PRESET_SETTING } from "../src/features/admin/profile/ProfilePanel";
import { HOST_EXAMPLES } from "../src/features/admin/settings/SettingsPage";
import { ENROLMENT_CODE, ENROLMENT_CODE_EXAMPLE } from "../src/features/kiosk/KioskPages";
import { buildAssistantPrompt, type PromptTexts, RULES_FALLBACK } from "../src/features/upload/prompt";
import { createTranslator, LOCALES } from "../src/i18n";

describe("examples shown in interface texts", () => {
  const en = createTranslator("en");
  const de = createTranslator("de");

  it("shows the allowed-domain examples", () => {
    expect(en.t("adminArea.settings.hostsHint", HOST_EXAMPLES)).toBe("One per line, for example intranet.example.org or *.example.org.");
    expect(de.t("adminArea.settings.hostsHint", HOST_EXAMPLES)).toBe("Eine pro Zeile, z. B. intranet.example.org oder *.example.org.");
  });

  it("shows the permission pattern in the emergency stop target hint", () => {
    expect(en.t("adminArea.kill.targetHint.scope", { example: SCOPE_PATTERN_EXAMPLE })).toBe("Permission or pattern, for example tool:crm.*");
    expect(de.t("adminArea.kill.targetHint.scope", { example: SCOPE_PATTERN_EXAMPLE })).toBe("Berechtigung oder Muster, z. B. tool:crm.*");
  });

  it("shows the enrolment address and a code of the issued form", () => {
    expect(ENROLMENT_CODE.test(ENROLMENT_CODE_EXAMPLE)).toBe(true);
    expect(en.t("kiosk.codeInvalid", { example: ENROLMENT_CODE_EXAMPLE })).toBe("The code has the form ABCD-1234.");
    expect(de.t("kiosk.codeHint", { example: ENROLMENT_CODE_EXAMPLE })).toBe("Zwei Gruppen aus je vier Zeichen, zum Beispiel ABCD-1234.");
    expect(en.t("adminArea.kiosk.enrolIntro", { address: ENROL_ADDRESS })).toBe(
      "The code is valid for ten minutes and shown only once. Enter it on the device at /kiosk/enrol.",
    );
    expect(de.t("adminArea.kiosk.formIntro", { address: ENROL_ADDRESS })).toContain("am Gerät unter /kiosk/enrol ein.");
  });

  it("names the installation setting of the size profile", () => {
    expect(en.t("adminArea.profile.singleAdmin.needsTwo", { setting: PRESET_SETTING })).toContain("(setting PAPAIA_STUDIO_PRESET).");
    expect(de.t("adminArea.profile.singleAdmin.needsTwo", { setting: PRESET_SETTING })).toContain("(Einstellung PAPAIA_STUDIO_PRESET).");
  });

  it.each(LOCALES)("keeps the built-in build rules for the chat assistant in %s", (locale) => {
    const texts: PromptTexts = { intro: "I", problem: "P", howTo: "H", hosts: "A", rules: "R", rulesFallback: RULES_FALLBACK[locale], closing: "C" };
    const prompt = buildAssistantPrompt([], null, texts);
    for (const name of ["studio.data.view", "studio.data.call", "studio.store", "document.createElement", "<script type=\"module\""]) {
      expect(prompt, name).toContain(name);
    }
  });
});
