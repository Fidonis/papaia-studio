/**
 * "On the phone" (`spec.home_screen`, ADR-0105): name, symbol and colour of the
 * app on a home screen. Symbols and colours are fixed lists; the pictures are
 * the ones the gateway draws for the home screen, so what the author sees is
 * what people get.
 */
import { classes } from "@papaia/kit";
import { type ReactNode, useId, useState } from "react";

import { useConfig } from "../../../api/context";
import { FormSection, TextField } from "../../../components/Form";
import { useI18n } from "../../../i18n";
import { homeScreenIconUrl } from "../../runner/homeScreen";
import { At, GovNote } from "./controls";
import { text, useForm } from "./model";
import { schemaEnum } from "./schema";
import { maxLength } from "./sections";
import type { Path } from "./yamlDoc";
import "../../runner/homeScreen.css";

const HOME: Path = ["spec", "home_screen"];
const at = (key: string): Path => [...HOME, key];

/** The defaults of the schema (`HomeScreenSpec`). */
export const DEFAULT_ICON = "layout-grid";
export const DEFAULT_COLOR = "navy";

/** The chosen value while the list has it, else the default (a wrong value is reported by the check). */
function known(value: string, list: readonly string[], fallback: string): string {
  return list.includes(value) ? value : fallback;
}

/** Name, symbol and colour as the manifest `data` sets them, with the defaults. */
export function homeScreenOf(data: unknown, appName: string): { readonly name: string; readonly icon: string; readonly color: string } {
  return {
    name: text(data, at("name")) || appName,
    icon: known(text(data, at("icon")), schemaEnum("HomeScreenIcon"), DEFAULT_ICON),
    color: known(text(data, at("color")), schemaEnum("HomeScreenColor"), DEFAULT_COLOR),
  };
}

interface ChoiceProps {
  readonly label: string;
  readonly options: readonly { readonly value: string; readonly label: string; readonly src: string }[];
  readonly value: string;
  readonly disabled: boolean;
  readonly onChange: (value: string) => void;
}

function PictureChoice({ label, options, value, disabled, onChange }: ChoiceProps): ReactNode {
  const id = useId();
  return (
    <fieldset className="field" disabled={disabled}>
      <legend className="field__label">{label}</legend>
      <div className="home-screen-choice">
        {options.map((o) => (
          <label key={o.value} className="home-screen-choice__item" title={o.label}>
            <input
              type="radio"
              name={id}
              value={o.value}
              checked={o.value === value}
              onChange={() => {
                onChange(o.value);
              }}
            />
            <img src={o.src} alt="" width={32} height={32} loading="lazy" />
            <span className={classes.srOnly}>{o.label}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

export function HomeScreenSection(): ReactNode {
  const { data, edit, issue, readOnly } = useForm();
  const tr = useI18n();
  const { t } = tr;
  const { gatewayBase } = useConfig();
  // While somebody types, a space at the end may be followed by a word; the manifest gets the name without it.
  const [typed, setTyped] = useState<string | undefined>();
  const look = homeScreenOf(data, text(data, ["metadata", "name"]));
  const icon = (name: string, color: string): string => homeScreenIconUrl(gatewayBase, name, color, 192);
  const set = (key: "name" | "icon" | "color", value: string): void => {
    edit((e) => {
      e.set(at(key), value === "" ? undefined : value);
    });
  };
  return (
    <FormSection title={t("manifestForm.section.homeScreen")} description={t("manifestForm.section.homeScreenIntro")}>
      <figure className="home-screen__look">
        <img className="home-screen__icon" src={icon(look.icon, look.color)} alt="" width={64} height={64} />
        <figcaption>
          <span className={classes.srOnly}>{t("manifestForm.homeScreen.previewLabel")}: </span>
          <span className="home-screen__name">{look.name}</span>
        </figcaption>
      </figure>
      <At path={at("name")}>
        <TextField
          label={t("manifestForm.homeScreen.name")}
          hint={t("manifestForm.homeScreen.nameHint")}
          value={typed ?? text(data, at("name"))}
          readOnly={readOnly}
          maxLength={maxLength("HomeScreenSpec", "name")}
          error={issue(at("name"))}
          onChange={(v) => {
            setTyped(v);
            set("name", v.trim());
          }}
          onBlur={() => {
            setTyped(undefined);
          }}
        />
      </At>
      <At path={at("icon")}>
        <PictureChoice
          label={t("manifestForm.homeScreen.icon")}
          value={look.icon}
          disabled={readOnly}
          options={schemaEnum("HomeScreenIcon").map((name) => ({ value: name, label: tr.label("manifestForm.homeScreen.icons", name), src: icon(name, look.color) }))}
          onChange={(v) => {
            set("icon", v);
          }}
        />
      </At>
      <At path={at("color")}>
        <PictureChoice
          label={t("manifestForm.homeScreen.color")}
          value={look.color}
          disabled={readOnly}
          options={schemaEnum("HomeScreenColor").map((name) => ({ value: name, label: tr.label("manifestForm.homeScreen.colors", name), src: icon(look.icon, name) }))}
          onChange={(v) => {
            set("color", v);
          }}
        />
      </At>
      <GovNote>{t("manifestForm.homeScreen.applies")}</GovNote>
    </FormSection>
  );
}
