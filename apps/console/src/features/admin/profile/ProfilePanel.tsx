/**
 * Size profile of the organisation (contract §4 M9).
 *
 * A five-person firm and a corporation should not see the same
 * administration. The profile chooses which areas the menu shows, whether
 * the works-council features exist, and how many people must hold the
 * critical roles. Choosing a profile does not switch rules on its own: it
 * proposes a policy change that is approved exactly like any other policy
 * (by a second administrator while four eyes are on). The "Required roles" tile shows the
 * minimums next to the people the IdP currently gives each role.
 *
 * The hints under each choice are read from the presets the server sends
 * (`options`), so they cannot contradict the shipped rules (UI-06). The only
 * administrator of a new installation may activate a one-administrator
 * profile once, recorded in the trail (ADR-0055, UI-07).
 */
import { classes } from "@papaia/kit";
import { type ReactNode, useState } from "react";
import { Link } from "react-router";

import { MINIMUM_ROLES, type MinimumRole, type Profile, type ProfileOption, SIZE_PROFILES, type SizeProfile } from "../../../api/contract02";
import { useFourEyesOn } from "../../../api/fourEyes";
import { useRead, useWrite } from "../../../api/queries";
import { Button } from "../../../components/Button";
import { Card } from "../../../components/Card";
import { Alert, Badge, ErrorState } from "../../../components/Feedback";
import { Checkbox, RadioGroup } from "../../../components/Form";
import { useToast } from "../../../components/Toasts";
import { type Translator, useI18n } from "../../../i18n";
import { QueryView } from "../shared/ui";
import { TableWrap } from "../../../components/TableWrap";

/** Roles whose holders fall short of the profile's minimum. */
export function shortRoles(profile: Pick<Profile, "role_minimums" | "role_counts">): string[] {
  return MINIMUM_ROLES.filter((role) => (profile.role_counts[role] ?? 0) < (profile.role_minimums[role] ?? 0));
}

/** The server's data for one choice, if it sent the options. */
export function optionFor(profile: Profile, size: SizeProfile, worksCouncil: boolean): ProfileOption | undefined {
  return profile.options?.find((o) => o.size_profile === size && o.works_council_present === worksCouncil);
}

/** Readable name of a preset; custom presets keep their own name. */
export function presetLabel(tr: Pick<Translator, "label">, name: string): string {
  return tr.label("adminArea.profile.presets", name);
}

/** Hint under a choice: who it is for, then the facts read from its preset. */
export function profileHint(tr: Pick<Translator, "t" | "label" | "list">, size: SizeProfile, option: ProfileOption | undefined): string {
  const parts = [tr.label("adminArea.profile.sizeHints", size)];
  if (option !== undefined) {
    parts.push(tr.t("adminArea.profile.facts.roles", { administrators: option.role_minimums.platform_admin ?? 0, emergencyStop: option.role_minimums.killswitch ?? 0 }));
    parts.push(tr.t("adminArea.profile.facts.tier", { tier: option.max_tier }));
    if (option.post_review) parts.push(tr.t("adminArea.profile.facts.postReview"));
    if (option.works_council_features) parts.push(tr.t("adminArea.profile.facts.worksCouncil"));
    parts.push(
      option.hidden_areas.length === 0
        ? tr.t("adminArea.profile.facts.allVisible")
        : tr.t("adminArea.profile.facts.hidden", { areas: tr.list(option.hidden_areas.map((a) => tr.label("adminArea.profile.areas", a))) }),
    );
  }
  return parts.join(" ");
}

