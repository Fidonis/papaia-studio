/**
 * English texts of release 0.2, merged into the shared catalog by `extend`
 * (keys never overwrite existing ones). Feature areas keep their own catalog
 * files (contract §0.3); this module only assembles them and holds the few
 * cross-cutting additions to existing namespaces (status labels, error codes,
 * data sheet, runner).
 */
import { adminArea02En } from "../features/admin/i18n/release02.en";
import { manifestFormEn } from "../features/builder/manifest/i18n/en";
import { handoverEn } from "../features/handover/i18n/en";
import { deputiesEn } from "../features/deputies/i18n/en";
import { processesEn } from "../features/processes/i18n/en";
import { sharingEn } from "../features/myapps/i18n/en";
import { securitySheetEn } from "../features/security/i18n/en";
import { inboxEn } from "../features/inbox/i18n/en";
import { kioskEn } from "../features/kiosk/i18n/en";
import { deviceEn } from "../features/runner/i18n/en";
import { myDataEn } from "../features/mydata/i18n/en";
import { uploadEn } from "../features/upload/i18n/en";
import { worksCouncil02En } from "../features/workscouncil/i18n/en";

export const release02En = {
  upload: uploadEn,
  manifestForm: manifestFormEn,
  deputies: deputiesEn,
  processes: processesEn,
  handover: handoverEn,
  sharing: sharingEn,
  securitySheet: securitySheetEn,
  inbox: inboxEn,
  kiosk: kioskEn,
  device: deviceEn,
  myData: myDataEn,
  worksCouncil: worksCouncil02En.worksCouncil,
  adminArea: adminArea02En,
  status: {
    private: "Private",
    testgroup: "Test group",
    post_review_pending: "Review pending",
    self_approved: "Approved by the author",
    no_approval_needed: "No approval needed",
    rejected: "Not approved",
    preview: "Preview",
  },
  runner: {
    status: {
      private: "Private",
      testgroup: "Test group",
      post_review_pending: "Review pending",
      reviewed: "Reviewed",
      self_approved: "Approved by the author",
      no_approval_needed: "No approval needed",
      rejected: "Not approved",
      preview: "Preview",
      withVersion: "{status} · Version {version}",
    },
    access: {
      speech: "May record speech and have it turned into text (microphone, only after you press “Speak”)",
      media: "Asks you for photos (taken in a platform dialog, without location data)",
      offline: "May keep new entries on this device while there is no connection",
    },
    dataAccess: {
      platformIdentity: "Part of the data is read with the platform's rights, not your own. You see only what the view releases for your groups.",
    },
  },
  browse: {
    statusMeaning: {
      private: "Private: the app runs, but only for the person who built it. Released without anyone else reviewing it.",
      testgroup: "Test group: the app runs for a small, named test group. A review is still pending.",
      post_review_pending: "Review pending: the app is already usable and is reviewed afterwards within the agreed period.",
      self_approved: "Approved by the author: the person who built this version also approved it.",
      no_approval_needed: "No approval needed: nobody had to approve this version, and nobody reviewed it.",
      rejected: "Not approved: a review rejected this version. The app is frozen.",
      preview: "Preview: a draft with sample data, not a released version.",
    },
  },
  catalog: {
    platformIdentity: "Runs with platform rights",
  },
  dataSheet: {
    identity: {
      title: "Whose rights apply",
      person: "The rights of the signed-in person, all the way to the source system.",
      platform: "Read with platform rights: {sources}. There only groups, parameters and the minimum group size limit what a person sees.",
    },
  },
  myApps: {
    ...worksCouncil02En.myApps,
    auditRelevant: {
      title: "Assess every change",
      intro: "For audits (for example IFS, ISO 9001) every change of this app must be reviewed, even text-only changes.",
      on: "Audit-relevant",
      off: "Not audit-relevant",
      short: "Audit-relevant",
      forcedBadge: "Set by administration",
      manifestHint: "Owners set this in the editor in the manifest of the app, so the setting is versioned with the app.",
      edit: "Change in the editor",
      force: "Enforce by administration",
      forceHint: "When enforced, the review duty applies regardless of the app. While the four-eyes principle is on, lifting it needs a different person from the one who set it.",
      forceTitle: "Make the assessment mandatory",
      forceIntro: "From now on every new version of this app needs a review.",
      liftTitle: "Lift the mandatory assessment",
      liftIntro: "While the four-eyes principle is on, a different person from the one who set the review duty must confirm this. The app's own setting stays.",
      confirm: "Confirm",
      saved: "Saved.",
      line: "Audit-relevant: every change of this app is reviewed.",
      forcedLine: "Audit-relevant (set by administration): every change of this app is reviewed.",
    },
  },
  audit: {
    eventGroups: { worksCouncil: "Works council", kiosk: "Kiosk devices" },
    events: {
      app: { audit_relevant_changed: "Review duty for every change changed" },
      draft: { imported: "Files imported" },
      release: { post_review_reverted: "Withdrawn after review" },
      review: { escalated: "Review escalated" },
      deputy: { added: "Deputy recorded", removed: "Deputy removed" },
      profile: { proposed: "Size profile proposed", bootstrap_activated: "Size profile activated by the only platform administrator" },
      catalog: {
        creation_proposed: "New integration proposed",
        creation_approved: "New integration confirmed",
        creation_rejected: "New integration rejected",
        seed_applied: "Starter catalog applied",
      },
      principal: { access_revoked: "All sessions ended" },
      me: { settings_changed: "Setting changed in “My area”", data_erased: "Data deleted in “My area”" },
      subject: { self_requested: "Request through “My data”", rectified: "Correction done" },
      wc: {
        item_published: "Presented to the works council",
        objection_raised: "Objection raised",
        objection_withdrawn: "Objection withdrawn",
        agreement_recorded: "Agreement recorded",
        deemed_consent: "Consent by expiry of the period",
        digest_settings_changed: "Mail reminder settings changed",
        digest_sent: "Mail reminder sent",
      },
      branding: { changed: "Appearance changed" },
      build_request: {
        created: "Build right requested",
        closed: "Build request closed",
      },
      integration_request: {
        created: "Enabling of an integration for apps requested",
      },
      flow_enable_request: {
        created: "Enabling of a workflow requested",
        declined: "Enabling request declined",
        fulfilled: "Workflow enabled for apps",
      },
      data_handover: {
        received: "Handover from Data received",
        checked: "Handover from Data confirmed by Data",
        refused: "Handover from Data refused by Data",
        drafted: "Draft created from a Data handover",
      },
      kiosk: {
        device_created: "Kiosk device created",
        device_changed: "Kiosk device changed",
        enrolment_code_issued: "Enrolment code created",
        device_enrolled: "Kiosk device enrolled",
        device_revoked: "Kiosk device revoked",
      },
    },
  },
  newApp: {
    knowledge: {
      title: "Where data for this purpose lives",
      intro: "Hints from your organisation's knowledge, filtered by your roles.",
      connected: "Connected",
      connectorText: "Usable through the integration {integration}. Request these permissions in the app:",
      scopes: "Suggested permissions",
      notConnected: "Not connected",
      notConnectedText: "This system is not connected for you. Ask the platform administrators.",
      reference: "Reference",
      referenceText: "A document collection to read, not a data source for apps.",
    },
    sameName: "You already have an app named “{name}”. Open it and upload into its draft instead of creating a second app.",
    openExisting: "Open “{name}”",
  },
  builder: {
    rules: {
      title: "Build rules",
      intro: "The platform's rules to paste into a chat assistant: data only through the SDK, no network calls, only vetted libraries.",
      copy: "Copy for chat assistant",
      copied: "Copied.",
      pack: "Rules",
      libraries: "Vetted libraries",
      library: "Library",
      version: "Version",
      license: "Licence",
      purpose: "Used for",
    },
  },
  inventory: {
    auditRelevant: "Audit-relevant",
  },
  errors: {
    codes: {
      "STUDIO-HANDOVER-001": "The handover from Data could not be read. Nothing was saved.",
      "STUDIO-DATA-001": "Data cannot be reached right now. No values are shown.",
      "STUDIO-DATA-003": "Data returns no values for this metric that you may see.",
      "STUDIO-BUILD-001": "You may not build apps in Studio yet. Nothing was saved.",
      corrections_open_limit: "Please wait for an answer to your open corrections. More than ten at the same time are not possible.",
      handover_not_checked: "Data has not confirmed this analysis for you yet.",
      handover_bindings_changed: "The draft must bind exactly the metrics of the handover. Nothing was saved.",
      pending_creation: "This entry is still waiting for approval and cannot be used until then.",
      secret_ref_forbidden: "This entry may not use that secret. Only the secret references operations has set up for Studio are allowed.",
      token_endpoint_not_allowed: "This sign-in address is not on the list operations has approved.",
      import_too_large: "The archive is too large (at most 10 MiB compressed and 25 MiB uncompressed).",
      import_too_many_files: "The archive contains more files than allowed.",
      import_compression_ratio: "A file in the archive is unusually highly compressed and was therefore refused.",
      import_path_invalid: "The archive contains a path that is not allowed (absolute path, “..”, link or encrypted entry).",
      import_duplicate_path: "Two files have the same name when upper and lower case are not distinguished.",
      works_council_pending: "The works council's period is still running. The version goes live automatically afterwards.",
      works_council_objection: "The works council has objected. The version stays on hold until it withdraws the objection or records an agreement.",
      objection_period_over: "The objection period has ended.",
      deputy_period_invalid: "The deputy period is longer than your organisation allows.",
      deputy_unknown: "This person was not found. Choose someone from the list.",
      deputy_not_qualified: "This person does not hold every chosen role and cannot act as your deputy for it.",
      data_source_dsn_invalid: "The connection details are not valid.",
      view_sql_forbidden_construct: "The query contains a command that is not allowed. Exactly one reading query (SELECT or WITH) is allowed.",
      view_class_exceeds_service_max: "A view with platform rights may have at most the data class your policy allows for it.",
      branding_text_too_long: "The text is too long. The name may have at most 40 characters, the tagline at most 60.",
      branding_accent_invalid: "The accent colour must be a six-digit hex value, for example #1b5e8c.",
      branding_accent_contrast: "Neither white nor black text reaches a contrast of 4.5 : 1 on this colour. Choose a lighter or darker shade.",
      branding_logo_empty: "The file is empty.",
      branding_logo_too_large: "The logo is larger than allowed (at most half a megabyte).",
      branding_logo_type: "Only PNG, JPEG, WebP and SVG images can be used as a logo.",
      branding_logo_unsafe: "The SVG file contains scripts, embedded content or event attributes and cannot be used.",
      branding_version_conflict: "Someone else has changed the appearance in the meantime. Reload the page and try again.",
    },
  },
};
