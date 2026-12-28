/** The checks an app can switch on, by the name the screens use (ADR-0103). */
import type { DocumentCheckKind } from "../types.js";
import { checkDangerousGoods } from "./dangerous-goods.js";
import type { CheckInput, CheckResult } from "./engine.js";
import { checkHazardousWaste } from "./hazardous-waste.js";

export const CHECKS: Readonly<Record<DocumentCheckKind, (input: CheckInput) => CheckResult>> = {
  dangerous_goods: checkDangerousGoods,
  hazardous_waste: checkHazardousWaste,
};