/** The "Required roles" tile: minimum per role next to the current number of holders. */
export function RequiredRolesTile({ profile, preview }: { readonly profile: Profile; readonly preview?: ProfileOption | undefined }): ReactNode {
  const { t, label, number } = useI18n();
  const minimums: Readonly<Partial<Record<MinimumRole, number>>> = preview?.role_minimums ?? profile.role_minimums;
  const short = new Set(shortRoles({ role_minimums: minimums, role_counts: profile.role_counts }));
  const previewing = preview !== undefined && preview.preset_name !== profile.preset_name;
  return (
    <Card title={t("adminArea.profile.rolesTitle")} description={t("adminArea.profile.rolesIntro")} level={2}>
      {previewing ? (
        <p className="meta">
          {t("adminArea.profile.preview", { name: presetLabel({ label }, preview.preset_name), active: presetLabel({ label }, profile.preset_name) })}
        </p>
      ) : null}
      <TableWrap label={t("adminArea.profile.rolesTitle")}>
        <table className="table">
          <caption className={classes.srOnly}>{t("adminArea.profile.rolesTitle")}</caption>
          <thead>
            <tr>
              <th scope="col">{t("adminArea.profile.role")}</th>
              <th scope="col">{t("adminArea.profile.minimum")}</th>
              <th scope="col">{t("adminArea.profile.holders")}</th>
            </tr>
          </thead>
          <tbody>
            {MINIMUM_ROLES.map((role) => (
              <tr key={role}>
                <th scope="row">{label("adminArea.roles", role)}</th>
                <td>{number(minimums[role] ?? 0)}</td>
                <td>
                  <span className="row">
                    {number(profile.role_counts[role] ?? 0)}
                    {short.has(role) ? (
                      <Badge tone="danger" icon="triangle-alert">{t("adminArea.profile.short")}</Badge>
                    ) : (profile.role_counts[role] ?? 0) === 0 ? (
                      // Nobody holds the role: never "enough", even when the profile asks for none (F12).
                      <Badge tone="warning" icon="circle-alert">{t("adminArea.profile.nobody")}</Badge>
                    ) : (
                      <Badge tone="success" icon="check">{t("adminArea.profile.enough")}</Badge>
                    )}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </TableWrap>
    </Card>
  );
}

/** Installation setting that chooses the size profile (operations handbook). */
export const PRESET_SETTING = "PAPAIA_STUDIO_PRESET";

function SingleAdminNote({ profile, option }: { readonly profile: Profile; readonly option: ProfileOption | undefined }): ReactNode {
  const { t } = useI18n();
  const fourEyes = useFourEyesOn();
  // While four eyes are off the only administrator approves her own proposal: nothing to explain.
  if (!fourEyes || (profile.role_counts.platform_admin ?? 0) !== 1) return null;
  let text: string;
  if (profile.bootstrap_available !== true) text = t("adminArea.profile.singleAdmin.later");
  else if (option?.bootstrap_allowed === true) text = t("adminArea.profile.singleAdmin.bootstrap");
  else text = t("adminArea.profile.singleAdmin.needsTwo", { setting: PRESET_SETTING });
  return (
    <Alert tone="info" title={t("adminArea.profile.singleAdmin.title")}>
      <p>{text}</p>
    </Alert>
  );
}

function ProfileForm({ profile, size, setSize, worksCouncil, setWorksCouncil }: {
  readonly profile: Profile;
  readonly size: SizeProfile;
  readonly setSize: (size: SizeProfile) => void;
  readonly worksCouncil: boolean;
  readonly setWorksCouncil: (on: boolean) => void;
}): ReactNode {
  const tr = useI18n();
  const { t, label } = tr;
  const toast = useToast();
  const [activateNow, setActivateNow] = useState(false);
  const option = optionFor(profile, size, worksCouncil);
  const canBootstrap = option?.bootstrap_allowed === true;
  const bootstrap = canBootstrap && activateNow;
  const save = useWrite("setAdminProfile", {
    onSuccess: () => { toast.show(t(bootstrap ? "adminArea.profile.activated" : "adminArea.profile.proposed"), "success"); },
  });
  const unchanged = size === profile.size_profile && worksCouncil === profile.works_council_present && (option === undefined || option.preset_name === profile.preset_name);
  return (
    <form
      className="stack"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate([{ size_profile: size, works_council_present: worksCouncil, ...(bootstrap ? { activate_now: true } : {}) }]);
      }}
    >
      {profile.size_profile === null ? (
        <Alert tone="info">
          <p>{t("adminArea.profile.notChosen")}</p>
        </Alert>
      ) : null}
      {profile.pending_policy_id === null ? null : (
        <Alert tone="warning">
          <p>
            {t("adminArea.profile.pending")} <Link to="/admin/policies">{t("adminArea.profile.pendingLink")}</Link>
          </p>
        </Alert>
      )}
      <RadioGroup
        label={t("adminArea.profile.size")}
        value={size}
        onChange={(v) => { if ((SIZE_PROFILES as readonly string[]).includes(v)) setSize(v as SizeProfile); }}
        options={SIZE_PROFILES.map((p) => ({ value: p, label: label("adminArea.profile.sizes", p), description: profileHint(tr, p, optionFor(profile, p, worksCouncil)) }))}
      />
      <Checkbox label={t("adminArea.profile.worksCouncil")} description={t("adminArea.profile.worksCouncilHint")} checked={worksCouncil} onChange={setWorksCouncil} />
      {worksCouncil && option !== undefined && !option.works_council_features ? (
        <Alert tone="warning">
          <p>{t("adminArea.profile.noWorksCouncilFeatures")}</p>
        </Alert>
      ) : null}
      <p className="meta">
        {t("adminArea.profile.preset", { name: presetLabel(tr, profile.preset_name) })}
        {profile.hidden_areas.length === 0 ? null : <> · {t("adminArea.profile.hidden", { areas: profile.hidden_areas.map((a) => label("adminArea.profile.areas", a)).join(", ") })}</>}
      </p>
      <SingleAdminNote profile={profile} option={option} />
      {canBootstrap ? (
        <Checkbox label={t("adminArea.profile.singleAdmin.activateNow")} description={t("adminArea.profile.singleAdmin.activateNowHint")} checked={activateNow} onChange={setActivateNow} />
      ) : null}
      {bootstrap ? null : <p className="meta">{t("adminArea.profile.fourEyes")}</p>}
      {save.isError ? <ErrorState error={save.error} triggered /> : null}
      <div className="btn-row">
        <Button type="submit" variant="primary" icon={bootstrap ? "check" : "send"} busy={save.isPending} disabled={unchanged}>
          {t(bootstrap ? "adminArea.profile.activate" : "adminArea.profile.propose")}
        </Button>
      </div>
    </form>
  );
}

function ProfileEditor({ profile }: { readonly profile: Profile }): ReactNode {
  const [size, setSize] = useState<SizeProfile>(profile.size_profile ?? "professional");
  const [worksCouncil, setWorksCouncil] = useState(profile.works_council_present);
  return (
    <div className="stack-lg">
      <ProfileForm profile={profile} size={size} setSize={setSize} worksCouncil={worksCouncil} setWorksCouncil={setWorksCouncil} />
      <RequiredRolesTile profile={profile} preview={optionFor(profile, size, worksCouncil)} />
    </div>
  );
}

export function ProfilePanel(): ReactNode {
  const { t } = useI18n();
  const profile = useRead("adminProfile", []);
  return (
    <div className="stack">
      <h2>{t("adminArea.profile.title")}</h2>
      <p className="meta">{t("adminArea.profile.intro")}</p>
      <QueryView query={profile}>
        {(p) => (
          <ProfileEditor key={`${p.size_profile ?? ""}-${String(p.works_council_present)}-${p.preset_name}`} profile={p} />
        )}
      </QueryView>
    </div>
  );
}
