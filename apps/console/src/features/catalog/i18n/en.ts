import type { Widen } from "../../../i18n";
import type { catalogKindDe } from "./de";

/** English texts of the catalog's app kinds (`catalogKind.*`). */
export const catalogKindEn: Widen<typeof catalogKindDe> = {
  display: "Show only",
  displayMeaning: "This app only shows data. It cannot save, send or download anything and suits a screen on the wall.",
  voice: "By voice",
  voiceMeaning: "This app can be operated by voice or typed commands. It records only at the press of a button; recordings are not stored.",
};
