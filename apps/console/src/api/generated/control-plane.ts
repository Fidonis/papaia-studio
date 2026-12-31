/* eslint-disable */
/**
 * Control-plane API types, generated from services/control-plane/openapi.json
 * by apps/console/scripts/generate-api-types.mjs (openapi-typescript, pinned).
 *
 * Do not edit by hand. Regenerate with `npm run api:generate -w @papaia-studio/console`;
 * `npm run api:check` and the contract test fail when this file is stale.
 */

export interface paths {
    readonly "/api/v1/admin/access-simulations": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Simulate Access
         * @description Per-scope decisions with reason codes and rule traces, plus sink checks (trailed).
         */
        readonly post: operations["simulate_access_api_v1_admin_access_simulations_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/anomalies": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Anomalies
         * @description Anomaly events (volume spikes, unusual hours, denial bursts) and their responses.
         */
        readonly get: operations["anomalies_api_v1_admin_anomalies_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/branding": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Branding settings
         * @description What is set, what is shown, what waits for approval and the limits.
         */
        readonly get: operations["get_admin_branding_api_v1_admin_branding_get"];
        /**
         * Propose name, tagline and colour
         * @description Validated like the papaia manager; a custom colour must allow AA button text.
         */
        readonly put: operations["put_admin_branding_api_v1_admin_branding_put"];
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/branding/logo": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        /**
         * Propose a logo
         * @description The type is detected from the content; an unsafe SVG is refused.
         */
        readonly put: operations["put_logo_api_v1_admin_branding_logo_put"];
        readonly post?: never;
        /**
         * Propose removing the logo
         * @description After approval the console falls back to the product mark.
         */
        readonly delete: operations["delete_logo_api_v1_admin_branding_logo_delete"];
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/branding/pending-logo": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * The proposed logo
         * @description The logo that waits for approval, so administrators see what they approve.
         */
        readonly get: operations["get_pending_logo_api_v1_admin_branding_pending_logo_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/branding:reset": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Propose going back to the defaults
         * @description After approval name, tagline, colour and logo return to the product defaults.
         */
        readonly post: operations["reset_branding_api_v1_admin_branding_reset_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/dashboard": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Dashboard
         * @description Key figures: apps by tier and state, reviews, frozen/killed/inactive apps, events.
         */
        readonly get: operations["dashboard_api_v1_admin_dashboard_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/data-flows": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Data Flows
         * @description Register of information flows over all released apps (spec 7, ADR-0020).
         */
        readonly get: operations["data_flows_api_v1_admin_data_flows_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/group-simulations": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Simulate Group
         * @description What a member of these groups and roles may do in every live app, and why (no names).
         *
         *     The same evaluation as the person simulation, for a synthetic principal
         *     holding exactly these groups and roles and no qualification evidence. It
         *     reveals nobody's rights, so it is not trailed; the person mode is.
         */
        readonly post: operations["simulate_group_api_v1_admin_group_simulations_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/kiosk-devices": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * List Devices
         * @description All devices of the tenant.
         */
        readonly get: operations["list_devices_api_v1_admin_kiosk_devices_get"];
        readonly put?: never;
        /**
         * Create Device
         * @description Register a device.
         */
        readonly post: operations["create_device_api_v1_admin_kiosk_devices_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/kiosk-devices/app-choices": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * List App Choices
         * @description Names of the tenant's apps for the device form's app picker (UI-13).
         *
         *     Platform administrators register devices but are not inventory readers,
         *     so they get names and slugs only: no owners, data classes or reach.
         *     Archived apps are left out; apps without a release are marked.
         */
        readonly get: operations["list_app_choices_api_v1_admin_kiosk_devices_app_choices_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/kiosk-devices/{device_id}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        /**
         * Change Device
         * @description Change a device's settings; the person signed in on it must sign in again.
         *
         *     The gateway keeps the device settings of a kiosk session (allowed apps,
         *     export, idle time) for the whole session. Without an end, removing export
         *     or an app from a terminal would not apply to whoever is signed in until
         *     their session ran out (RT-13, third review round). The change therefore
         *     writes the same feed entry as a revocation (reason ``changed``), which
         *     ends the device's sessions within one gateway poll; the device itself
         *     stays enrolled.
         */
        readonly patch: operations["change_device_api_v1_admin_kiosk_devices__device_id__patch"];
        readonly trace?: never;
    };
    readonly "/api/v1/admin/kiosk-devices/{device_id}:enrolment-code": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Enrolment Code
         * @description A one-time enrolment code (ten minutes); a new code replaces the device secret.
         */
        readonly post: operations["enrolment_code_api_v1_admin_kiosk_devices__device_id__enrolment_code_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/kiosk-devices/{device_id}:revoke": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Revoke Device
         * @description Revoke a device; its kiosk sessions end within one gateway poll.
         */
        readonly post: operations["revoke_device_api_v1_admin_kiosk_devices__device_id__revoke_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/profile": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Get Profile
         * @description Current profile, preset and role staffing (platform administrators).
         */
        readonly get: operations["get_profile_api_v1_admin_profile_get"];
        /**
         * Put Profile
         * @description Choose a profile; proposes its preset when it differs (202), else 200.
         *
         *     With ``activate_now`` the only administrator activates the preset at once
         *     (200), allowed only for the first activation (ADR-0055); otherwise 409
         *     ``profile_bootstrap_not_allowed`` and nothing is stored.
         */
        readonly put: operations["put_profile_api_v1_admin_profile_put"];
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/rbac": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Rbac Overview
         * @description How IdP groups become roles, how qualification is spread, and who reaches each app.
         */
        readonly get: operations["rbac_overview_api_v1_admin_rbac_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/reviewer-capacity": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Reviewer Capacity
         * @description Open and overdue reviews, decision time and staffing per tier.
         */
        readonly get: operations["reviewer_capacity_api_v1_admin_reviewer_capacity_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/security-events": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Security Events
         * @description Events with filters (``kind`` may end in ``*`` for a prefix, e.g. ``anomaly.*``).
         */
        readonly get: operations["security_events_api_v1_admin_security_events_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/security-events/{event_id}:acknowledge": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Acknowledge Event
         * @description Mark an event as handled (platform administrators and the kill-switch role).
         */
        readonly post: operations["acknowledge_event_api_v1_admin_security_events__event_id__acknowledge_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/security-events:acknowledge": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Acknowledge Events
         * @description Mark several events as handled with one note; each is recorded on its own.
         */
        readonly post: operations["acknowledge_events_api_v1_admin_security_events_acknowledge_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/settings": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Get Settings
         * @description Tenant settings and the active preset.
         */
        readonly get: operations["get_settings_api_v1_admin_settings_get"];
        /**
         * Put Settings
         * @description Replace the tenant settings (trailed; same path as ``config/tenant-settings/default``).
         */
        readonly put: operations["put_settings_api_v1_admin_settings_put"];
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/settings/preset": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Select Preset
         * @description Propose a built-in preset; an administrator approves it under ``/policies``.
         */
        readonly post: operations["select_preset_api_v1_admin_settings_preset_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/setup": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Get Setup
         * @description Setup state for platform administrators.
         */
        readonly get: operations["get_setup_api_v1_admin_setup_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/users": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Users
         * @description Accounts from the principal cache (administrators, helpdesk, qualification admins).
         */
        readonly get: operations["users_api_v1_admin_users_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/users/{sub}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * User Detail
         * @description Account, qualification evidence and the apps the person can open (with label ceiling).
         */
        readonly get: operations["user_detail_api_v1_admin_users__sub__get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/users/{sub}/qualifications": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Grant Qualification
         * @description Record administrator evidence (same rules as the import: Q4 only via IdP groups).
         */
        readonly post: operations["grant_qualification_api_v1_admin_users__sub__qualifications_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/users/{sub}/qualifications/{evidence_id}:revoke": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Revoke Qualification
         * @description Revoke one evidence record (trailed; the person's level drops immediately).
         */
        readonly post: operations["revoke_qualification_api_v1_admin_users__sub__qualifications__evidence_id__revoke_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/admin/users/{sub}:revoke-access": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Revoke Access
         * @description End all sessions, CLI and builder grants of a person (platform administrators).
         */
        readonly post: operations["revoke_access_api_v1_admin_users__sub__revoke_access_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/app-catalog": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Catalogs and their apps
         * @description Every catalog source; a remote catalog that cannot be read is listed with its problem.
         */
        readonly get: operations["list_catalogs_api_v1_app_catalog_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/app-catalog/sources": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * State of the configured catalog sources
         * @description Platform administrators: trust, last good copy and last problem of every source.
         */
        readonly get: operations["source_statuses_api_v1_app_catalog_sources_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/app-catalog/sources/{key}:import": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Import a signed catalog file for a source (installations without a route out)
         * @description Verified with the source's keys exactly like a fetch; a refusal changes nothing.
         */
        readonly post: operations["import_source_api_v1_app_catalog_sources__key__import_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/app-catalog/sources/{key}:refresh": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Fetch a catalog source at the gateway's next run
         * @description Makes the source due now; nothing is shown before it verifies.
         */
        readonly post: operations["refresh_source_api_v1_app_catalog_sources__key__refresh_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/app-catalog/{catalog}/apps/{entry}:install": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Take an app over from a catalog as a new private draft
         * @description The pinned bundle becomes the first commit of a private app; every check runs on it.
         */
        readonly post: operations["install_api_v1_app_catalog__catalog__apps__entry__install_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/approval-rules": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Read Rules
         * @description The approval rules with their effect (administrators and compliance readers).
         */
        readonly get: operations["read_rules_api_v1_approval_rules_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/approval-rules/options": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Rule Options
         * @description Roles, groups, connections, data sources, targets and teams a rule can name.
         */
        readonly get: operations["rule_options_api_v1_approval_rules_options_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * List apps the caller owns or can see
         * @description Apps owned by the caller (default), the catalog the caller can open, or all apps.
         *
         *     ``view`` overrides ``mine``: the console's catalog lists every app the
         *     caller may open (same visibility rule as the gateway), never apps that
         *     are hidden from them.
         */
        readonly get: operations["list_apps_api_v1_apps_get"];
        readonly put?: never;
        /**
         * Create App
         * @description Create an app with an internal repository and a ``main`` draft.
         */
        readonly post: operations["create_app_api_v1_apps_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/catalog": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Apps the caller can open
         * @description Catalog cards with filters, by search rank and name (only apps the caller may open).
         */
        readonly get: operations["catalog_api_v1_apps_catalog_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/catalog/suggestion": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Did-you-mean suggestion for a catalog search
         * @description A corrected search for a query that found nothing (only words of visible apps).
         */
        readonly get: operations["catalog_suggestion_api_v1_apps_catalog_suggestion_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/facets": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Catalog filter values
         * @description Departments, teams, sources, purposes, classes and tiers of the apps the caller can open.
         */
        readonly get: operations["catalog_facets_api_v1_apps_facets_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/similar": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Apps with a similar purpose
         * @description Duplicate hint before building (only apps the caller may open are compared).
         */
        readonly get: operations["similar_api_v1_apps_similar_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Get App Endpoint
         * @description One app.
         */
        readonly get: operations["get_app_endpoint_api_v1_apps__app_id__get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        /**
         * Patch App
         * @description Update metadata that is not part of the manifest (emergency contact).
         */
        readonly patch: operations["patch_app_api_v1_apps__app_id__patch"];
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/accountable": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        /**
         * Put Accountable
         * @description Hand the app over to a person from the list (owner change, trailed); the deputy stays.
         */
        readonly put: operations["put_accountable_api_v1_apps__app_id__accountable_put"];
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/accountable-candidates": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Get Accountable Candidates
         * @description People of the app's team the accountable person may hand the app over to.
         *
         *     The same list and limits as ``deputy-candidates`` (ADR-0060), also for a
         *     private app; ``current`` marks the deputy. The handles work only for
         *     ``PUT /accountable`` of this app and this requester.
         */
        readonly get: operations["get_accountable_candidates_api_v1_apps__app_id__accountable_candidates_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/audience-estimate": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Audience Estimate Of
         * @description About how many people ``kind`` reaches (principal cache, like the review's audience size).
         */
        readonly get: operations["audience_estimate_of_api_v1_apps__app_id__audience_estimate_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/block-runtime": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * The block runtime of the draft and of the running release
         * @description Owners and reviewers; 404 for apps the caller cannot see.
         */
        readonly get: operations["block_runtime_api_v1_apps__app_id__block_runtime_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/block-runtime:upgrade": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Bring the current block runtime into the draft as one commit
         * @description Owners only; the app's own files stay, every check runs, nothing goes live.
         *
         *     409 ``block_runtime_current``, ``block_runtime_none`` or ``block_runtime_unknown``
         *     when the draft has no outdated runtime to replace.
         */
        readonly post: operations["upgrade_block_runtime_api_v1_apps__app_id__block_runtime_upgrade_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/catalog-origin": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Where an app taken over from a catalog came from
         * @description Owners and reviewers; 404 for apps that did not come from a catalog.
         */
        readonly get: operations["catalog_origin_api_v1_apps__app_id__catalog_origin_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/catalog-origin:update": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Bring the catalog's newer version into the draft as one commit
         * @description Owners only; the commit shows its diff and every check runs, nothing goes live.
         */
        readonly post: operations["apply_update_api_v1_apps__app_id__catalog_origin_update_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/co-authors": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * List Co Authors
         * @description Co-authors of the app (owners, compliance readers, inventory administrators).
         */
        readonly get: operations["list_co_authors_api_v1_apps__app_id__co_authors_get"];
        readonly put?: never;
        /**
         * Invite Co Author
         * @description Invite a co-author ("Mitautor einladen"); later commits name them.
         *
         *     ``422 co_author_unknown``: no active person has the account id;
         *     ``422 co_author_is_owner``: owners are authors already;
         *     ``409 co_author_exists``; ``422 co_authors_limit`` (20 per app).
         */
        readonly post: operations["invite_co_author_api_v1_apps__app_id__co_authors_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/co-authors/{sub}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        readonly post?: never;
        /**
         * Remove Co Author
         * @description Remove a co-author; commits made before keep naming them.
         */
        readonly delete: operations["remove_co_author_api_v1_apps__app_id__co_authors__sub__delete"];
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/commits": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * List Commits
         * @description Commit history (one history for UI, CLI and builder; internal readers only).
         */
        readonly get: operations["list_commits_api_v1_apps__app_id__commits_get"];
        readonly put?: never;
        /**
         * Create Commit
         * @description Commit changes to a draft (optimistic concurrency on ``parent``).
         */
        readonly post: operations["create_commit_api_v1_apps__app_id__commits_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/commits/{sha}/diff": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Commit Diff
         * @description Per-file changes of a commit against its parent (owners and internal readers).
         */
        readonly get: operations["commit_diff_api_v1_apps__app_id__commits__sha__diff_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/commits/{sha}/files": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * List Files
         * @description File paths and sizes of a commit.
         */
        readonly get: operations["list_files_api_v1_apps__app_id__commits__sha__files_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/commits/{sha}/files/{path}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Read File
         * @description One file of a commit (base64).
         */
        readonly get: operations["read_file_api_v1_apps__app_id__commits__sha__files__path__get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/commits/{sha}:restore": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Restore an earlier commit as a new commit
         * @description The files of ``sha`` become the new head of the draft; history is kept.
         */
        readonly post: operations["restore_commit_api_v1_apps__app_id__commits__sha__restore_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/data-flows": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * App Data Flows
         * @description Information flows of one app (owners, administrators and compliance readers).
         */
        readonly get: operations["app_data_flows_api_v1_apps__app_id__data_flows_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/deputy": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        /**
         * Put Deputy
         * @description Make a person from the candidate list the app's deputy (owner change, on the trail).
         */
        readonly put: operations["put_deputy_api_v1_apps__app_id__deputy_put"];
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/deputy-candidates": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Get Deputy Candidates
         * @description People of the app's team the accountable person may choose as deputy (ADR-0060).
         *
         *     Only for the accountable person of an app that is or will be shared, and
         *     only while they belong to the team its manifest names (others: 404 or
         *     403). Answers display names and opaque handles, at most 20; ``q`` narrows
         *     by a plain part of the name. Limited to a few dozen lookups a minute.
         */
        readonly get: operations["get_deputy_candidates_api_v1_apps__app_id__deputy_candidates_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/drafts": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * List Drafts
         * @description Drafts of an app (owners only).
         */
        readonly get: operations["list_drafts_api_v1_apps__app_id__drafts_get"];
        readonly put?: never;
        /**
         * Create Draft
         * @description Start a new draft from a commit (``current`` is reserved for ``main``).
         */
        readonly post: operations["create_draft_api_v1_apps__app_id__drafts_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/drafts/current": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * The builder's draft
         * @description The draft the console builder edits (``main``); a stable path clients can hard-code.
         */
        readonly get: operations["get_current_draft_api_v1_apps__app_id__drafts_current_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/drafts/{draft}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * One draft
         * @description Draft with head commit and file list (``current`` is the ``main`` draft; owners only).
         */
        readonly get: operations["get_draft_api_v1_apps__app_id__drafts__draft__get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/drafts/{draft}/bundle": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Draft Bundle
         * @description All files at the draft head (CLI ``pull``).
         */
        readonly get: operations["draft_bundle_api_v1_apps__app_id__drafts__draft__bundle_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/drafts/{draft}/commits": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Commit changes to a draft (CLI and builder format)
         * @description Changes with per-file SHA-256; ``parent`` must be the head (409 otherwise).
         */
        readonly post: operations["draft_commit_api_v1_apps__app_id__drafts__draft__commits_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/drafts/{draft}/files": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * File list of a draft, or one file with ?path=
         * @description Without ``path`` the list (CLI); with ``path`` the file content (console editor).
         */
        readonly get: operations["draft_files_api_v1_apps__app_id__drafts__draft__files_get"];
        /**
         * Save one file (creates a commit)
         * @description Commit one file; ``base_commit_id`` must be the draft head (409 otherwise).
         */
        readonly put: operations["save_file_api_v1_apps__app_id__drafts__draft__files_put"];
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/drafts/{draft}/files/{path}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * One file of a draft
         * @description One file at the draft head (CLI path form).
         */
        readonly get: operations["draft_file_api_v1_apps__app_id__drafts__draft__files__path__get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/drafts/{draft}/imports/{import_id}:apply-fixes": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Apply chosen automatic fixes of an upload as a new commit
         * @description The draft must still be at the upload's commit (409 ``draft_moved`` otherwise).
         */
        readonly post: operations["apply_fixes_api_v1_apps__app_id__drafts__draft__imports__import_id__apply_fixes_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/drafts/{draft}/preview": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Build the draft for the preview frame
         * @description Preview build of the draft head (served by the gateway against demo data only).
         */
        readonly post: operations["preview_api_v1_apps__app_id__drafts__draft__preview_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/drafts/{draft}/publish-preview": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * What publishing the draft head would do
         * @description Checks, capability diff, risk tier, approvers and authorization; writes nothing.
         */
        readonly get: operations["publish_preview_api_v1_apps__app_id__drafts__draft__publish_preview_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/drafts/{draft}:import": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Import a ZIP archive or a folder into a draft
         * @description Owners only; ``replace`` removes files missing from the upload, ``merge`` keeps them.
         */
        readonly post: operations["import_draft_api_v1_apps__app_id__drafts__draft__import_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/flow-links": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Links of one app with papaia Flow
         * @description Owners, administrators, reviewers and compliance readers.
         */
        readonly get: operations["app_flow_links_api_v1_apps__app_id__flow_links_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/handover": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Where an owner's draft came from (Data analysis, dataset, bindings)
         * @description Banner of a draft made from a Data handover; 404 for non-owners or other apps.
         */
        readonly get: operations["handover_banner_api_v1_apps__app_id__handover_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/owners": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Get Owners
         * @description Accountable person and deputy, with their display names.
         */
        readonly get: operations["get_owners_api_v1_apps__app_id__owners_get"];
        /**
         * Put Owners
         * @description Replace owners (both must be active and qualified for the app).
         */
        readonly put: operations["put_owners_api_v1_apps__app_id__owners_put"];
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/problem-reports": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Problem reports of an app (owners)
         * @description Reports of an app for its owners and administrators (reporters stay pseudonymous).
         */
        readonly get: operations["list_problem_reports_api_v1_apps__app_id__problem_reports_get"];
        readonly put?: never;
        /**
         * Report a problem with an app
         * @description Store a report (message encrypted, reporter pseudonymous) and notify the owners.
         */
        readonly post: operations["report_problem_api_v1_apps__app_id__problem_reports_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/problem-reports/{report_id}:resolve": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Mark a problem report as resolved
         * @description Close a report (owners and administrators).
         */
        readonly post: operations["resolve_problem_report_api_v1_apps__app_id__problem_reports__report_id__resolve_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/releases": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * List Releases
         * @description Releases of an app.
         */
        readonly get: operations["list_releases_api_v1_apps__app_id__releases_get"];
        readonly put?: never;
        /**
         * Request Release
         * @description Request publication: checks, risk tier, review or auto-promotion.
         */
        readonly post: operations["request_release_api_v1_apps__app_id__releases_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/releases/{release_id}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Get Release
         * @description Release with manifest, check report and SBOM.
         */
        readonly get: operations["get_release_api_v1_apps__app_id__releases__release_id__get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/releases/{release_id}/archive": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Export Release
         * @description The files of one version as a ZIP archive that ``POST /apps:import`` reads (owners).
         */
        readonly get: operations["export_release_api_v1_apps__app_id__releases__release_id__archive_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/releases/{release_id}/compare/{other_id}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Compare Releases
         * @description Capability changes and changed files from one version to another.
         */
        readonly get: operations["compare_releases_api_v1_apps__app_id__releases__release_id__compare__other_id__get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/releases/{release_id}:promote": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Promote
         * @description Make an approved release current, or `pending_review` if today's rules ask for more.
         */
        readonly post: operations["promote_api_v1_apps__app_id__releases__release_id__promote_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/releases/{release_id}:restore": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Restore Release
         * @description Restore an approved version as a new version; more rights wait for a new review.
         */
        readonly post: operations["restore_release_api_v1_apps__app_id__releases__release_id__restore_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/releases/{release_id}:rollback": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Rollback
         * @description Roll back; returns the earlier release, live or `pending_review` under today's rules.
         */
        readonly post: operations["rollback_api_v1_apps__app_id__releases__release_id__rollback_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/releases/{release_id}:withdraw": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Withdraw
         * @description Withdraw a release request that waits for review; the live release stays as it is.
         */
        readonly post: operations["withdraw_api_v1_apps__app_id__releases__release_id__withdraw_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/security-sheet": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Get Security Sheet
         * @description Security and data-protection sheet of the app's current release.
         *
         *     Owners, compliance readers and administrators get the full view; people who
         *     may open the app get the user view; everyone else gets the 404 of an
         *     unknown app.
         */
        readonly get: operations["get_security_sheet_api_v1_apps__app_id__security_sheet_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/share-options": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Share Options
         * @description Groups of the directory without technical ones (own groups first) and the text inputs.
         */
        readonly get: operations["share_options_api_v1_apps__app_id__share_options_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/shares": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * List Shares
         * @description Who the app is shared with, newest last; revoked shares stay as history.
         */
        readonly get: operations["list_shares_api_v1_apps__app_id__shares_get"];
        readonly put?: never;
        /**
         * Create Share
         * @description Share the app. ``only_me`` restricts at once; everything else waits for review.
         *
         *     Where the approval rules ask nobody to approve a version of this kind, the
         *     share takes effect at once too (state ``active``).
         */
        readonly post: operations["create_share_api_v1_apps__app_id__shares_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}/shares/{share_id}:revoke": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Revoke Share
         * @description End a share at once; the app and its data stay (S-13 no. 5).
         */
        readonly post: operations["revoke_share_api_v1_apps__app_id__shares__share_id__revoke_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}:archive": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Archive
         * @description Archive the app (not runnable; restorable by the owner).
         */
        readonly post: operations["archive_api_v1_apps__app_id__archive_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}:erase": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Erase
         * @description Delete an archived app with data, history and bundles (owners; journaled for restores).
         */
        readonly post: operations["erase_api_v1_apps__app_id__erase_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}:fork": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Fork
         * @description Fork an app: code only, no data, approvals or scopes.
         */
        readonly post: operations["fork_api_v1_apps__app_id__fork_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}:freeze": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Freeze
         * @description Freeze an app (platform or inventory administrators).
         */
        readonly post: operations["freeze_api_v1_apps__app_id__freeze_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}:keep": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Keep
         * @description Inactivity reminder: keep the app (resets the timer).
         */
        readonly post: operations["keep_api_v1_apps__app_id__keep_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}:restore": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Restore
         * @description Restore an archived app.
         */
        readonly post: operations["restore_api_v1_apps__app_id__restore_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}:seasonal": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Seasonal
         * @description Inactivity reminder: seasonal app, check yearly.
         */
        readonly post: operations["seasonal_api_v1_apps__app_id__seasonal_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}:set-audit-relevant": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Set Audit Relevant
         * @description Force review of every change of an app (platform administrators, ISO).
         *
         *     Clearing the forced flag weakens protection, so it follows the platform
         *     four-eyes setting (Fidonis/papaia#808): while it is on, a different person
         *     than the one who set it must do it (``403 four_eyes_required``); while it
         *     is off, she may clear it herself, flagged ``selbstfreigabe: true``.
         */
        readonly post: operations["set_audit_relevant_api_v1_apps__app_id__set_audit_relevant_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_id}:unfreeze": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Unfreeze
         * @description Unfreeze an app (platform or inventory administrators).
         *
         *     A works-council objection is not the administrators' to lift (M8): its
         *     freeze reason stays, and an app frozen only by it answers 409.
         */
        readonly post: operations["unfreeze_api_v1_apps__app_id__unfreeze_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_ref}/launch": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Signed launch descriptor
         * @description What the shell needs to start the current release for the caller (slug or id).
         */
        readonly get: operations["launch_api_v1_apps__app_ref__launch_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps/{app_ref}/manifest.webmanifest": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Web app manifest of one app, for the home screen
         * @description The web app manifest of an app the caller may open; else 404, as for an unknown app.
         *
         *     Browsers read it in the background and again after the app was put on the
         *     home screen, so it is no use of the app: "recently used" stays as it is.
         */
        readonly get: operations["web_app_manifest_api_v1_apps__app_ref__manifest_webmanifest_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/apps:import": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Create a private app from a ZIP archive or a folder
         * @description The upload becomes the first commit of a new private app; checks run, nothing is released.
         */
        readonly post: operations["import_app_api_v1_apps_import_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/branding": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Effective branding of the console
         * @description Name, tagline, accent colour and logo URL, with defaults filled in.
         */
        readonly get: operations["get_branding_api_v1_branding_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/branding/logo": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * The tenant's logo
         * @description The uploaded logo with its detected type; an SVG is sandboxed by its own CSP.
         */
        readonly get: operations["get_logo_api_v1_branding_logo_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/build-requests/manager": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Manager role page for build requests
         * @description The configured Manager role page; administrators only, no parameters.
         */
        readonly get: operations["manager_roles_api_v1_build_requests_manager_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/builder/manifest-options": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * What the signed-in author may choose in the manifest form
         * @description Catalog entries, teams and preset facts for the builder's manifest form (read-only).
         */
        readonly get: operations["get_manifest_options_api_v1_builder_manifest_options_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/builder/prompt-pack": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Builder Prompt Pack
         * @description The prompt pack in the caller's language (read-only, no personal data).
         */
        readonly get: operations["builder_prompt_pack_api_v1_builder_prompt_pack_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/compliance/works-council": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Works Council
         * @deprecated
         * @description Apps whose latest release involves the works council (aggregated, no person data).
         *
         *     Usage is the highest number of distinct daily users in the last 30 days,
         *     suppressed below k; the view never contains per-person figures (spec 6.2).
         */
        readonly get: operations["works_council_api_v1_compliance_works_council_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/config-changes": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * List Changes
         * @description Configuration changes that wait for (or received) a decision.
         */
        readonly get: operations["list_changes_api_v1_config_changes_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/config-changes/{change_id}:approve": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Approve Change
         * @description Apply the change (catalog changes: platform admin or data owner).
         *
         *     A connector change that names a data owner needs two approvals (ADR-0070):
         *     a catalog approver and that data owner. The first one is recorded (HTTP
         *     202); the second applies the change.
         *
         *     Every change follows the platform four-eyes setting (Fidonis/papaia#808):
         *     while it is on (always in ``kritis``) the approvers are people other than
         *     the proposer and two approvals come from two people; while it is off the
         *     proposer may approve her own change and one person may give both
         *     approvals; the trail flags it ``selbstfreigabe``.
         */
        readonly post: operations["approve_change_api_v1_config_changes__change_id__approve_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/config-changes/{change_id}:reject": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Reject Change
         * @description Reject the change; a rejected creation removes its placeholder.
         *
         *     The data owner a connector change waits for may reject it too. Same
         *     person rule as the approval (platform four-eyes setting).
         */
        readonly post: operations["reject_change_api_v1_config_changes__change_id__reject_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/config/{collection}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Export Collection
         * @description Documents of a collection as they are in force (canonical specs, for export).
         */
        readonly get: operations["export_collection_api_v1_config__collection__get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/config/{collection}/{name}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        /**
         * Apply Document
         * @description Apply one document (see the module documentation for the outcomes).
         */
        readonly put: operations["apply_document_api_v1_config__collection___name__put"];
        readonly post?: never;
        /**
         * Remove Document
         * @description Propose removing one document; it stays in force until another administrator approves.
         *
         *     Only collections in :data:`_REMOVABLE` (``clearances``); the change is decided under
         *     ``/config-changes`` like any other and follows the platform four-eyes setting.
         */
        readonly delete: operations["remove_document_api_v1_config__collection___name__delete"];
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/connectors": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * List Connectors
         * @description Registered connectors.
         */
        readonly get: operations["list_connectors_api_v1_connectors_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/connectors/{name}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        /**
         * Put Connector
         * @description Create or update a connector (protection-relevant changes wait for four eyes).
         */
        readonly put: operations["put_connector_api_v1_connectors__name__put"];
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/connectors/{name}/drift": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Drift Report
         * @description Tools whose observed schema differs from the pinned one (catalog readers only).
         */
        readonly get: operations["drift_report_api_v1_connectors__name__drift_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/connectors/{name}/tools": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * List Tools
         * @description Pinned tools with their schema hashes and drift state.
         */
        readonly get: operations["list_tools_api_v1_connectors__name__tools_get"];
        /**
         * Pin Tools
         * @description Pin or re-pin tools (clears drift for the pinned schema).
         */
        readonly put: operations["pin_tools_api_v1_connectors__name__tools_put"];
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/connectors/{name}/tools/{tool}:approve-change": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Approve Tool Change
         * @description A data owner applies a pending weakening of a tool's protection.
         *
         *     It follows the platform four-eyes setting (ADR-0106): while it is on, the
         *     proposer cannot approve; while it is off, a data owner may approve her
         *     own proposal, flagged ``selbstfreigabe: true`` in the trail.
         */
        readonly post: operations["approve_tool_change_api_v1_connectors__name__tools__tool__approve_change_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/connectors/{name}/tools/{tool}:pin": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Pin Observed Tool
         * @description Accept the drifted tool's observed definition as the new pin.
         *
         *     Only the definition (description, input and output schema) is taken
         *     over; class, access and required groups stay as the administrator set
         *     them. The gateway must have reported the observed definition with the
         *     drift report; a definition that does not hash to the observed pin is
         *     refused, so a pin always matches what the connector serves.
         */
        readonly post: operations["pin_observed_tool_api_v1_connectors__name__tools__tool__pin_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/data-sources": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * List Sources
         * @description Registered data sources (references only, readable by administrators).
         */
        readonly get: operations["list_sources_api_v1_data_sources_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/data-sources/{name}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        /**
         * Put Source
         * @description Create or update a data source (protection-relevant changes wait for four eyes).
         */
        readonly put: operations["put_source_api_v1_data_sources__name__put"];
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/exports/inventory": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Export Inventory
         * @description Inventory export (JSON or CSV), narrowed by the same filters as the inventory page.
         */
        readonly get: operations["export_inventory_api_v1_exports_inventory_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/exports/vvt": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Export Vvt
         * @description Records of processing activities (GDPR Art. 30), JSON or CSV.
         */
        readonly get: operations["export_vvt_api_v1_exports_vvt_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/flow-links": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Which apps use which workflows
         * @description Every app the caller may see that has a link with Flow, release in force.
         */
        readonly get: operations["flow_links_overview_api_v1_flow_links_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/handover-tasks": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Handover Tasks
         * @description Tasks for the caller's teams and apps (administrators: all).
         */
        readonly get: operations["handover_tasks_api_v1_handover_tasks_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/handover-tasks/{task_id}:complete": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Complete Handover
         * @description Hand the item over to new, qualified owners.
         */
        readonly post: operations["complete_handover_api_v1_handover_tasks__task_id__complete_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/handovers/{handover_id}:draft": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Create the private draft of a checked Data handover (once)
         * @description The private draft with the reserved id; ``200`` with the same app when it exists.
         */
        readonly post: operations["create_handover_draft_api_v1_handovers__handover_id__draft_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/integration-requests": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Ask the administration to enable a connection for apps
         * @description File the person's request (idempotent per person and day).
         */
        readonly post: operations["request_integration_api_v1_integration_requests_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/inventory": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Inventory
         * @description Apps and legacy tools (inventory readers and administrators).
         */
        readonly get: operations["inventory_api_v1_inventory_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/inventory/block-runtime": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Apps whose draft or running release has an outdated block runtime
         * @description Inventory readers and administrators.
         */
        readonly get: operations["outdated_block_runtimes_api_v1_inventory_block_runtime_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/killswitches": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * List Killswitches
         * @description Kill switches (role ``killswitch``, administrators and compliance readers).
         */
        readonly get: operations["list_killswitches_api_v1_killswitches_get"];
        readonly put?: never;
        /**
         * Trigger Killswitch
         * @description Trigger a kill switch (no four eyes; confirmation within 48 h).
         */
        readonly post: operations["trigger_killswitch_api_v1_killswitches_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/killswitches/{switch_id}:confirm": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Confirm Killswitch
         * @description Confirm a kill switch (another person while the platform four-eyes setting is on).
         */
        readonly post: operations["confirm_killswitch_api_v1_killswitches__switch_id__confirm_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/killswitches/{switch_id}:lift": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Lift Killswitch
         * @description Request lifting a kill switch, or complete a request (KE-15).
         *
         *     The answer shows the switch still ``active`` with ``lift_requested_at`` set
         *     after a request, and ``active: false`` once the second call completed it.
         *     While the platform four-eyes setting is on, that call comes from another
         *     person than the requester and the one who set the switch.
         */
        readonly post: operations["lift_killswitch_api_v1_killswitches__switch_id__lift_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/killswitches:preview": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Preview Killswitch
         * @description Impact preview before triggering.
         */
        readonly get: operations["preview_killswitch_api_v1_killswitches_preview_get"];
        readonly put?: never;
        /**
         * Kill Impact
         * @description Impact preview with the affected apps (users aggregated, suppressed below k).
         */
        readonly post: operations["kill_impact_api_v1_killswitches_preview_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/killswitches:targets": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Find Kill Targets
         * @description What a switch of ``level`` can stop: names and ids only (role ``killswitch``).
         */
        readonly get: operations["find_kill_targets_api_v1_killswitches_targets_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/legacy-tools": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * List Legacy Tools
         * @description Legacy tools the caller owns (readers and administrators: all).
         */
        readonly get: operations["list_legacy_tools_api_v1_legacy_tools_get"];
        readonly put?: never;
        /**
         * Create Legacy Tool
         * @description Register a tool that is not hosted on papaia Studio (any employee may register).
         */
        readonly post: operations["create_legacy_tool_api_v1_legacy_tools_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/legacy-tools/{tool_id}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        /**
         * Patch Legacy Tool
         * @description Update a legacy tool (owners and inventory administrators).
         */
        readonly patch: operations["patch_legacy_tool_api_v1_legacy_tools__tool_id__patch"];
        readonly trace?: never;
    };
    readonly "/api/v1/llm-models": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * List Models
         * @description LLM catalog, each alias with the bound of the platform catalog.
         */
        readonly get: operations["list_models_api_v1_llm_models_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/llm-models/{alias}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        /**
         * Put Model
         * @description Create or update a model alias (backend changes wait for four eyes).
         */
        readonly put: operations["put_model_api_v1_llm_models__alias__put"];
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/me": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Me
         * @description The caller: roles, groups and effective qualification.
         */
        readonly get: operations["me_api_v1_me_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/me/apps": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * My favourite and recent apps
         * @description Favourites and recently used apps of the caller, only apps they can open now.
         */
        readonly get: operations["my_apps_lists_api_v1_me_apps_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/me/data": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * My Data
         * @description The caller's data (only their own; app data as counts).
         */
        readonly get: operations["my_data_api_v1_me_data_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/me/data/requests": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * My Requests
         * @description The caller's own requests.
         */
        readonly get: operations["my_requests_api_v1_me_data_requests_get"];
        readonly put?: never;
        /**
         * Create Request
         * @description Request a copy, a correction or erasure from the privacy coordinators.
         *
         *     A copy and erasure need two of them, a correction one. A correction needs
         *     a note: it says what is wrong. While a request of the same kind is still
         *     open, that one is returned (``200``): no second scan, no second
         *     notification of every coordinator.
         */
        readonly post: operations["create_request_api_v1_me_data_requests_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/me/deputies": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * List Deputies
         * @description The caller's deputies.
         */
        readonly get: operations["list_deputies_api_v1_me_deputies_get"];
        readonly put?: never;
        /**
         * Add Deputy
         * @description Name a deputy; they must hold every role themselves (``422 deputy_not_qualified``).
         *
         *     The period may last at most ``deputy_max_days`` (``PAPAIA_DEPUTY_MAX_DAYS``,
         *     default 90 days); a longer one answers ``422 deputy_period_invalid``.
         *
         *     An account id that names no active person answers ``422 deputy_unknown``.
         */
        readonly post: operations["add_deputy_api_v1_me_deputies_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/me/deputies/candidates": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Deputy Candidates
         * @description Active personal accounts holding an approver role the caller holds.
         *
         *     Only roles the caller holds are considered, so the list shows nobody to a
         *     person without a review role, and ``roles`` names only those shared roles,
         *     never the rest of a person's roles. ``named`` stands for people who may
         *     decide an entry of the approval rules that the caller may decide too, by
         *     name or through a group.
         */
        readonly get: operations["deputy_candidates_api_v1_me_deputies_candidates_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/me/deputies/{deputy_id}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        readonly post?: never;
        /**
         * Remove Deputy
         * @description Remove one of the caller's deputies.
         */
        readonly delete: operations["remove_deputy_api_v1_me_deputies__deputy_id__delete"];
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/me/favourites/{app_id}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        /**
         * Star an app
         * @description Add an app the caller may open to their favourites (404 for any other app).
         */
        readonly put: operations["add_favourite_api_v1_me_favourites__app_id__put"];
        readonly post?: never;
        /**
         * Remove a star
         * @description Remove an app from the caller's favourites (idempotent).
         */
        readonly delete: operations["remove_favourite_api_v1_me_favourites__app_id__delete"];
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/me/problem-reports": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * My problem reports
         * @description The caller's own problem reports, newest first (at most 50).
         */
        readonly get: operations["my_problem_reports_api_v1_me_problem_reports_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/me/recent-apps": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        readonly post?: never;
        /**
         * Forget my recently used apps
         * @description Empty the caller's "recently used" list.
         */
        readonly delete: operations["clear_recent_api_v1_me_recent_apps_delete"];
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/me/tasks": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * My open tasks
         * @description The caller's open items in the suite format ``papaia.task-item/1``.
         */
        readonly get: operations["my_tasks_api_v1_me_tasks_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/me/tasks/summary": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Counts of my open tasks
         * @description ``open``, ``overdue`` and ``revision`` of the caller's list (``papaia.task-item/1``).
         */
        readonly get: operations["my_task_summary_api_v1_me_tasks_summary_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/notifications": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Notifications
         * @description Notifications addressed to the caller, or to a role or group of the caller.
         */
        readonly get: operations["notifications_api_v1_notifications_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/notifications/{notification_id}:read": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Mark Read
         * @description Mark a personal notification as read.
         */
        readonly post: operations["mark_read_api_v1_notifications__notification_id__read_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/owners": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Owners
         * @description Ownerships of the caller (administrators may query any subject).
         */
        readonly get: operations["owners_api_v1_owners_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/platform-sources": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * List Offered
         * @description Entries of the platform catalog (empty when Studio runs without one).
         */
        readonly get: operations["list_offered_api_v1_platform_sources_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/platform-sources/{source_id}:connect": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Connect Source
         * @description Propose a connector for the source; an administrator and the data owner approve.
         */
        readonly post: operations["connect_source_api_v1_platform_sources__source_id__connect_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/policies": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * List Policies
         * @description Policy versions (administrators and compliance readers), oldest first.
         *
         *     The list grows with every proposal; a console that shows open proposals
         *     asks for ``status=proposed`` instead of filtering the first page, which
         *     would miss proposals once there are more versions than one page.
         */
        readonly get: operations["list_policies_api_v1_policies_get"];
        readonly put?: never;
        /**
         * Propose Policy
         * @description Propose a preset version (validated against the floors).
         */
        readonly post: operations["propose_policy_api_v1_policies_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/policies/{policy_id}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Get Policy
         * @description One policy version with its content.
         */
        readonly get: operations["get_policy_api_v1_policies__policy_id__get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/policies/{policy_id}/diff": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Policy Diff
         * @description Differences of a policy version against the active preset.
         */
        readonly get: operations["policy_diff_api_v1_policies__policy_id__diff_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/policies/{policy_id}:approve": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Approve Policy
         * @description Activate a proposal (another person while the platform four-eyes setting is on).
         */
        readonly post: operations["approve_policy_api_v1_policies__policy_id__approve_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/policies/{policy_id}:reject": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Reject Policy
         * @description Reject a proposal (another person while the platform four-eyes setting is on).
         */
        readonly post: operations["reject_policy_api_v1_policies__policy_id__reject_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/presets": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Presets
         * @description Built-in presets and the tenant's active preset.
         */
        readonly get: operations["presets_api_v1_presets_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/presets:diff": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Preview Preset Diff
         * @description Differences of an unsaved preset document against the active preset.
         *
         *     Answers ``422 invalid_preset`` for a document that would not validate: a
         *     diff of an invalid preset would show changes that can never take effect.
         */
        readonly post: operations["preview_preset_diff_api_v1_presets_diff_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/presets:validate": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Validate Preset
         * @description Validate a preset document (floors included) without proposing it.
         */
        readonly post: operations["validate_preset_api_v1_presets_validate_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/qualifications/me": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * My Qualification
         * @description Effective qualification of the caller, and whether reviews may wait for them.
         */
        readonly get: operations["my_qualification_api_v1_qualifications_me_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/qualifications/self": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Qualification Self
         * @description The caller's level, validity, source and the modules on offer (with completion).
         */
        readonly get: operations["qualification_self_api_v1_qualifications_self_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/qualifications:import": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Import Json
         * @description Import evidence from an LMS or an administrator (JSON).
         */
        readonly post: operations["import_json_api_v1_qualifications_import_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/qualifications:import-csv": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Import Csv
         * @description Import evidence from CSV (``sub,level,achieved_at[,valid_until,module_version,source]``).
         */
        readonly post: operations["import_csv_api_v1_qualifications_import_csv_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/quiz": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * List Quizzes
         * @description Modules of the tenant (questions without answers).
         */
        readonly get: operations["list_quizzes_api_v1_quiz_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/quiz/{module_id}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Get Quiz
         * @description One module (questions without answers).
         */
        readonly get: operations["get_quiz_api_v1_quiz__module_id__get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/quiz/{module_id}/answers": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Quiz Answers
         * @description Grade answers (console form); answers and scores are not stored.
         */
        readonly post: operations["quiz_answers_api_v1_quiz__module_id__answers_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/quiz/{module_id}:submit": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Submit Quiz
         * @description Grade answers; on success store quiz evidence (capped at Q2). Answers are not stored.
         */
        readonly post: operations["submit_quiz_api_v1_quiz__module_id__submit_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/quotas": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * List Quotas
         * @description LLM token budgets this month and storage budgets with what each app keeps.
         */
        readonly get: operations["list_quotas_api_v1_quotas_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/quotas/{quota_id}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        /**
         * Put Quota
         * @description Set a budget (``null`` removes it).
         *
         *     Ids ``default_app``, ``app:<id>``, ``team:<name>`` (LLM tokens) and
         *     ``store_rows:default_app``, ``store_rows:app:<id>``, ``file_bytes:…`` (ADR-0118).
         */
        readonly put: operations["put_quota_api_v1_quotas__quota_id__put"];
        readonly post?: never;
        /**
         * Delete Quota
         * @description Remove a budget: a storage budget returns to the default, an LLM budget to none.
         *
         *     Removing a budget that is not set is no error (ADR-0118).
         */
        readonly delete: operations["delete_quota_api_v1_quotas__quota_id__delete"];
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/recertifications": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Recertifications
         * @description Open recertifications of the caller's items (administrators: all).
         */
        readonly get: operations["recertifications_api_v1_recertifications_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/recertifications/{recert_id}:confirm": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Confirm Recertification
         * @description Confirm purpose, audience, scopes, retention and criticality.
         */
        readonly post: operations["confirm_recertification_api_v1_recertifications__recert_id__confirm_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/reports/metrics": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Metrics
         * @description Aggregated metrics; figures about fewer than k people are suppressed.
         */
        readonly get: operations["metrics_api_v1_reports_metrics_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/reviews": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Review queue
         * @description Reviews the caller can act on (compliance readers: all reviews).
         */
        readonly get: operations["queue_api_v1_reviews_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/reviews/{review_id}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Get Review
         * @description One review.
         */
        readonly get: operations["get_review_api_v1_reviews__review_id__get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/reviews/{review_id}/code-diff": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Get Code Diff
         * @description All files that changed since the last version a reviewer approved.
         *
         *     Without one, every file of the version. Changes that reached the live app
         *     without a review since then are part of it.
         */
        readonly get: operations["get_code_diff_api_v1_reviews__review_id__code_diff_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/reviews/{review_id}/diff": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Get Diff
         * @description Capability diff, risk triggers and check findings of the reviewed release.
         */
        readonly get: operations["get_diff_api_v1_reviews__review_id__diff_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/reviews/{review_id}/preview": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Get Preview
         * @description What the version looks like, for a preview on sample data before the decision.
         *
         *     Same gate as the code: whoever may read the version under review. Only the
         *     declarative screens of a block app leave the bundle; the console renders
         *     them with its own runtime on generated sample rows, so no real data and no
         *     unreviewed code is involved.
         */
        readonly get: operations["get_preview_api_v1_reviews__review_id__preview_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/reviews/{review_id}:approve": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Approve
         * @description Approve under one role (separation of duties enforced).
         */
        readonly post: operations["approve_api_v1_reviews__review_id__approve_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/reviews/{review_id}:claim": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Claim
         * @description Claim a review.
         */
        readonly post: operations["claim_api_v1_reviews__review_id__claim_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/reviews/{review_id}:delegate": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Delegate
         * @description Delegate one role of this review to another person.
         */
        readonly post: operations["delegate_api_v1_reviews__review_id__delegate_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/reviews/{review_id}:reassign": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Reassign
         * @description Move an open review to the approvers of the rule in force (administrators, with a reason).
         *
         *     Decides nothing: the review stays open and approvals given so far no longer
         *     count. ``409 approvers_unchanged`` when the rule names the same approvers.
         */
        readonly post: operations["reassign_api_v1_reviews__review_id__reassign_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/reviews/{review_id}:reject": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Reject
         * @description Reject with a reason.
         */
        readonly post: operations["reject_api_v1_reviews__review_id__reject_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/reviews/{review_id}:request-changes": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Request Changes
         * @description Send a review before release back to the author with a comment.
         */
        readonly post: operations["request_changes_api_v1_reviews__review_id__request_changes_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/subjects/erase": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Subject Erase
         * @description Request erasure of the rows found for a request.
         */
        readonly post: operations["subject_erase_api_v1_subjects_erase_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/subjects/journal:reapply": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Reapply Journal
         * @description Re-apply the deletion journal (run after every backup restore).
         */
        readonly post: operations["reapply_journal_api_v1_subjects_journal_reapply_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/subjects/requests": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Subject Requests
         * @description Requests of the tenant, newest first (no identifiers).
         */
        readonly get: operations["subject_requests_api_v1_subjects_requests_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/subjects/requests/{request_id}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Subject Request
         * @description A request (without identifiers), with the name of the person who asked.
         */
        readonly get: operations["subject_request_api_v1_subjects_requests__request_id__get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/subjects/requests/{request_id}/export": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Subject Export
         * @description Rows found for an approved request, with the label of each table's matches.
         */
        readonly get: operations["subject_export_api_v1_subjects_requests__request_id__export_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/subjects/requests/{request_id}:approve": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Approve Subject Request
         * @description Approve the pending export or erasure (platform four-eyes setting decides who).
         */
        readonly post: operations["approve_subject_request_api_v1_subjects_requests__request_id__approve_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/subjects/requests/{request_id}:approve-erasure": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Subject Approve Erasure
         * @description Approve the erasure; rows are deleted and journaled (four-eyes setting as for export).
         */
        readonly post: operations["subject_approve_erasure_api_v1_subjects_requests__request_id__approve_erasure_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/subjects/requests/{request_id}:approve-export": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Subject Approve Export
         * @description Approve the export (another person while the platform four-eyes setting is on).
         */
        readonly post: operations["subject_approve_export_api_v1_subjects_requests__request_id__approve_export_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/subjects/requests/{request_id}:close": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Subject Close
         * @description Close a correction request as done, or reject it with a reason.
         */
        readonly post: operations["subject_close_api_v1_subjects_requests__request_id__close_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/subjects/requests/{request_id}:reject": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Reject Subject Request
         * @description Reject; nothing is read or deleted (platform four-eyes setting decides who).
         */
        readonly post: operations["reject_subject_request_api_v1_subjects_requests__request_id__reject_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/subjects/search": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Subject Search
         * @description Open a request (reference required) and search app stores.
         */
        readonly post: operations["subject_search_api_v1_subjects_search_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/tool-changes": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * List Tool Changes
         * @description Pending tool changes for data owners (who decide) and catalog readers (F2).
         */
        readonly get: operations["list_tool_changes_api_v1_tool_changes_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/trail": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Trail
         * @description Governance trail in chain order or newest first, with filters.
         */
        readonly get: operations["trail_api_v1_trail_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/trail/export": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Export Trail
         * @description JSON lines export of the chain (event body, prev_hash, hash) for external verification.
         */
        readonly get: operations["export_trail_api_v1_trail_export_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/trail/verify": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Verify Trail Path
         * @description Recompute the hash chain (same as ``/trail:verify``; path form used by the console).
         */
        readonly get: operations["verify_trail_path_api_v1_trail_verify_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/trail:reidentify": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Reidentify
         * @description Break-glass re-identification (``iso_breakglass``); DPO and works council are told.
         */
        readonly post: operations["reidentify_api_v1_trail_reidentify_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/trail:verify": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Verify Trail
         * @description Recompute the hash chain (from the genesis or from the latest anchor).
         */
        readonly get: operations["verify_trail_api_v1_trail_verify_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/views": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * List Views
         * @description Registered data views.
         */
        readonly get: operations["list_views_api_v1_views_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/views/{name}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        /**
         * Put View
         * @description Create or update a data view; employee data needs an aggregating view with k >= preset k.
         */
        readonly put: operations["put_view_api_v1_views__name__put"];
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/works-council/digest": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Digest Settings
         * @description The caller's mail digest settings.
         */
        readonly get: operations["digest_settings_api_v1_works_council_digest_get"];
        /**
         * Change Digest
         * @description Switch the digest on or off, choose cadence, announcements and language.
         */
        readonly put: operations["change_digest_api_v1_works_council_digest_put"];
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/works-council/feed": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Feed
         * @description Feed items, oldest first, optionally by status.
         */
        readonly get: operations["feed_api_v1_works_council_feed_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/works-council/feed/{item_id}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Feed Item
         * @description One item with its objections.
         */
        readonly get: operations["feed_item_api_v1_works_council_feed__item_id__get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/works-council/feed/{item_id}:object": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Object Item
         * @description Raise an objection before the deadline.
         */
        readonly post: operations["object_item_api_v1_works_council_feed__item_id__object_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/works-council/feed/{item_id}:record-agreement": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Record Agreement
         * @description Record the works agreement that settles the item.
         */
        readonly post: operations["record_agreement_api_v1_works_council_feed__item_id__record_agreement_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/api/v1/works-council/feed/{item_id}:withdraw-objection": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Withdraw
         * @description Withdraw the caller's objection, or all of them with a resolution reference.
         */
        readonly post: operations["withdraw_api_v1_works_council_feed__item_id__withdraw_objection_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/healthz": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Healthz
         * @description The process is alive (does not touch the database).
         */
        readonly get: operations["healthz_healthz_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/app-catalog-fetch/{tenant}/{source}/bundles/{sha256}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        /**
         * Put Bundle
         * @description Keep one bundle of a leased source; its bytes must have the named SHA-256.
         */
        readonly put: operations["put_bundle_internal_v1_app_catalog_fetch__tenant___source__bundles__sha256__put"];
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/app-catalog-fetch/{tenant}/{source}:result": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Result
         * @description Verify and record what was fetched; the last good copy stays on any refusal.
         */
        readonly post: operations["result_internal_v1_app_catalog_fetch__tenant___source__result_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/app-catalog-fetch:claim": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Claim
         * @description Lease up to ``limit`` due sources.
         */
        readonly post: operations["claim_internal_v1_app_catalog_fetch_claim_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/apps/people": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * App People
         * @description People who may open an app, for assigning its entries (ADR-0104).
         *
         *     The gateway decides with the grants of the table who may assign and who can
         *     take an entry; it needs subject, name and groups of the accounts for that.
         *     Only active personal accounts that may open the app are listed. With
         *     ``subs`` the answer holds the names of exactly these accounts, so an entry
         *     still shows whom it was assigned to after that person has left. The caller
         *     must be able to open the app, otherwise the answer is ``404``, and a grant of
         *     the release in force must let them assign entries of some table, otherwise it
         *     is ``403``. Owners also try out versions that are not in force yet; for them
         *     the gateway alone decides about the right.
         */
        readonly post: operations["app_people_internal_v1_apps_people_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/assistant/apps": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Assistant Apps
         * @description Apps the requesting person may open that offer queries to assistants.
         *
         *     Only the app's *current* release counts, and only when it was reviewed:
         *     a query is offered from a reviewed release whose approved scopes contain
         *     ``assistant:<query>``. Killed apps are left out. The gateway enforces
         *     everything again per call; this list only decides what is shown.
         */
        readonly get: operations["assistant_apps_internal_v1_assistant_apps_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/assistant/members": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Assistant Members
         * @description Directory facts of the members of an assistant's group room, for one app.
         *
         *     The gateway evaluates an answer for every member of a group room before it
         *     shows the answer there (smallest common denominator, ADR-0072). Members
         *     are named by subject, as Assist's signed participant list names them
         *     (S-20). It needs, per member: groups, roles, the department and whether
         *     the member may open the app (the same reach rule as for the caller). Only
         *     active personal accounts are returned; unknown, deactivated or shared
         *     accounts are left out, and the gateway counts them as members without the
         *     right. The caller
         *     must be able to open the app; otherwise the answer is ``404``. Nothing of
         *     this is stored or logged per member.
         */
        readonly post: operations["assistant_members_internal_v1_assistant_members_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/drift-reports": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Drift Reports
         * @description Mark the tool as drifted (reports about outdated pins are ignored).
         */
        readonly post: operations["drift_reports_internal_v1_drift_reports_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/flow-enable-requests": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Flow Enable Requests
         * @description Open requests for platform and connector administrators (403 for everyone else).
         */
        readonly get: operations["flow_enable_requests_internal_v1_flow_enable_requests_get"];
        readonly put?: never;
        /**
         * Request Flow Enabling
         * @description File the asserted person's request (idempotent while one is open for the workflow).
         */
        readonly post: operations["request_flow_enabling_internal_v1_flow_enable_requests_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/flow-enable-requests/open": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Flow Requested
         * @description Which workflows have an open request (for the builder's list).
         */
        readonly get: operations["flow_requested_internal_v1_flow_enable_requests_open_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/flow-enable-requests/{request_id}/decline": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Decline Flow Enabling
         * @description Close an open request without a target (administrators; 404 when it is not open).
         */
        readonly post: operations["decline_flow_enabling_internal_v1_flow_enable_requests__request_id__decline_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/flow-runs": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Own Flow Runs
         * @description The asserted person's own runs of one app and target (at most 20, 90 days).
         */
        readonly get: operations["own_flow_runs_internal_v1_flow_runs_get"];
        readonly put?: never;
        /**
         * Record Flow Run
         * @description Keep a started run for the person's list; who started it is the asserted person.
         */
        readonly post: operations["record_flow_run_internal_v1_flow_runs_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/killswitch": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Killswitch Set
         * @description Active switches; the version is read before the set (safe for pollers).
         */
        readonly get: operations["killswitch_set_internal_v1_killswitch_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/killswitch/releases": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Kill List
         * @description Killed tenants and release digests for the app-host.
         */
        readonly get: operations["kill_list_internal_v1_killswitch_releases_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/killswitch/version": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Killswitch Version
         * @description Kill-switch and policy versions (sums over tenants; both only grow).
         */
        readonly get: operations["killswitch_version_internal_v1_killswitch_version_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/kiosk-devices:verify": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Verify Device
         * @description Exchange an enrolment code once, or check a device secret (404 otherwise).
         */
        readonly post: operations["verify_device_internal_v1_kiosk_devices_verify_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/launch-descriptors:verify": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Verify Launch
         * @description Check a launch descriptor's signature and expiry (ADR-0023).
         */
        readonly post: operations["verify_launch_internal_v1_launch_descriptors_verify_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/llm-model-tests": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Record Model Test
         * @description Allow and record a test request for the asserted person, before the gateway sends it.
         *
         *     Only platform administrators, who also propose models, and only an address in
         *     force: a model that waits for approval or is switched off is not found.
         */
        readonly post: operations["record_model_test_internal_v1_llm_model_tests_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/notice-mail/{mail_id}:result": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Result
         * @description Record delivery (address and text are dropped) or a failed attempt.
         */
        readonly post: operations["result_internal_v1_notice_mail__mail_id__result_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/notice-mail:claim": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Claim
         * @description Lease up to ``limit`` mails for delivery.
         */
        readonly post: operations["claim_internal_v1_notice_mail_claim_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/policy-bundle": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Policy Bundle
         * @description Active preset and the enabled catalog of one tenant (disabled entries are omitted).
         */
        readonly get: operations["policy_bundle_internal_v1_policy_bundle_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/releases/resolve": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Resolve Release
         * @description The current release of an app if the requesting user may see it.
         *
         *     ``release`` is the release id the shell was started with, or ``current`` for
         *     a call of a workflow run that names only the app; only the app's
         *     current release resolves, so a promotion or rollback (which also bumps
         *     ``policy_version``) sends running shells to the new version. Owners always
         *     see their own app, also while it is private.
         */
        readonly get: operations["resolve_release_internal_v1_releases_resolve_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/revocations": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Revocation Feed
         * @description Revocations of all tenants after ``after_seq`` (the gateway serves every tenant).
         */
        readonly get: operations["revocation_feed_internal_v1_revocations_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/studio-notices/{notice_id}:result": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Result
         * @description Record the outcome as one trail event; hold back people in quiet hours.
         */
        readonly post: operations["result_internal_v1_studio_notices__notice_id__result_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/studio-notices:claim": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Claim
         * @description Lease up to ``limit`` notices for delivery.
         */
        readonly post: operations["claim_internal_v1_studio_notices_claim_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/tenants/{tenant}/apps/{app_id}/store-schema": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Store Schema
         * @description Store tables of the current release (schema per app, forward-only migrations).
         */
        readonly get: operations["store_schema_internal_v1_tenants__tenant__apps__app_id__store_schema_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/tenants/{tenant}/builder-clients": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Builder Clients
         * @description Registered builder clients in force, those switched off included (ADR-0099).
         *
         *     Every row says whether it is ``enabled``: the gateway must tell "switched off"
         *     from "not registered", because the built-in client works without a registration.
         *
         *     A separate document rather than a policy-bundle member: the bundle model is
         *     closed (``extra=forbid``) on the gateway side, and this registry changes
         *     on a different rhythm than data policy.
         */
        readonly get: operations["builder_clients_internal_v1_tenants__tenant__builder_clients_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/tenants/{tenant}/file-safety": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        /**
         * Report File Safety
         * @description Keep the latest report; the app's security sheet names it.
         */
        readonly put: operations["report_file_safety_internal_v1_tenants__tenant__file_safety_put"];
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/tenants/{tenant}/flow-observations": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Report Flow Observations
         * @description Upsert daily flow counts (the latest report for a key wins).
         */
        readonly post: operations["report_flow_observations_internal_v1_tenants__tenant__flow_observations_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/tenants/{tenant}/inventory": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Inventory
         * @description Studio's apps as ``papaia.inventory/1`` for the manager's inventory (GV-17).
         *
         *     Read from the registry on every call; no content, only the fields of the
         *     kit schema, against which the document is validated before it is sent.
         */
        readonly get: operations["inventory_internal_v1_tenants__tenant__inventory_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/tenants/{tenant}/previews/{preview_id}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Preview Document
         * @description An unexpired preview; only its creator may open it (the gateway checks ``created_by``).
         */
        readonly get: operations["preview_document_internal_v1_tenants__tenant__previews__preview_id__get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/tenants/{tenant}/principals/{sub}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Principal Status
         * @description Current status; an unknown subject answers 404, which the gateway treats as inactive.
         */
        readonly get: operations["principal_status_internal_v1_tenants__tenant__principals__sub__get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/tenants/{tenant}/revocations": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Report Logout
         * @description Record a logout so every gateway replica applies it.
         */
        readonly post: operations["report_logout_internal_v1_tenants__tenant__revocations_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/tenants/{tenant}/role-mappings": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Role Mappings
         * @description Approved (four-eyes) mappings the gateway applies when it builds the principal.
         */
        readonly get: operations["role_mappings_internal_v1_tenants__tenant__role_mappings_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/tenants/{tenant}/security-events": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Report Security Events
         * @description Store events; anomalies of severity high/critical trigger the tenant's response.
         */
        readonly post: operations["report_security_events_internal_v1_tenants__tenant__security_events_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/tenants/{tenant}/storage-usage": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        /**
         * Report Storage Usage
         * @description Keep the latest numbers per app; apps of other tenants are ignored.
         */
        readonly put: operations["report_storage_usage_internal_v1_tenants__tenant__storage_usage_put"];
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/internal/v1/tenants/{tenant}/usage": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly get?: never;
        readonly put?: never;
        /**
         * Report Usage
         * @description Upsert daily aggregates (idempotent: the latest report for a day wins).
         */
        readonly post: operations["report_usage_internal_v1_tenants__tenant__usage_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/readyz": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Readyz
         * @description The database answers and is not behind the erasure journal; otherwise 503.
         */
        readonly get: operations["readyz_readyz_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/scim/v2/Groups": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * List Groups
         * @description List groups (``displayName eq`` / ``externalId eq`` filters).
         */
        readonly get: operations["list_groups_scim_v2_Groups_get"];
        readonly put?: never;
        /**
         * Create Group
         * @description Create a team.
         */
        readonly post: operations["create_group_scim_v2_Groups_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/scim/v2/Groups/{group_id}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Get Group
         * @description One group.
         */
        readonly get: operations["get_group_scim_v2_Groups__group_id__get"];
        /**
         * Replace Group
         * @description Replace display name and members (removed members are movers).
         */
        readonly put: operations["replace_group_scim_v2_Groups__group_id__put"];
        readonly post?: never;
        /**
         * Delete Group
         * @description Delete a team: every member becomes a mover for the team's items.
         */
        readonly delete: operations["delete_group_scim_v2_Groups__group_id__delete"];
        readonly options?: never;
        readonly head?: never;
        /**
         * Patch Group
         * @description PATCH members (add/remove/replace) or displayName.
         */
        readonly patch: operations["patch_group_scim_v2_Groups__group_id__patch"];
        readonly trace?: never;
    };
    readonly "/scim/v2/ServiceProviderConfig": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Service Provider Config
         * @description Capabilities of this SCIM endpoint.
         */
        readonly get: operations["service_provider_config_scim_v2_ServiceProviderConfig_get"];
        readonly put?: never;
        readonly post?: never;
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/scim/v2/Users": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * List Users
         * @description List users (``userName eq`` / ``externalId eq`` filters).
         */
        readonly get: operations["list_users_scim_v2_Users_get"];
        readonly put?: never;
        /**
         * Create User
         * @description Provision a user (joiner).
         */
        readonly post: operations["create_user_scim_v2_Users_post"];
        readonly delete?: never;
        readonly options?: never;
        readonly head?: never;
        readonly patch?: never;
        readonly trace?: never;
    };
    readonly "/scim/v2/Users/{user_id}": {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        /**
         * Get User
         * @description One user.
         */
        readonly get: operations["get_user_scim_v2_Users__user_id__get"];
        /**
         * Replace User
         * @description Replace user attributes.
         */
        readonly put: operations["replace_user_scim_v2_Users__user_id__put"];
        readonly post?: never;
        /**
         * Delete User
         * @description Deprovision: the principal is deactivated (kept for history), handover starts.
         */
        readonly delete: operations["delete_user_scim_v2_Users__user_id__delete"];
        readonly options?: never;
        readonly head?: never;
        /**
         * Patch User
         * @description PATCH user (``replace`` of attributes, notably ``active``).
         */
        readonly patch: operations["patch_user_scim_v2_Users__user_id__patch"];
        readonly trace?: never;
    };
}
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        /**
         * AcceptedOut
         * @description Number of accepted entries.
         */
        readonly AcceptedOut: {
            /** Accepted */
            readonly accepted: number;
        };
        /**
         * AccessSimulationIn
         * @description Simulate a user's access to an app (no call is made).
         */
        readonly AccessSimulationIn: {
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            /** Arguments */
            readonly arguments?: {
                readonly [key: string]: {
                    readonly [key: string]: unknown;
                };
            };
            /** Release Id */
            readonly release_id?: string | null;
            /** Scopes */
            readonly scopes?: readonly string[] | null;
            /** Sub */
            readonly sub: string;
        };
        /**
         * AccessSimulationOut
         * @description What the gateway would decide for this user and release.
         */
        readonly AccessSimulationOut: {
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            /** Decisions */
            readonly decisions: readonly components["schemas"]["ScopeDecisionOut"][];
            /** Display Name */
            readonly display_name: string | null;
            /** Groups */
            readonly groups: readonly string[];
            /** Notes */
            readonly notes: readonly string[];
            /** Qualification */
            readonly qualification: string;
            /**
             * Release Id
             * Format: uuid
             */
            readonly release_id: string;
            /** Roles */
            readonly roles: readonly string[];
            /** Session Label Ceiling */
            readonly session_label_ceiling: string;
            /** Sinks */
            readonly sinks: readonly components["schemas"]["SinkCheckOut"][];
            /** Sub */
            readonly sub: string;
            /** Visibility Reason */
            readonly visibility_reason: string;
            /** Visible */
            readonly visible: boolean;
        };
        /**
         * AccountableChoiceOut
         * @description The accountable person now in place.
         */
        readonly AccountableChoiceOut: {
            /** Accountable */
            readonly accountable: string;
        };
        /**
         * AdditionalRuleOut
         * @description One additional rule with its entry.
         */
        readonly AdditionalRuleOut: {
            readonly entry: components["schemas"]["RuleEntryOut"];
            /** Known */
            readonly known: boolean;
            readonly when: components["schemas"]["ApprovalBecauseOut"];
        };
        /**
         * AgreementIn
         * @description Reference of the works agreement that settles the item.
         */
        readonly AgreementIn: {
            /** Agreement Ref */
            readonly agreement_ref: string;
            /**
             * Note
             * @default
             */
            readonly note?: string;
        };
        /**
         * AppAccessOut
         * @description Who can reach an app and what its sources require.
         */
        readonly AppAccessOut: {
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            /** Author Level */
            readonly author_level: string | null;
            /** Data Class */
            readonly data_class: string | null;
            /** Groups */
            readonly groups: readonly string[];
            /** Label Ceiling */
            readonly label_ceiling: string;
            /** Name */
            readonly name: string;
            /** Reach */
            readonly reach: string;
            /** Required Groups */
            readonly required_groups: {
                readonly [key: string]: readonly string[];
            };
            /** Scopes */
            readonly scopes?: readonly string[];
            /** Slug */
            readonly slug: string;
            /** Team */
            readonly team: string;
            /** Testgroup Size */
            readonly testgroup_size: number;
            /** Tier */
            readonly tier: string | null;
        };
        /**
         * AppCatalogEntryOut
         * @description One app of a catalog.
         */
        readonly AppCatalogEntryOut: {
            /** Categories */
            readonly categories: readonly string[];
            /** Description */
            readonly description: string;
            /** Icon */
            readonly icon: string | null;
            /** Id */
            readonly id: string;
            /**
             * License
             * @default included
             * @enum {string}
             */
            readonly license?: "included" | "commercial";
            /** Name */
            readonly name: string;
            readonly requires: components["schemas"]["AppCatalogRequirementsOut"];
            /** Sha256 */
            readonly sha256: string;
            /** Size */
            readonly size: number;
            /** Summary */
            readonly summary: string;
            /** Taken Over */
            readonly taken_over: readonly components["schemas"]["AppCatalogTakenOverOut"][];
            /** Vendor */
            readonly vendor: string;
            /** Vendor Contact */
            readonly vendor_contact?: string | null;
            /** Version */
            readonly version: string;
        };
        /**
         * AppCatalogImportOut
         * @description Result of taking an app over or of an update, with the recorded origin.
         */
        readonly AppCatalogImportOut: {
            readonly app?: components["schemas"]["AppOut"] | null;
            /** Commit Sha */
            readonly commit_sha: string;
            /** Draft */
            readonly draft: string;
            /** Entry */
            readonly entry: string;
            /** Files Added */
            readonly files_added: number;
            /** Files Removed */
            readonly files_removed: number;
            /** Files Replaced */
            readonly files_replaced: number;
            /** Fixes */
            readonly fixes: readonly components["schemas"]["FixHintOut"][];
            /**
             * Import Id
             * Format: uuid
             */
            readonly import_id: string;
            /** Manifest Generated */
            readonly manifest_generated: boolean;
            readonly origin: components["schemas"]["AppCatalogOriginOut"];
            readonly report: components["schemas"]["CheckReportOut"];
        };
        /**
         * AppCatalogInstallIn
         * @description The team the new app belongs to and, optionally, another name.
         */
        readonly AppCatalogInstallIn: {
            /** Name */
            readonly name?: string | null;
            /** Team */
            readonly team: string;
        };
        /**
         * AppCatalogListOut
         * @description Every catalog source with its apps.
         */
        readonly AppCatalogListOut: {
            /** Catalogs */
            readonly catalogs: readonly components["schemas"]["AppCatalogOut"][];
        };
        /**
         * AppCatalogOriginOut
         * @description Where an app came from; ``modified`` refers to the asked commit (default: the draft).
         */
        readonly AppCatalogOriginOut: {
            /** Base Commit */
            readonly base_commit: string;
            /** Bundle Sha256 */
            readonly bundle_sha256: string;
            /** Catalog Id */
            readonly catalog_id: string;
            /** Catalog Name */
            readonly catalog_name: string;
            /** Entry Id */
            readonly entry_id: string;
            /** Latest Version */
            readonly latest_version: string | null;
            /** Modified */
            readonly modified: boolean;
            /** Update Available */
            readonly update_available: boolean;
            /** Version */
            readonly version: string;
        };
        /**
         * AppCatalogOut
         * @description One catalog source; ``available`` is false when its index cannot be read.
         */
        readonly AppCatalogOut: {
            /** Apps */
            readonly apps: readonly components["schemas"]["AppCatalogEntryOut"][];
            /** Available */
            readonly available: boolean;
            /** Fetch Problem */
            readonly fetch_problem?: string | null;
            /** Id */
            readonly id: string | null;
            /** Key */
            readonly key: string;
            /** Key Id */
            readonly key_id?: string | null;
            /**
             * Kind
             * @enum {string}
             */
            readonly kind: "builtin" | "remote";
            /** Name */
            readonly name: string;
            /** Problem */
            readonly problem: string | null;
            /** Publisher */
            readonly publisher: string | null;
            /** Received Via */
            readonly received_via?: string | null;
            /** Serial */
            readonly serial?: number | null;
            /** Signed By */
            readonly signed_by?: string | null;
            /** Trust */
            readonly trust?: ("image" | "signature") | null;
            /** Url */
            readonly url?: string | null;
            /** Verified At */
            readonly verified_at?: string | null;
        };
        /**
         * AppCatalogRequirementsOut
         * @description What an app needs from the platform (derived from its manifest).
         */
        readonly AppCatalogRequirementsOut: {
            /** Connectors */
            readonly connectors: {
                readonly [key: string]: readonly string[];
            };
            /** Data Classes */
            readonly data_classes: readonly string[];
            /** Egress */
            readonly egress: readonly string[];
            /** Exports */
            readonly exports: readonly string[];
            /** Flow */
            readonly flow: readonly string[];
            /** Media */
            readonly media: readonly string[];
            /** Models */
            readonly models: readonly string[];
            /** Personal Data */
            readonly personal_data: boolean;
            /** Views */
            readonly views: readonly string[];
        };
        /**
         * AppCatalogSourceStatusOut
         * @description A configured source: its trust, its last good copy and its last problem.
         */
        readonly AppCatalogSourceStatusOut: {
            /** Apps */
            readonly apps: number;
            /** Available */
            readonly available: boolean;
            /** Catalog Id */
            readonly catalog_id: string | null;
            /** Checked At */
            readonly checked_at: string | null;
            /** Fetch Problem */
            readonly fetch_problem: string | null;
            /** Key */
            readonly key: string;
            /** Key Ids */
            readonly key_ids: readonly string[];
            /** License Key */
            readonly license_key: boolean;
            /** Next Fetch At */
            readonly next_fetch_at: string | null;
            /** Private Network */
            readonly private_network: boolean;
            /** Problem */
            readonly problem: string | null;
            /** Problem At */
            readonly problem_at: string | null;
            /** Publisher */
            readonly publisher: string;
            /** Received Via */
            readonly received_via: string | null;
            /** Requested At */
            readonly requested_at: string | null;
            /** Serial */
            readonly serial: number | null;
            /** Signed With */
            readonly signed_with: string | null;
            /** Title */
            readonly title: string;
            /** Url */
            readonly url: string | null;
            /** Verified At */
            readonly verified_at: string | null;
        };
        /**
         * AppCatalogTakenOverOut
         * @description An app of the caller taken over from this entry.
         */
        readonly AppCatalogTakenOverOut: {
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            /** App Name */
            readonly app_name: string;
            /** Update Available */
            readonly update_available: boolean;
            /** Version */
            readonly version: string;
        };
        /**
         * AppCreate
         * @description Create an app (empty starter or with initial files).
         */
        readonly AppCreate: {
            /**
             * Description
             * @default
             */
            readonly description?: string;
            /** Files */
            readonly files?: readonly components["schemas"]["FileIn"][] | null;
            /** Name */
            readonly name: string;
            /** Slug */
            readonly slug: string;
            /** Team */
            readonly team: string;
            /**
             * Via
             * @default api
             * @enum {string}
             */
            readonly via?: "ui" | "cli" | "builder" | "api";
        };
        /**
         * AppFlowLinksOut
         * @description The links of one release of one app.
         */
        readonly AppFlowLinksOut: {
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            /** Links */
            readonly links: readonly components["schemas"]["FlowLinkOut"][];
            /** Manifest Only */
            readonly manifest_only: boolean;
            /** Name */
            readonly name: string;
            /** Release Id */
            readonly release_id: string | null;
            /** Release Number */
            readonly release_number: number | null;
            /** Slug */
            readonly slug: string;
        };
        /**
         * AppFlowsOut
         * @description Information flows of one app (current release).
         */
        readonly AppFlowsOut: {
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            /** Label Ceiling */
            readonly label_ceiling: string;
            /** Name */
            readonly name: string;
            /** Release Id */
            readonly release_id: string | null;
            /** Sinks */
            readonly sinks: readonly components["schemas"]["FlowSinkOut"][];
            /** Slug */
            readonly slug: string;
            /** Sources */
            readonly sources: readonly components["schemas"]["FlowSourceOut"][];
            /** Warnings */
            readonly warnings: readonly string[];
        };
        /**
         * AppOut
         * @description An app.
         */
        readonly AppOut: {
            /**
             * Audit Relevant Forced
             * @default false
             */
            readonly audit_relevant_forced?: boolean;
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /** Criticality */
            readonly criticality: string;
            /** Current Release Id */
            readonly current_release_id: string | null;
            /** Data Class */
            readonly data_class: string | null;
            /** Description */
            readonly description: string;
            /** Emergency Contact */
            readonly emergency_contact: string | null;
            /** Forked From App Id */
            readonly forked_from_app_id: string | null;
            /**
             * Freeze Reasons
             * @default []
             */
            readonly freeze_reasons?: readonly string[];
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Last Used At */
            readonly last_used_at: string | null;
            /** Name */
            readonly name: string;
            /** Next Recert Due At */
            readonly next_recert_due_at: string | null;
            /** Reach */
            readonly reach: string;
            /** Seasonal */
            readonly seasonal: boolean;
            /** Slug */
            readonly slug: string;
            /** State */
            readonly state: string;
            /** Team */
            readonly team: string;
            /** Tier */
            readonly tier: string | null;
        };
        /**
         * AppPatch
         * @description Mutable app metadata outside the manifest.
         */
        readonly AppPatch: {
            /** Emergency Contact */
            readonly emergency_contact?: string | null;
        };
        /** AppPeopleIn */
        readonly AppPeopleIn: {
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            /** Ref */
            readonly ref?: string | null;
            /** Search */
            readonly search?: string | null;
            /** Subs */
            readonly subs?: readonly string[] | null;
        };
        /**
         * ApplyFixesIn
         * @description Fix ids from the report of the upload.
         */
        readonly ApplyFixesIn: {
            /** Fix Ids */
            readonly fix_ids: readonly string[];
            /** Message */
            readonly message?: string | null;
        };
        /**
         * ApplyResultOut
         * @description Result of applying one configuration document.
         */
        readonly ApplyResultOut: {
            /** Change Id */
            readonly change_id: string | null;
            /** Changed */
            readonly changed: boolean;
            /** Collection */
            readonly collection: string;
            /** Diff */
            readonly diff: string;
            /** Name */
            readonly name: string;
            /**
             * Status
             * @enum {string}
             */
            readonly status: "applied" | "unchanged" | "dry_run" | "pending_confirmation";
        };
        /**
         * ApprovalBecauseOut
         * @description The condition of the additional rule that asked for an entry.
         */
        readonly ApprovalBecauseOut: {
            /** Id */
            readonly id: string;
            /**
             * Kind
             * @enum {string}
             */
            readonly kind: "connection" | "data_source" | "target" | "team";
        };
        /**
         * ApprovalEntryOut
         * @description One decision a version needs; any one of ``alternatives`` gives it (ADR-0109).
         */
        readonly ApprovalEntryOut: {
            /** Alternatives */
            readonly alternatives: readonly components["schemas"]["ApproverOut"][];
            readonly because?: components["schemas"]["ApprovalBecauseOut"] | null;
            /** Key */
            readonly key: string;
            /**
             * Origin
             * @enum {string}
             */
            readonly origin: "preset" | "rule" | "additional" | "egress" | "works_council";
        };
        /**
         * ApprovalOut
         * @description Who approves a version, and when: what the author reads before submitting.
         */
        readonly ApprovalOut: {
            /** Days */
            readonly days: number;
            /** Distinct People */
            readonly distinct_people: boolean;
            /** Entries */
            readonly entries: readonly components["schemas"]["ApprovalEntryOut"][];
            /**
             * Reason
             * @enum {string}
             */
            readonly reason: "harmless" | "unchanged" | "rule" | "required" | "import" | "service_account" | "owed" | "rejected";
            /** Rules Version */
            readonly rules_version: number;
            /**
             * When
             * @enum {string}
             */
            readonly when: "none" | "live_first" | "before_use";
        };
        /**
         * ApprovalRuleOptionsOut
         * @description What the editor offers. People are searched with ``GET /admin/users?active=true&q=``.
         */
        readonly ApprovalRuleOptionsOut: {
            /** Connections */
            readonly connections: readonly components["schemas"]["RuleOptionOut"][];
            /** Data Sources */
            readonly data_sources: readonly components["schemas"]["RuleOptionOut"][];
            /**
             * Directory
             * @enum {string}
             */
            readonly directory: "ok" | "absent" | "invalid";
            /** Groups */
            readonly groups: readonly components["schemas"]["RuleOptionOut"][];
            /** Roles */
            readonly roles: readonly string[];
            /** Targets */
            readonly targets: readonly components["schemas"]["RuleOptionOut"][];
            /** Teams */
            readonly teams: readonly components["schemas"]["RuleOptionOut"][];
        };
        /**
         * ApprovalRulesOut
         * @description The rules, their effect and what needs attention.
         */
        readonly ApprovalRulesOut: {
            /** Additional */
            readonly additional: readonly components["schemas"]["AdditionalRuleOut"][];
            /** Document */
            readonly document: {
                readonly [key: string]: unknown;
            } | null;
            /**
             * Four Eyes
             * @enum {string}
             */
            readonly four_eyes: "on" | "off";
            /** Live Below */
            readonly live_below: readonly components["schemas"]["LiveBelowOut"][];
            readonly pending_change: components["schemas"]["ConfigChangeOut"] | null;
            /** Pending Document */
            readonly pending_document: {
                readonly [key: string]: unknown;
            } | null;
            /** Preset Name */
            readonly preset_name: string;
            /** Profile Rows */
            readonly profile_rows: readonly components["schemas"]["RuleRowOut"][];
            /** Rows */
            readonly rows: readonly components["schemas"]["RuleRowOut"][];
            /** Updated At */
            readonly updated_at: string | null;
            /** Updated By Name */
            readonly updated_by_name: string | null;
            /** Version */
            readonly version: number;
        };
        /**
         * ApproverOut
         * @description One of the alternatives that may decide an entry.
         *
         *     ``role`` is set for an approver role, ``label`` for a person or a group; an
         *     account id or a group id is never part of it.
         */
        readonly ApproverOut: {
            /**
             * Kind
             * @enum {string}
             */
            readonly kind: "person" | "group" | "role";
            readonly label?: components["schemas"]["NameOut"] | null;
            /** Role */
            readonly role?: string | null;
        };
        /** AssistantMembersIn */
        readonly AssistantMembersIn: {
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            /** Subs */
            readonly subs: readonly string[];
        };
        /**
         * AudienceEstimateOut
         * @description How many people an audience reaches, and their names where the caller may see them.
         *
         *     ``names_state``: ``shown`` (the list, at most 50), ``not_requested``,
         *     ``not_allowed`` (only members of the group and platform roles that list
         *     accounts see names) or ``too_many`` (the whole organisation is never listed).
         */
        readonly AudienceEstimateOut: {
            /** Count */
            readonly count: number;
            /** Names */
            readonly names: readonly string[];
            /**
             * Names State
             * @enum {string}
             */
            readonly names_state: "shown" | "not_requested" | "not_allowed" | "too_many";
        };
        /**
         * AuditRelevantIn
         * @description Force or clear the audit-relevant flag (S11).
         */
        readonly AuditRelevantIn: {
            /** Reason */
            readonly reason: string;
            /** Value */
            readonly value: boolean;
        };
        /**
         * BindingOut
         * @description One data source of the draft and the metric version it is bound to.
         */
        readonly BindingOut: {
            readonly metric: components["schemas"]["VersionRef"];
            /** Source */
            readonly source: string;
        };
        /**
         * BlockRuntimeAppOut
         * @description An app whose draft or running release has an outdated runtime.
         */
        readonly BlockRuntimeAppOut: {
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            readonly draft: components["schemas"]["BlockRuntimeStateOut"];
            /** Name */
            readonly name: string;
            readonly release: components["schemas"]["BlockRuntimeStateOut"] | null;
            /** Release Number */
            readonly release_number: number | null;
            /** Slug */
            readonly slug: string;
            /** Team */
            readonly team: string;
        };
        /**
         * BlockRuntimeChangesOut
         * @description Change lines of the runtime for one version (``Unreleased``: not yet in a version).
         */
        readonly BlockRuntimeChangesOut: {
            /** Lines */
            readonly lines: readonly string[];
            /** Version */
            readonly version: string;
        };
        /**
         * BlockRuntimeInventoryOut
         * @description Apps with an outdated runtime, and the runtime this release ships.
         */
        readonly BlockRuntimeInventoryOut: {
            /** Apps */
            readonly apps: readonly components["schemas"]["BlockRuntimeAppOut"][];
            /** Current Build */
            readonly current_build: string;
            /** Current Version */
            readonly current_version: string;
        };
        /**
         * BlockRuntimeOut
         * @description The runtime of the draft and of the running release compared with the current one.
         */
        readonly BlockRuntimeOut: {
            /** Changes */
            readonly changes: readonly components["schemas"]["BlockRuntimeChangesOut"][];
            /** Current Build */
            readonly current_build: string;
            /** Current Version */
            readonly current_version: string;
            readonly draft: components["schemas"]["BlockRuntimeStateOut"];
            /** Draft Commit */
            readonly draft_commit: string;
            /** May Upgrade */
            readonly may_upgrade: boolean;
            readonly release: components["schemas"]["BlockRuntimeStateOut"] | null;
            /** Release Number */
            readonly release_number: number | null;
        };
        /**
         * BlockRuntimeStateOut
         * @description The runtime of one version of an app.
         *
         *     ``status``: ``current`` (the runtime this release ships), ``outdated`` (an earlier
         *     vetted runtime), ``unknown`` (code in the runtime folders that matches no vetted
         *     build) or ``none`` (the app carries no runtime).
         */
        readonly BlockRuntimeStateOut: {
            /** Build */
            readonly build: string | null;
            /** Changed */
            readonly changed: readonly string[];
            /**
             * Status
             * @enum {string}
             */
            readonly status: "none" | "current" | "outdated" | "unknown";
            /** Version */
            readonly version: string | null;
        };
        /**
         * BlockRuntimeUpgradeOut
         * @description The draft commit with the current runtime and the check report after it.
         */
        readonly BlockRuntimeUpgradeOut: {
            readonly after: components["schemas"]["BlockRuntimeStateOut"];
            readonly before: components["schemas"]["BlockRuntimeStateOut"];
            /** Commit Sha */
            readonly commit_sha: string;
            /** Draft */
            readonly draft: string;
            /** Files Added */
            readonly files_added: number;
            /** Files Removed */
            readonly files_removed: number;
            /** Files Replaced */
            readonly files_replaced: number;
            readonly report: components["schemas"]["CheckReportOut"];
        };
        /** Body_import_app_api_v1_apps_import_post */
        readonly Body_import_app_api_v1_apps_import_post: {
            /** Archive */
            readonly archive?: string | null;
            /** Files */
            readonly files?: readonly string[] | null;
            /** Name */
            readonly name: string;
            /** Purpose */
            readonly purpose?: string | null;
            /** Team */
            readonly team: string;
        };
        /** Body_import_draft_api_v1_apps__app_id__drafts__draft__import_post */
        readonly Body_import_draft_api_v1_apps__app_id__drafts__draft__import_post: {
            /** Archive */
            readonly archive?: string | null;
            /** Files */
            readonly files?: readonly string[] | null;
            /** Message */
            readonly message?: string | null;
            /**
             * Mode
             * @default replace
             * @enum {string}
             */
            readonly mode?: "replace" | "merge";
        };
        /** Body_import_source_api_v1_app_catalog_sources__key__import_post */
        readonly Body_import_source_api_v1_app_catalog_sources__key__import_post: {
            /** File */
            readonly file: string;
        };
        /** Body_put_logo_api_v1_admin_branding_logo_put */
        readonly Body_put_logo_api_v1_admin_branding_logo_put: {
            /**
             * File
             * @description PNG, JPEG, WebP or SVG, at most 512 KB.
             */
            readonly file: string;
        };
        /**
         * BrandingAdminOut
         * @description Settings, the effective branding, a waiting change and the limits for the form.
         */
        readonly BrandingAdminOut: {
            /** Default Name */
            readonly default_name: string;
            /** Default Tagline */
            readonly default_tagline: string;
            readonly effective: components["schemas"]["BrandingOut"];
            /** Max Logo Bytes */
            readonly max_logo_bytes: number;
            /** Max Name Length */
            readonly max_name_length: number;
            /** Max Tagline Length */
            readonly max_tagline_length: number;
            readonly pending: components["schemas"]["BrandingPendingOut"] | null;
            readonly settings: components["schemas"]["BrandingSettingsOut"];
        };
        /**
         * BrandingIn
         * @description Name, tagline and accent colour (the logo has its own routes).
         */
        readonly BrandingIn: {
            /**
             * Accent
             * @default gold
             * @enum {string}
             */
            readonly accent?: "gold" | "blue" | "custom";
            /** Accent Custom */
            readonly accent_custom?: string | null;
            /** Name */
            readonly name?: string | null;
            /**
             * Tagline
             * @description None: default line; empty: no second line.
             */
            readonly tagline?: string | null;
            /**
             * Version
             * @description Version the change is based on; a stale one is refused (409).
             */
            readonly version?: number | null;
        };
        /**
         * BrandingOut
         * @description The branding the console shows, defaults filled in.
         */
        readonly BrandingOut: {
            /**
             * Accent
             * @enum {string}
             */
            readonly accent: "gold" | "blue" | "custom";
            /**
             * Accent Color
             * @description Fill of primary buttons in the light theme, #rrggbb.
             */
            readonly accent_color: string;
            /**
             * Accent Text
             * @description Text colour on the fill: white or ink, at least 4.5:1.
             */
            readonly accent_text: string;
            /**
             * Logo Url
             * @description Relative URL of the logo; changes with its content.
             */
            readonly logo_url: string | null;
            /** Name */
            readonly name: string;
            /**
             * Tagline
             * @description Empty: no second line under the name.
             */
            readonly tagline: string;
        };
        /**
         * BrandingPendingOut
         * @description A branding change that waits for an approval.
         */
        readonly BrandingPendingOut: {
            /**
             * Accent
             * @enum {string}
             */
            readonly accent: "gold" | "blue" | "custom";
            /** Accent Custom */
            readonly accent_custom: string | null;
            /**
             * Action
             * @enum {string}
             */
            readonly action: "update" | "logo_upload" | "logo_delete" | "reset";
            /**
             * Change Id
             * Format: uuid
             */
            readonly change_id: string;
            /** Diff */
            readonly diff: string;
            /**
             * Is Own
             * @description The caller proposed it; someone else decides while four eyes are on.
             */
            readonly is_own: boolean;
            /**
             * Logo Media Type
             * @description Type of the logo after approval.
             */
            readonly logo_media_type: string | null;
            /** Logo Size */
            readonly logo_size: number | null;
            /**
             * Logo Url
             * @description The proposed logo (administrators only) or the one that stays.
             */
            readonly logo_url: string | null;
            /**
             * Name
             * @description Name after approval (None: the product name).
             */
            readonly name: string | null;
            /**
             * Proposed At
             * Format: date-time
             */
            readonly proposed_at: string;
            /**
             * Proposed By
             * @description Display name of the proposer.
             */
            readonly proposed_by: string;
            /** Tagline */
            readonly tagline: string | null;
        };
        /**
         * BrandingSettingsOut
         * @description What an administrator set (``None``: the default applies).
         */
        readonly BrandingSettingsOut: {
            /**
             * Accent
             * @enum {string}
             */
            readonly accent: "gold" | "blue" | "custom";
            /** Accent Custom */
            readonly accent_custom: string | null;
            /** Logo Media Type */
            readonly logo_media_type: string | null;
            /** Logo Size */
            readonly logo_size: number | null;
            /** Name */
            readonly name: string | null;
            /** Tagline */
            readonly tagline: string | null;
            /** Updated At */
            readonly updated_at: string | null;
            /** Version */
            readonly version: number;
        };
        /**
         * BuilderClientDocument
         * @description A registered builder client (ADR-0008: its data ceiling never exceeds ``internal``).
         */
        readonly BuilderClientDocument: {
            /**
             * Class Ceiling
             * @enum {string}
             */
            readonly class_ceiling: "public" | "internal";
            /** Client Id */
            readonly client_id: string;
            /** Enabled */
            readonly enabled: boolean;
            /** Name */
            readonly name: string;
        };
        /**
         * BuilderClientsDocument
         * @description Builder client registrations of a tenant, also those switched off.
         */
        readonly BuilderClientsDocument: {
            /** Clients */
            readonly clients: readonly components["schemas"]["BuilderClientDocument"][];
            /** Tenant */
            readonly tenant: string;
        };
        /**
         * BundleFileOut
         * @description A file of a bundle.
         */
        readonly BundleFileOut: {
            /** Content B64 */
            readonly content_b64: string;
            /** Path */
            readonly path: string;
        };
        /**
         * CapabilityChangeOut
         * @description One capability change (``papaia_studio_core.diff.Change``).
         */
        readonly CapabilityChangeOut: {
            /** After */
            readonly after: string | null;
            /** Before */
            readonly before: string | null;
            /** Kind */
            readonly kind: string;
            /**
             * Op
             * @enum {string}
             */
            readonly op: "added" | "removed" | "changed";
            /** Subject */
            readonly subject: string;
            /**
             * Tier
             * @enum {string}
             */
            readonly tier: "G" | "T" | "H" | "K";
        };
        /**
         * CatalogAppOut
         * @description A catalog card: what a person needs to decide whether to open an app.
         *
         *     Only facts of the current release and the accountable person's display
         *     name; never the subject id, never resource names (spec section 5.3).
         */
        readonly CatalogAppOut: {
            /** Criticality */
            readonly criticality: ("low" | "medium" | "high") | null;
            /**
             * Data Class
             * @enum {string}
             */
            readonly data_class: "public" | "internal" | "partner_contact" | "personal" | "employee" | "confidential" | "special" | "professional_secret";
            /** Department */
            readonly department: string | null;
            /** Description */
            readonly description: string;
            /** Features */
            readonly features: readonly ("display" | "voice")[];
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Name */
            readonly name: string;
            readonly owner: components["schemas"]["PersonRefOut"] | null;
            /** Purpose */
            readonly purpose: string | null;
            /** Reach */
            readonly reach: string;
            /** Release Number */
            readonly release_number: number;
            /** Slug */
            readonly slug: string;
            /** State */
            readonly state: string;
            /**
             * Status
             * @enum {string}
             */
            readonly status: "private" | "testgroup" | "post_review_pending" | "reviewed" | "self_approved" | "no_approval_needed" | "rejected" | "preview";
            /** Team */
            readonly team: string;
            /**
             * Tier
             * @enum {string}
             */
            readonly tier: "G" | "T" | "H" | "K";
            /**
             * Updated At
             * Format: date-time
             */
            readonly updated_at: string;
        };
        /**
         * CatalogFacetsOut
         * @description Filter values over the apps visible to the caller.
         */
        readonly CatalogFacetsOut: {
            /** Data Classes */
            readonly data_classes: readonly ("public" | "internal" | "partner_contact" | "personal" | "employee" | "confidential" | "special" | "professional_secret")[];
            /** Data Sources */
            readonly data_sources: readonly string[];
            /** Departments */
            readonly departments: readonly string[];
            /** Purposes */
            readonly purposes: readonly string[];
            /** Teams */
            readonly teams: readonly string[];
            /** Tiers */
            readonly tiers: readonly ("G" | "T" | "H" | "K")[];
        };
        /**
         * CatalogSuggestionOut
         * @description A corrected search built from the words of the apps the caller can open.
         */
        readonly CatalogSuggestionOut: {
            /** Suggestion */
            readonly suggestion: string | null;
        };
        /**
         * CheckFindingOut
         * @description One check finding.
         */
        readonly CheckFindingOut: {
            /** Code */
            readonly code: string;
            /** Detail */
            readonly detail: string | null;
            /** File */
            readonly file: string | null;
            /** Line */
            readonly line: number | null;
            /** Message Key */
            readonly message_key: string;
            /**
             * Severity
             * @enum {string}
             */
            readonly severity: "info" | "warn" | "block";
        };
        /**
         * CheckReportOut
         * @description Check report without the SBOM.
         */
        readonly CheckReportOut: {
            /** Blocked */
            readonly blocked: boolean;
            /** Counts */
            readonly counts: {
                readonly [key: string]: number;
            };
            /** Findings */
            readonly findings: readonly components["schemas"]["CheckFindingOut"][];
        };
        /**
         * ClassCountOut
         * @description Apps per data class.
         */
        readonly ClassCountOut: {
            /** Apps */
            readonly apps: number;
            /** Data Class */
            readonly data_class: string;
        };
        /**
         * CoAuthorIn
         * @description The person to invite (account id from the people search).
         */
        readonly CoAuthorIn: {
            /** Sub */
            readonly sub: string;
        };
        /**
         * CoAuthorOut
         * @description A co-author of the app.
         */
        readonly CoAuthorOut: {
            /** Display Name */
            readonly display_name: string | null;
            /** Sub */
            readonly sub: string;
        };
        /**
         * CommitCreate
         * @description Commit changes to a draft; ``parent`` must be the current draft head.
         */
        readonly CommitCreate: {
            /** Changes */
            readonly changes: readonly components["schemas"]["FileIn"][];
            /**
             * Draft
             * @default main
             */
            readonly draft?: string;
            /** Message */
            readonly message: string;
            /** Parent */
            readonly parent: string;
            /**
             * Via
             * @default api
             * @enum {string}
             */
            readonly via?: "ui" | "cli" | "builder" | "api";
        };
        /**
         * CommitDiffOut
         * @description Changes a commit made against its parent.
         */
        readonly CommitDiffOut: {
            /** Base Commit Id */
            readonly base_commit_id: string | null;
            /** Commit Id */
            readonly commit_id: string;
            /** Files */
            readonly files: readonly components["schemas"]["FileDiffOut"][];
        };
        /**
         * CommitOut
         * @description A commit index entry. Authors are shown as trail pseudonyms.
         */
        readonly CommitOut: {
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /** Draft */
            readonly draft: string;
            /** Message */
            readonly message: string;
            /** Parent Sha */
            readonly parent_sha: string | null;
            /** Sha */
            readonly sha: string;
            /** Via */
            readonly via: string;
        };
        /**
         * ConfigChangeOut
         * @description A change waiting for (or decided by) an administrator.
         */
        readonly ConfigChangeOut: {
            /** Collection */
            readonly collection: string;
            /** Decided At */
            readonly decided_at: string | null;
            /** Decided By Name */
            readonly decided_by_name?: string | null;
            /** Decision Reason */
            readonly decision_reason?: string | null;
            /** Diff */
            readonly diff: string;
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Is Own */
            readonly is_own: boolean;
            /** Name */
            readonly name: string;
            /**
             * Proposed At
             * Format: date-time
             */
            readonly proposed_at: string;
            /** Proposed By Name */
            readonly proposed_by_name?: string | null;
            /**
             * Removal
             * @default false
             */
            readonly removal?: boolean;
            /** Status */
            readonly status: string;
            /** Waiting For */
            readonly waiting_for?: readonly ("admin" | "data_owner")[];
        };
        /**
         * ConfigDecisionIn
         * @description Reason for a decision.
         */
        readonly ConfigDecisionIn: {
            /** Reason */
            readonly reason?: string | null;
        };
        /**
         * ConfigDocumentIn
         * @description A configuration document; ``spec`` is required, the envelope fields are optional.
         */
        readonly ConfigDocumentIn: {
            /** Apiversion */
            readonly apiVersion?: string | null;
            /** Kind */
            readonly kind?: string | null;
            /** Metadata */
            readonly metadata?: {
                readonly [key: string]: unknown;
            } | null;
            /** Spec */
            readonly spec: {
                readonly [key: string]: unknown;
            };
        };
        /**
         * ConfigDocumentOut
         * @description A configuration document as it is in force.
         */
        readonly ConfigDocumentOut: {
            /** Collection */
            readonly collection: string;
            /** Content Hash */
            readonly content_hash: string;
            /** Name */
            readonly name: string;
            /** Spec */
            readonly spec: {
                readonly [key: string]: unknown;
            };
            /** Updated At */
            readonly updated_at: string | null;
            /** Version */
            readonly version: number | null;
        };
        /**
         * ConnectIn
         * @description Connect an offered source under a connector name.
         */
        readonly ConnectIn: {
            /** Data Owner */
            readonly data_owner?: string | null;
            /** Name */
            readonly name: string;
        };
        /**
         * ConnectorIn
         * @description Register or update a connector.
         */
        readonly ConnectorIn: {
            /** Audience */
            readonly audience: string;
            /**
             * Auth Mode
             * @enum {string}
             */
            readonly auth_mode: "gateway_sts" | "token_exchange" | "service_view" | "legacy_passthrough";
            /** Context Assertion */
            readonly context_assertion?: ("off" | "send") | null;
            /** Data Owner */
            readonly data_owner?: string | null;
            readonly document_classification?: components["schemas"]["DocumentClassificationIn"] | null;
            /**
             * Enabled
             * @default true
             */
            readonly enabled?: boolean;
            /** Knowledge Source */
            readonly knowledge_source?: string | null;
            /**
             * Location
             * @default local
             * @enum {string}
             */
            readonly location?: "local" | "eu" | "third_country";
            /** Name */
            readonly name: string;
            /** Origin */
            readonly origin?: string | null;
            /**
             * Processor Agreement
             * @default false
             */
            readonly processor_agreement?: boolean;
            /** Timeout Seconds */
            readonly timeout_seconds?: number | null;
            readonly token_exchange?: components["schemas"]["TokenExchangeIn"] | null;
            /**
             * Transport
             * @default streamable_http
             * @constant
             */
            readonly transport?: "streamable_http";
            /** Url */
            readonly url: string;
            /** Write Actions */
            readonly write_actions?: {
                readonly [key: string]: components["schemas"]["WriteAction"];
            } | null;
        };
        /**
         * ConnectorOptionOut
         * @description A connector with the tools the author may use.
         */
        readonly ConnectorOptionOut: {
            /** Auth Mode */
            readonly auth_mode: string;
            /** Name */
            readonly name: string;
            /** Tools */
            readonly tools: readonly components["schemas"]["ToolOptionOut"][];
        };
        /**
         * ConnectorOut
         * @description A connector.
         */
        readonly ConnectorOut: {
            /** Audience */
            readonly audience: string;
            /** Auth Mode */
            readonly auth_mode: string;
            /** Config */
            readonly config: {
                readonly [key: string]: unknown;
            };
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /** Data Owner */
            readonly data_owner?: string | null;
            /** Enabled */
            readonly enabled: boolean;
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Knowledge Source */
            readonly knowledge_source?: string | null;
            /** Location */
            readonly location: string;
            /** Name */
            readonly name: string;
            /** Origin */
            readonly origin?: string | null;
            /** Pending Change Id */
            readonly pending_change_id?: string | null;
            /** Processor Agreement */
            readonly processor_agreement: boolean;
            /**
             * State
             * @default active
             * @enum {string}
             */
            readonly state?: "active" | "pending_creation";
            /** Transport */
            readonly transport: string;
            /** Url */
            readonly url: string;
        };
        /**
         * DashboardOut
         * @description Key figures of the administration start page.
         */
        readonly DashboardOut: {
            /** Active Kill Switches */
            readonly active_kill_switches: number;
            /** Apps By State */
            readonly apps_by_state: {
                readonly [key: string]: number;
            };
            /** Apps By Tier */
            readonly apps_by_tier: {
                readonly [key: string]: number;
            };
            /** Apps Total */
            readonly apps_total: number;
            /** Drifted Tools */
            readonly drifted_tools: number;
            /** Expiring Qualifications */
            readonly expiring_qualifications: number | null;
            /** Frozen Apps */
            readonly frozen_apps: number;
            /**
             * Generated At
             * Format: date-time
             */
            readonly generated_at: string;
            /** Inactive Apps */
            readonly inactive_apps: number;
            /** Killed Apps */
            readonly killed_apps: number;
            /** Open Problem Reports */
            readonly open_problem_reports: number;
            /** Open Security Events */
            readonly open_security_events: number;
            /** Overdue Reviews */
            readonly overdue_reviews: number;
            /** Pending Config Changes */
            readonly pending_config_changes: number;
            /** Pending Policies */
            readonly pending_policies: number;
            /** Pending Reviews */
            readonly pending_reviews: number;
            /** Top Data Classes */
            readonly top_data_classes: readonly components["schemas"]["ClassCountOut"][];
            /** Unacknowledged High */
            readonly unacknowledged_high: number;
            /** Unconfirmed Kill Switches */
            readonly unconfirmed_kill_switches: number;
        };
        /**
         * DataAccessItemOut
         * @description One line of the frame bar's data-access summary.
         *
         *     ``label`` is a resource name only when the user may see the resource
         *     (spec 5.3: never reveal resource names the user cannot see).
         */
        readonly DataAccessItemOut: {
            /** Access */
            readonly access: ("read" | "write" | "delete") | null;
            /**
             * Data Class
             * @enum {string}
             */
            readonly data_class: "public" | "internal" | "partner_contact" | "personal" | "employee" | "confidential" | "special" | "professional_secret";
            /** Granted */
            readonly granted: boolean;
            /** Identity */
            readonly identity?: ("person" | "platform") | null;
            /**
             * Kind
             * @enum {string}
             */
            readonly kind: "tool" | "view" | "llm" | "store" | "export" | "egress" | "media" | "offline";
            /** Label */
            readonly label: string | null;
            /** Message Key */
            readonly message_key: string;
            /**
             * Outcome
             * @enum {string}
             */
            readonly outcome: "granted" | "granted_with_constraints" | "denied";
            /** Reason Code */
            readonly reason_code: string;
            /** Scope */
            readonly scope: string | null;
            /** With Data */
            readonly with_data: boolean;
        };
        /**
         * DataClass
         * @description Ordered data classification.
         *
         *     ``public < internal < partner_contact < personal < employee < confidential
         *     < special < professional_secret``.
         *
         *     ``employee`` covers personal data of employees (works council relevant),
         *     ``special`` is GDPR Art. 9 data and ``professional_secret`` data protected
         *     by section 203 of the German Criminal Code.
         * @enum {string}
         */
        readonly DataClass: "public" | "internal" | "partner_contact" | "personal" | "employee" | "confidential" | "special" | "professional_secret";
        /**
         * DataSheetOut
         * @description What a release does with which data, for whom.
         */
        readonly DataSheetOut: {
            /** Audience Size */
            readonly audience_size: number;
            /** Data Classes */
            readonly data_classes: readonly ("public" | "internal" | "partner_contact" | "personal" | "employee" | "confidential" | "special" | "professional_secret")[];
            /** Egress Targets */
            readonly egress_targets: readonly string[];
            /** Export Formats */
            readonly export_formats: readonly string[];
            /** Llm With Data */
            readonly llm_with_data: boolean;
            /** Personal Data */
            readonly personal_data: boolean;
            /** Purpose */
            readonly purpose: string | null;
            /** Reach */
            readonly reach: string;
            /** Retention Days */
            readonly retention_days: number | null;
            /** Sources */
            readonly sources: readonly string[];
        };
        /**
         * DataSourceIn
         * @description Where views run. Only secret references, never credentials.
         *
         *     ``kind`` decides which fields apply (ADR-0039): ``postgres`` (``dsn_ref``),
         *     ``mssql`` (``dsn`` without password plus ``credential_ref``), ``rest``
         *     (``base_url``, optional OData ``dialect``), ``file`` (``path`` relative to
         *     the operator's read-only mount, C3) and ``powerbi`` (``dataset_id``,
         *     always the person's token, C9). ``identity`` says whose rights the source
         *     applies: the platform's login (``service``), the person handed to
         *     PostgreSQL row-level security (``user_context``) or the person's own
         *     exchanged token (``user_token``).
         */
        readonly DataSourceIn: {
            /** Base Url */
            readonly base_url?: string | null;
            /** Credential Ref */
            readonly credential_ref?: string | null;
            /** Dataset Id */
            readonly dataset_id?: string | null;
            /** Decimal */
            readonly decimal?: ("," | ".") | null;
            /** Delimiter */
            readonly delimiter?: string | null;
            /** Dialect */
            readonly dialect?: ("plain" | "odata") | null;
            /** Dsn */
            readonly dsn?: string | null;
            /** Dsn Ref */
            readonly dsn_ref?: string | null;
            /**
             * Enabled
             * @default true
             */
            readonly enabled?: boolean;
            /** Encoding */
            readonly encoding?: ("utf-8" | "utf-8-sig" | "cp1252" | "latin-1") | null;
            /** Format */
            readonly format?: ("csv" | "datev_extf") | null;
            /**
             * Identity
             * @default service
             * @enum {string}
             */
            readonly identity?: "service" | "user_context" | "user_token";
            /**
             * Kind
             * @enum {string}
             */
            readonly kind: "postgres" | "mssql" | "rest" | "file" | "powerbi";
            /** Name */
            readonly name: string;
            /** Odata Version */
            readonly odata_version?: ("2" | "4") | null;
            /** Path */
            readonly path?: string | null;
            /**
             * Pool Max Size
             * @default 4
             */
            readonly pool_max_size?: number;
            /**
             * Statement Timeout Ms
             * @default 15000
             */
            readonly statement_timeout_ms?: number;
            readonly token_exchange?: components["schemas"]["TokenExchangeIn"] | null;
            readonly user_context?: components["schemas"]["UserContextIn"] | null;
            /** Workspace Id */
            readonly workspace_id?: string | null;
        };
        /**
         * DataSourceOut
         * @description A data source (references only).
         */
        readonly DataSourceOut: {
            /** Base Url */
            readonly base_url: string | null;
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /** Credential Ref */
            readonly credential_ref: string | null;
            /** Dsn Ref */
            readonly dsn_ref: string | null;
            /** Enabled */
            readonly enabled: boolean;
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /**
             * Identity
             * @default service
             */
            readonly identity?: string;
            /** Kind */
            readonly kind: string;
            /** Name */
            readonly name: string;
            /** Options */
            readonly options?: {
                readonly [key: string]: unknown;
            };
            /** Pending Change Id */
            readonly pending_change_id?: string | null;
            /** Pool Max Size */
            readonly pool_max_size: number;
            /**
             * State
             * @default active
             * @enum {string}
             */
            readonly state?: "active" | "pending_creation";
            /** Statement Timeout Ms */
            readonly statement_timeout_ms: number;
        };
        /**
         * DeputyCandidatesOut
         * @description Deputy picker answer: the app's team and at most 20 names.
         */
        readonly DeputyCandidatesOut: {
            /**
             * Current
             * @description Display name of the current deputy, if any.
             */
            readonly current: string | null;
            /** Items */
            readonly items: readonly components["schemas"]["papaia_studio_control_plane__api__schemas__DeputyCandidateOut"][];
            /** Team */
            readonly team: string;
            /** Team Display Name */
            readonly team_display_name: string;
            /**
             * Truncated
             * @description More people match; narrow the search.
             */
            readonly truncated: boolean;
        };
        /**
         * DeputyChoiceIn
         * @description The chosen person, by the handle from the candidate list.
         */
        readonly DeputyChoiceIn: {
            /** Handle */
            readonly handle: string;
        };
        /**
         * DeputyChoiceOut
         * @description The deputy now in place.
         */
        readonly DeputyChoiceOut: {
            /** Deputy */
            readonly deputy: string;
        };
        /**
         * DeputyIn
         * @description A stand-in for some approver roles during a period.
         */
        readonly DeputyIn: {
            /** Deputy Sub */
            readonly deputy_sub: string;
            /** Roles */
            readonly roles: readonly ("team_reviewer" | "data_owner" | "iso" | "dpo" | "works_council" | "named")[];
            /**
             * Valid From
             * Format: date-time
             */
            readonly valid_from: string;
            /**
             * Valid Until
             * Format: date-time
             */
            readonly valid_until: string;
        };
        /**
         * DeputyOut
         * @description A deputy entry.
         */
        readonly DeputyOut: {
            /** Deputy */
            readonly deputy: {
                readonly [key: string]: string | null;
            };
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Roles */
            readonly roles: readonly string[];
            /**
             * Valid From
             * Format: date-time
             */
            readonly valid_from: string;
            /**
             * Valid Until
             * Format: date-time
             */
            readonly valid_until: string;
        };
        /**
         * DeviceConfigOut
         * @description Configuration the gateway applies to kiosk sessions on the device.
         */
        readonly DeviceConfigOut: {
            /** Allow Export */
            readonly allow_export: boolean;
            /** Allowed App Ids */
            readonly allowed_app_ids: readonly string[];
            /**
             * Device Id
             * Format: uuid
             */
            readonly device_id: string;
            /** Idle Seconds */
            readonly idle_seconds: number;
            /**
             * Location
             * @default
             */
            readonly location?: string;
            /** Max Session Minutes */
            readonly max_session_minutes: number;
            /** Name */
            readonly name: string;
            /** Secret */
            readonly secret?: string | null;
        };
        /**
         * DiffHunkOut
         * @description A hunk of a unified diff.
         */
        readonly DiffHunkOut: {
            /** Header */
            readonly header: string;
            /** Lines */
            readonly lines: readonly components["schemas"]["DiffLineOut"][];
        };
        /**
         * DiffLineOut
         * @description One line of a hunk.
         */
        readonly DiffLineOut: {
            /**
             * Op
             * @enum {string}
             */
            readonly op: " " | "+" | "-";
            /** Text */
            readonly text: string;
        };
        /**
         * DocumentClassRuleIn
         * @description One rule: items whose attribute matches ``match`` carry at least ``class``.
         */
        readonly DocumentClassRuleIn: {
            readonly class: components["schemas"]["DataClass"];
            /** Match */
            readonly match: string;
        };
        /**
         * DocumentClassificationIn
         * @description Per-item classes from result metadata (S4, ADR-0041).
         *
         *     The item class is the maximum of the tool class and every matching rule,
         *     so a rule can raise but never lower what a tool returns.
         */
        readonly DocumentClassificationIn: {
            /** Attribute */
            readonly attribute: string;
            /**
             * Items
             * @default
             */
            readonly items?: string;
            /**
             * Match On
             * @default name
             * @enum {string}
             */
            readonly match_on?: "name" | "id";
            /** Rules */
            readonly rules: readonly components["schemas"]["DocumentClassRuleIn"][];
            /** Tools */
            readonly tools: readonly string[];
            /**
             * When Unreadable
             * @default highest_rule_class
             * @enum {string}
             */
            readonly when_unreadable?: "highest_rule_class" | "refuse";
        };
        /**
         * DraftBundleOut
         * @description All files of a draft at its head.
         */
        readonly DraftBundleOut: {
            /** Commit Id */
            readonly commit_id: string;
            /** Files */
            readonly files: readonly components["schemas"]["BundleFileOut"][];
        };
        /**
         * DraftChangeIn
         * @description One change of a CLI or builder commit (ADR-0013).
         */
        readonly DraftChangeIn: {
            /** Content B64 */
            readonly content_b64?: string | null;
            /**
             * Op
             * @enum {string}
             */
            readonly op: "put" | "delete";
            /** Path */
            readonly path: string;
            /** Sha256 */
            readonly sha256?: string | null;
        };
        /**
         * DraftCommitIn
         * @description A commit on a draft (``parent`` must be the head, else 409).
         */
        readonly DraftCommitIn: {
            /** Changes */
            readonly changes: readonly components["schemas"]["DraftChangeIn"][];
            /** Message */
            readonly message: string;
            /** Parent */
            readonly parent: string;
            /**
             * Source
             * @default api
             * @enum {string}
             */
            readonly source?: "cli" | "builder" | "ui" | "api";
        };
        /**
         * DraftCreate
         * @description Start a new draft from a commit.
         */
        readonly DraftCreate: {
            /** From Commit */
            readonly from_commit?: string | null;
            /** Name */
            readonly name: string;
        };
        /**
         * DraftDetailOut
         * @description A draft with its head commit and files (console builder and CLI, ADR-0013).
         */
        readonly DraftDetailOut: {
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            /** App Name */
            readonly app_name: string;
            /** App Slug */
            readonly app_slug: string;
            /** Commit Id */
            readonly commit_id: string;
            /** Console Url */
            readonly console_url: string | null;
            /** Files */
            readonly files: readonly components["schemas"]["DraftFileOut"][];
            /** Head Commit Id */
            readonly head_commit_id: string;
            /** Id */
            readonly id: string;
            /**
             * Updated At
             * Format: date-time
             */
            readonly updated_at: string;
        };
        /**
         * DraftFileContentOut
         * @description One file of a draft; ``content`` is set for UTF-8 text files.
         */
        readonly DraftFileContentOut: {
            /** Commit Id */
            readonly commit_id: string;
            /** Content */
            readonly content: string | null;
            /** Content B64 */
            readonly content_b64: string;
            /** Head Commit Id */
            readonly head_commit_id: string;
            /** Path */
            readonly path: string;
            /** Sha256 */
            readonly sha256: string;
            /** Size */
            readonly size: number;
        };
        /**
         * DraftFileOut
         * @description A file of a draft.
         */
        readonly DraftFileOut: {
            /** Path */
            readonly path: string;
            /** Sha256 */
            readonly sha256: string;
            /** Size */
            readonly size: number;
        };
        /**
         * DraftFilesOut
         * @description File list of a draft at its head.
         */
        readonly DraftFilesOut: {
            /** Commit Id */
            readonly commit_id: string;
            /** Files */
            readonly files: readonly components["schemas"]["DraftFileOut"][];
        };
        /**
         * DraftIn
         * @description App metadata and the files of the draft (block template, screens, manifest).
         */
        readonly DraftIn: {
            /**
             * Description
             * @default
             */
            readonly description?: string;
            /** Files */
            readonly files: readonly components["schemas"]["FileIn"][];
            /** Name */
            readonly name: string;
            /** Slug */
            readonly slug: string;
            /** Team */
            readonly team: string;
        };
        /**
         * DraftOut
         * @description A draft (branch).
         */
        readonly DraftOut: {
            /** Head Sha */
            readonly head_sha: string;
            /** Name */
            readonly name: string;
            /**
             * Updated At
             * Format: date-time
             */
            readonly updated_at: string;
        };
        /**
         * DriftReport
         * @description Drift summary of a connector.
         */
        readonly DriftReport: {
            /** Checked At */
            readonly checked_at: string | null;
            /** Connector */
            readonly connector: string;
            /** Drifted */
            readonly drifted: readonly string[];
            /** Missing */
            readonly missing: readonly string[];
        };
        /**
         * DriftReportIn
         * @description A pinned tool whose live definition no longer matches its pin.
         */
        readonly DriftReportIn: {
            /** Connector */
            readonly connector: string;
            /** Observed Definition */
            readonly observed_definition?: {
                readonly [key: string]: unknown;
            } | null;
            /** Observed Hash */
            readonly observed_hash: string | null;
            /** Pinned Hash */
            readonly pinned_hash: string;
            /** Tenant */
            readonly tenant: string;
            /** Tool */
            readonly tool: string;
        };
        /**
         * EgressOptionOut
         * @description An allowlisted egress target (no URL or recipients: those stay with the administrator).
         */
        readonly EgressOptionOut: {
            /** Allowed */
            readonly allowed: boolean;
            /**
             * Channel
             * @enum {string}
             */
            readonly channel: "workflow" | "mail" | "web_search" | "flow";
            /** Max Class */
            readonly max_class: string;
            /** Reason Code */
            readonly reason_code: string;
            /** Required Level */
            readonly required_level: string;
            /** Target */
            readonly target: string;
            /**
             * Tier
             * @enum {string}
             */
            readonly tier: "G" | "T" | "H" | "K";
        };
        /**
         * EnrolmentCodeOut
         * @description A one-time code, shown once.
         */
        readonly EnrolmentCodeOut: {
            /** Code */
            readonly code: string;
            /**
             * Expires At
             * Format: date-time
             */
            readonly expires_at: string;
        };
        /**
         * EvidenceAdminOut
         * @description A stored qualification record (no scores; spec 6.1).
         */
        readonly EvidenceAdminOut: {
            /**
             * Achieved At
             * Format: date-time
             */
            readonly achieved_at: string;
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Level */
            readonly level: string;
            /** Module Version */
            readonly module_version: string | null;
            /** Revoked At */
            readonly revoked_at: string | null;
            /** Signature Valid */
            readonly signature_valid: boolean;
            /** Source */
            readonly source: string;
            /** Valid Until */
            readonly valid_until: string | null;
        };
        /**
         * EvidenceImport
         * @description JSON import.
         */
        readonly EvidenceImport: {
            /** Records */
            readonly records: readonly components["schemas"]["EvidenceIn"][];
        };
        /**
         * EvidenceIn
         * @description One evidence record (JSON import).
         */
        readonly EvidenceIn: {
            /**
             * Achieved At
             * Format: date-time
             */
            readonly achieved_at: string;
            /** Level */
            readonly level: string;
            /** Module Version */
            readonly module_version?: string | null;
            /**
             * Source
             * @default lms
             * @enum {string}
             */
            readonly source?: "lms" | "admin_import" | "idp_group";
            /** Sub */
            readonly sub: string;
            /** Valid Until */
            readonly valid_until?: string | null;
        };
        /**
         * ExportOptionOut
         * @description A server-side export format.
         */
        readonly ExportOptionOut: {
            /** Allowed */
            readonly allowed: boolean;
            /**
             * Format
             * @enum {string}
             */
            readonly format: "xlsx" | "csv" | "pdf";
            /** Reason Code */
            readonly reason_code: string;
            /** Required Level */
            readonly required_level: string;
            /**
             * Tier
             * @enum {string}
             */
            readonly tier: "G" | "T" | "H" | "K";
        };
        /**
         * FetchJobOut
         * @description A source to fetch: address, trust and what is stored already.
         */
        readonly FetchJobOut: {
            /** Etag */
            readonly etag: string | null;
            /** Keys */
            readonly keys: readonly {
                readonly [key: string]: unknown;
            }[];
            /** Known */
            readonly known: readonly string[];
            /** License Key Ref */
            readonly license_key_ref: string | null;
            /** Max Bytes */
            readonly max_bytes: number;
            /** Private Network */
            readonly private_network: boolean;
            /** Publisher */
            readonly publisher: string;
            /** Source */
            readonly source: string;
            /** Tenant */
            readonly tenant: string;
            /** Url */
            readonly url: string;
        };
        /**
         * FileAggregateIn
         * @description An aggregate over one column of a file view.
         */
        readonly FileAggregateIn: {
            /** Column */
            readonly column: string;
            /**
             * Fn
             * @enum {string}
             */
            readonly fn: "sum" | "count" | "avg" | "min" | "max";
        };
        /**
         * FileChangeOut
         * @description A file that differs between two versions.
         */
        readonly FileChangeOut: {
            /**
             * Op
             * @enum {string}
             */
            readonly op: "added" | "removed" | "changed";
            /** Path */
            readonly path: string;
        };
        /**
         * FileDiffOut
         * @description Diff of one file.
         */
        readonly FileDiffOut: {
            /** Binary */
            readonly binary: boolean;
            /** Hunks */
            readonly hunks: readonly components["schemas"]["DiffHunkOut"][];
            /** Path */
            readonly path: string;
            /**
             * Status
             * @enum {string}
             */
            readonly status: "added" | "removed" | "modified";
        };
        /**
         * FileFilterIn
         * @description A column of a file view compared for equality with one view parameter.
         */
        readonly FileFilterIn: {
            /** Column */
            readonly column: string;
            /** Param */
            readonly param: string;
        };
        /**
         * FileIn
         * @description A file in a commit; ``content_base64=null`` deletes it.
         */
        readonly FileIn: {
            /** Content Base64 */
            readonly content_base64: string | null;
            /** Path */
            readonly path: string;
        };
        /**
         * FileListOut
         * @description Files of a commit.
         */
        readonly FileListOut: {
            /** Commit */
            readonly commit: string;
            /** Files */
            readonly files: {
                readonly [key: string]: number;
            };
        };
        /**
         * FileOut
         * @description One file of a commit.
         */
        readonly FileOut: {
            /** Content Base64 */
            readonly content_base64: string;
            /** Path */
            readonly path: string;
        };
        /**
         * FileSafetyIn
         * @description The gateway's handling of picked files; unknown fields of a newer gateway are ignored.
         */
        readonly FileSafetyIn: {
            /** Kinds */
            readonly kinds: readonly string[];
            /** Max Bytes */
            readonly max_bytes: number;
            /** Scanner */
            readonly scanner?: string | null;
            /**
             * Scanner Required
             * @default false
             */
            readonly scanner_required?: boolean;
        };
        /**
         * FileViewIn
         * @description Declarative view over a CSV or DATEV file (C3): no query language.
         */
        readonly FileViewIn: {
            /** Aggregates */
            readonly aggregates?: readonly components["schemas"]["FileAggregateIn"][];
            /** Columns */
            readonly columns: readonly string[];
            /** Filters */
            readonly filters?: readonly components["schemas"]["FileFilterIn"][];
            /** Group By */
            readonly group_by?: readonly string[];
        };
        /**
         * FixHintOut
         * @description One proposed fix; ``patch`` is a unified diff for automatic fixes.
         */
        readonly FixHintOut: {
            /** Adds Files */
            readonly adds_files?: readonly string[];
            /** Code */
            readonly code: string;
            /** Explain Key */
            readonly explain_key: string;
            /** File */
            readonly file: string | null;
            /** Id */
            readonly id: string;
            /**
             * Kind
             * @enum {string}
             */
            readonly kind: "auto" | "guided";
            /** Line */
            readonly line: number | null;
            /** Patch */
            readonly patch: string | null;
            /** Snippet */
            readonly snippet?: string | null;
            /** Title Key */
            readonly title_key: string;
        };
        /**
         * FlowDeclineIn
         * @description What the person who asked reads; optional for a gateway of an older version.
         */
        readonly FlowDeclineIn: {
            /** Reason */
            readonly reason?: string | null;
        };
        /**
         * FlowDeclinedOut
         * @description The last answer to the asserted person's own request was no.
         */
        readonly FlowDeclinedOut: {
            /**
             * Closed At
             * Format: date-time
             */
            readonly closed_at: string;
            /** Expired */
            readonly expired: boolean;
            /** Reason */
            readonly reason: string | null;
            /** Workflow */
            readonly workflow: string;
        };
        /**
         * FlowEnableIn
         * @description A process to enable; the gateway takes the title from Flow, never from the client.
         */
        readonly FlowEnableIn: {
            /** Title */
            readonly title: string;
            /** Workflow */
            readonly workflow: string;
        };
        /**
         * FlowEnableOut
         * @description The request waits for the administration.
         */
        readonly FlowEnableOut: {
            /**
             * State
             * @default requested
             * @constant
             */
            readonly state?: "requested";
        };
        /**
         * FlowEnableRequestOut
         * @description An open request as the administration sees it.
         */
        readonly FlowEnableRequestOut: {
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Requested By */
            readonly requested_by: string | null;
            /** Title */
            readonly title: string;
            /** Workflow */
            readonly workflow: string;
        };
        /**
         * FlowEnableRequestsOut
         * @description Open requests, newest first.
         */
        readonly FlowEnableRequestsOut: {
            /** Items */
            readonly items: readonly components["schemas"]["FlowEnableRequestOut"][];
        };
        /**
         * FlowLinkFieldOut
         * @description One value that crosses.
         */
        readonly FlowLinkFieldOut: {
            /** Column */
            readonly column: string | null;
            /** Label */
            readonly label: string | null;
            /** Name */
            readonly name: string;
            /**
             * Source
             * @enum {string}
             */
            readonly source: "column" | "typed" | "link" | "person";
        };
        /**
         * FlowLinkOut
         * @description One link between an app and Flow.
         */
        readonly FlowLinkOut: {
            /**
             * Direction
             * @enum {string}
             */
            readonly direction: "app_starts" | "flow_uses";
            /** Enabled */
            readonly enabled: boolean;
            /** Fields */
            readonly fields: readonly components["schemas"]["FlowLinkFieldOut"][];
            /**
             * Kind
             * @enum {string}
             */
            readonly kind: "start" | "handover" | "step_handover" | "runs" | "assign" | "task";
            /** Max Class */
            readonly max_class: string | null;
            /** Mode */
            readonly mode: string | null;
            /** Reads Runs */
            readonly reads_runs: boolean;
            /**
             * Runs As
             * @enum {string}
             */
            readonly runs_as: "person" | "run_person" | "assignee";
            /** Step */
            readonly step: string | null;
            /** Table */
            readonly table: string | null;
            /** Table Class */
            readonly table_class: string | null;
            /** Target */
            readonly target: string | null;
            /** Workflow */
            readonly workflow: string | null;
        };
        /**
         * FlowObservationBatch
         * @description Batch of flow observations.
         */
        readonly FlowObservationBatch: {
            /** Observations */
            readonly observations: readonly components["schemas"]["FlowObservationIn"][];
        };
        /**
         * FlowObservationIn
         * @description Daily counts of labelled data reaching one sink of one app.
         */
        readonly FlowObservationIn: {
            /** Allowed */
            readonly allowed: number;
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            /**
             * Day
             * Format: date
             */
            readonly day: string;
            /** Denied */
            readonly denied: number;
            /** Release Id */
            readonly release_id?: string | null;
            /**
             * Sink
             * @enum {string}
             */
            readonly sink: "store" | "llm" | "export" | "egress" | "share";
            /** Source Class */
            readonly source_class: string;
            /**
             * Target
             * @default
             */
            readonly target?: string;
        };
        /**
         * FlowRequestedOut
         * @description Workflows with an open request, without who asked, and the person's own declined ones.
         */
        readonly FlowRequestedOut: {
            /** Declined */
            readonly declined: readonly components["schemas"]["FlowDeclinedOut"][];
            /** Workflows */
            readonly workflows: readonly string[];
        };
        /**
         * FlowRunIn
         * @description A run the asserted person started from an app.
         */
        readonly FlowRunIn: {
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            /** Run Id */
            readonly run_id: string;
            /** Target */
            readonly target: string;
        };
        /**
         * FlowRunOut
         * @description One of the asserted person's runs; its state is only in Flow.
         */
        readonly FlowRunOut: {
            /** Run Id */
            readonly run_id: string;
            /**
             * Started At
             * Format: date-time
             */
            readonly started_at: string;
        };
        /**
         * FlowRunsOut
         * @description The person's runs of one app and target, newest first.
         */
        readonly FlowRunsOut: {
            /** Items */
            readonly items: readonly components["schemas"]["FlowRunOut"][];
        };
        /**
         * FlowSinkOut
         * @description A sink with its policy for the app's highest label.
         */
        readonly FlowSinkOut: {
            /** Allowed */
            readonly allowed: boolean;
            /** Max Class In */
            readonly max_class_in: string;
            /** Note */
            readonly note: string | null;
            /** Obligations */
            readonly obligations: readonly string[];
            readonly observed: components["schemas"]["ObservedOut"];
            /** Reason Code */
            readonly reason_code: string;
            /** Scope */
            readonly scope: string | null;
            /** Sink */
            readonly sink: string;
            /**
             * Status
             * @enum {string}
             */
            readonly status: "ok" | "blocked_by_policy" | "violation";
            /** Target */
            readonly target: string;
        };
        /**
         * FlowSourceOut
         * @description A declared data source with its class and whom the downstream system sees.
         */
        readonly FlowSourceOut: {
            /** Auth Mode */
            readonly auth_mode?: string | null;
            /** Data Class */
            readonly data_class: string;
            /** Downstream Identity */
            readonly downstream_identity?: ("user" | "service") | null;
            /** Kind */
            readonly kind: string;
            /** Scope */
            readonly scope: string;
        };
        /**
         * ForkCreate
         * @description Fork an app (code only).
         */
        readonly ForkCreate: {
            /** Name */
            readonly name: string;
            /** Slug */
            readonly slug: string;
            /** Team */
            readonly team: string;
            /**
             * Via
             * @default api
             * @enum {string}
             */
            readonly via?: "ui" | "cli" | "builder" | "api";
        };
        /**
         * FourEyesOut
         * @description The platform four-eyes setting in effect and where it comes from.
         */
        readonly FourEyesOut: {
            /**
             * Source
             * @enum {string}
             */
            readonly source: "kritis" | "catalog" | "standalone" | "unavailable";
            /**
             * Value
             * @enum {string}
             */
            readonly value: "on" | "off";
        };
        /**
         * FramePolicyOut
         * @description How the shell must frame the app (spec section 3).
         */
        readonly FramePolicyOut: {
            /** Allow */
            readonly allow: string;
            /** Csp Connect Src */
            readonly csp_connect_src: string;
            /**
             * Network
             * @constant
             */
            readonly network: "none";
            /** Referrer Policy */
            readonly referrer_policy: string;
            /** Sandbox */
            readonly sandbox: string;
        };
        /**
         * GrantQualificationIn
         * @description Record evidence for a person (administrator import).
         */
        readonly GrantQualificationIn: {
            /** Level */
            readonly level: string;
            /** Note */
            readonly note: string;
            /** Valid Until */
            readonly valid_until?: string | null;
        };
        /**
         * GroupAppOut
         * @description What a member of the group may do in one app, and why.
         */
        readonly GroupAppOut: {
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            /** Decisions */
            readonly decisions: readonly components["schemas"]["ScopeDecisionOut"][];
            /** Denied */
            readonly denied: number;
            /** Granted */
            readonly granted: number;
            /** Name */
            readonly name: string;
            /**
             * Release Id
             * Format: uuid
             */
            readonly release_id: string;
            /** Session Label Ceiling */
            readonly session_label_ceiling: string;
            /** Slug */
            readonly slug: string;
            /** Visibility Reason */
            readonly visibility_reason: string;
            /** Visible */
            readonly visible: boolean;
        };
        /**
         * GroupSimulationIn
         * @description Simulate a member of these groups and roles across every live app (no call is made).
         */
        readonly GroupSimulationIn: {
            /** App Ids */
            readonly app_ids?: readonly string[] | null;
            /** Groups */
            readonly groups?: readonly string[];
            /** Roles */
            readonly roles?: readonly string[];
        };
        /**
         * GroupSimulationOut
         * @description Per app: may a member of the group open it, which scopes are granted and why not.
         */
        readonly GroupSimulationOut: {
            /** Apps */
            readonly apps: readonly components["schemas"]["GroupAppOut"][];
            /** Groups */
            readonly groups: readonly string[];
            /** Notes */
            readonly notes: readonly string[];
            /** Roles */
            readonly roles: readonly string[];
        };
        /** HTTPValidationError */
        readonly HTTPValidationError: {
            /** Detail */
            readonly detail?: readonly components["schemas"]["ValidationError"][];
        };
        /**
         * HandoverBannerOut
         * @description Where a draft came from: analysis, dataset and metrics in Data, and the way back.
         */
        readonly HandoverBannerOut: {
            readonly analysis: components["schemas"]["VersionRef"];
            /** Bindings */
            readonly bindings: readonly components["schemas"]["BindingOut"][];
            readonly dataset: components["schemas"]["VersionRef"];
            /** From */
            readonly from: string;
            /** Metrics */
            readonly metrics: number;
            /** Return Url */
            readonly return_url: string;
            /** Title */
            readonly title: string;
        };
        /**
         * HandoverComplete
         * @description New owners.
         */
        readonly HandoverComplete: {
            /** Accountable */
            readonly accountable: string;
            /** Deputy */
            readonly deputy?: string | null;
        };
        /**
         * HandoverOut
         * @description A handover task (the trigger is not exposed).
         */
        readonly HandoverOut: {
            /** App Id */
            readonly app_id: string | null;
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /**
             * Deadline
             * Format: date-time
             */
            readonly deadline: string;
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Legacy Tool Id */
            readonly legacy_tool_id: string | null;
            /** Status */
            readonly status: string;
            /** Team */
            readonly team: string;
        };
        /**
         * HomeScreenOut
         * @description How the app looks on a home screen (ADR-0105).
         */
        readonly HomeScreenOut: {
            /** Color */
            readonly color: string;
            /** Icon */
            readonly icon: string;
            /** Name */
            readonly name: string;
        };
        /**
         * ImpactOut
         * @description Impact preview.
         */
        readonly ImpactOut: {
            /** Apps */
            readonly apps: number;
            /** High Criticality Apps */
            readonly high_criticality_apps: readonly string[];
            /** Users */
            readonly users: number | null;
        };
        /**
         * ImportResult
         * @description Number of imported records.
         */
        readonly ImportResult: {
            /** Imported */
            readonly imported: number;
        };
        /**
         * ImportResultOut
         * @description Result of an upload or of applying fixes.
         */
        readonly ImportResultOut: {
            readonly app?: components["schemas"]["AppOut"] | null;
            /** Commit Sha */
            readonly commit_sha: string;
            /** Draft */
            readonly draft: string;
            /** Entry */
            readonly entry: string;
            /** Files Added */
            readonly files_added: number;
            /** Files Removed */
            readonly files_removed: number;
            /** Files Replaced */
            readonly files_replaced: number;
            /** Fixes */
            readonly fixes: readonly components["schemas"]["FixHintOut"][];
            /**
             * Import Id
             * Format: uuid
             */
            readonly import_id: string;
            /** Manifest Generated */
            readonly manifest_generated: boolean;
            readonly report: components["schemas"]["CheckReportOut"];
        };
        /**
         * IntegrationRequestIn
         * @description No fields.
         */
        readonly IntegrationRequestIn: Record<string, never>;
        /**
         * IntegrationRequestOut
         * @description The request waits for the administration.
         */
        readonly IntegrationRequestOut: {
            /**
             * State
             * @constant
             */
            readonly state: "requested";
        };
        /**
         * InventoryRowOut
         * @description One inventory row (app or legacy tool).
         */
        readonly InventoryRowOut: {
            /** Accountable */
            readonly accountable: string | null;
            /** Criticality */
            readonly criticality: string | null;
            /** Data Class */
            readonly data_class: string | null;
            /** Deputy */
            readonly deputy: string | null;
            /** Forked From */
            readonly forked_from: string | null;
            /** Id */
            readonly id: string;
            /**
             * Kind
             * @enum {string}
             */
            readonly kind: "app" | "legacy_tool";
            /** Legacy Kind */
            readonly legacy_kind: string | null;
            /** Location */
            readonly location: string | null;
            /** Name */
            readonly name: string;
            /** Next Recertification */
            readonly next_recertification: string | null;
            /** Reach */
            readonly reach: string | null;
            /** Slug */
            readonly slug: string | null;
            /** State */
            readonly state: string | null;
            /** Target Date */
            readonly target_date: string | null;
            /** Team */
            readonly team: string | null;
            /** Tier */
            readonly tier: string | null;
        };
        /**
         * JournalReapplyOut
         * @description Rows deleted again from the journal.
         */
        readonly JournalReapplyOut: {
            /** Rows Deleted */
            readonly rows_deleted: number;
        };
        /**
         * KillImpactAppOut
         * @description An app a kill switch would stop.
         */
        readonly KillImpactAppOut: {
            /** Active Users */
            readonly active_users: number | null;
            /** Criticality */
            readonly criticality: string | null;
            /** Emergency Contact */
            readonly emergency_contact: string | null;
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Name */
            readonly name: string;
            /** Slug */
            readonly slug: string;
            /** Tier */
            readonly tier: string | null;
        };
        /**
         * KillImpactOut
         * @description Impact preview before triggering.
         */
        readonly KillImpactOut: {
            /** Apps */
            readonly apps: readonly components["schemas"]["KillImpactAppOut"][];
            /** High Criticality */
            readonly high_criticality: number;
            /** Total Apps */
            readonly total_apps: number;
            /** Users */
            readonly users: number | null;
        };
        /**
         * KillLevel
         * @description Levels of the kill-switch hierarchy, broadest first.
         * @enum {string}
         */
        readonly KillLevel: "tenant" | "app" | "release" | "owner" | "connector" | "source" | "view" | "scope";
        /**
         * KillListDocument
         * @description App-host kill list (ADR-0012).
         */
        readonly KillListDocument: {
            /** Releases */
            readonly releases: readonly components["schemas"]["KilledRelease"][];
            /** Tenants */
            readonly tenants: readonly string[];
            /** Version */
            readonly version: number;
        };
        /**
         * KillNoticeOut
         * @description Kill-switch state for the user's view of an app.
         */
        readonly KillNoticeOut: {
            /**
             * Level
             * @enum {string}
             */
            readonly level: "tenant" | "app" | "release" | "owner" | "connector" | "source" | "view" | "scope";
            /**
             * Since
             * Format: date-time
             */
            readonly since: string;
            /** Support Code */
            readonly support_code: string | null;
        };
        /**
         * KillSwitchDocument
         * @description Active switches with the version they were read at (or later).
         */
        readonly KillSwitchDocument: {
            /** Switches */
            readonly switches: readonly components["schemas"]["KillSwitchEntry"][];
            /** Version */
            readonly version: number;
        };
        /**
         * KillSwitchEntry
         * @description One active switch.
         */
        readonly KillSwitchEntry: {
            /** Level */
            readonly level: string;
            /** Target */
            readonly target: string;
            /** Tenant */
            readonly tenant: string;
        };
        /**
         * KillSwitchIn
         * @description Trigger a kill switch.
         */
        readonly KillSwitchIn: {
            readonly level: components["schemas"]["KillLevel"];
            /** Reason */
            readonly reason: string;
            /** Target */
            readonly target: string;
        };
        /**
         * KillSwitchOut
         * @description A kill switch.
         */
        readonly KillSwitchOut: {
            /** Active */
            readonly active: boolean;
            /** Confirmed At */
            readonly confirmed_at: string | null;
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /** Escalated At */
            readonly escalated_at: string | null;
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Is Own */
            readonly is_own: boolean;
            /** Level */
            readonly level: string;
            /** Lift Requested At */
            readonly lift_requested_at?: string | null;
            /**
             * Lift Requested By Me
             * @default false
             */
            readonly lift_requested_by_me?: boolean;
            /** Lifted At */
            readonly lifted_at: string | null;
            /** Reason */
            readonly reason: string;
            /** Target */
            readonly target: string;
            /** Target App Id */
            readonly target_app_id?: string | null;
            /** Target Name */
            readonly target_name?: string | null;
            /** Target Release Number */
            readonly target_release_number?: number | null;
        };
        /**
         * KillTargetIn
         * @description Target of a kill switch (impact preview).
         */
        readonly KillTargetIn: {
            /**
             * Level
             * @enum {string}
             */
            readonly level: "tenant" | "app" | "release" | "owner" | "connector" | "source" | "view" | "scope";
            /** Target */
            readonly target: string;
        };
        /**
         * KillTargetOut
         * @description Something a kill switch can stop, by name.
         */
        readonly KillTargetOut: {
            /** Id */
            readonly id: string;
            /** Name */
            readonly name: string;
            /** Release Number */
            readonly release_number: number | null;
            /** Slug */
            readonly slug: string | null;
        };
        /**
         * KillTargetsOut
         * @description Matches of a search for a target.
         */
        readonly KillTargetsOut: {
            /** Items */
            readonly items: readonly components["schemas"]["KillTargetOut"][];
            /** More */
            readonly more: boolean;
        };
        /**
         * KilledRelease
         * @description A bundle the app-host must stop serving.
         */
        readonly KilledRelease: {
            /** Digest */
            readonly digest: string;
            /** Tenant */
            readonly tenant: string;
        };
        /**
         * KioskAppChoiceOut
         * @description An app an administrator can allow on a kiosk device (UI-13).
         */
        readonly KioskAppChoiceOut: {
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Name */
            readonly name: string;
            /**
             * Released
             * @description The app has a released version a device can start
             */
            readonly released: boolean;
            /** Slug */
            readonly slug: string;
        };
        /**
         * KioskDeviceIn
         * @description A device registration.
         */
        readonly KioskDeviceIn: {
            /**
             * Allow Export
             * @default false
             */
            readonly allow_export?: boolean;
            /** Allowed App Ids */
            readonly allowed_app_ids?: readonly string[];
            /**
             * Idle Seconds
             * @default 120
             */
            readonly idle_seconds?: number;
            /**
             * Location
             * @default
             */
            readonly location?: string;
            /**
             * Max Session Minutes
             * @default 480
             */
            readonly max_session_minutes?: number;
            /** Name */
            readonly name: string;
        };
        /**
         * KioskDeviceOut
         * @description A device (never its secret or code).
         */
        readonly KioskDeviceOut: {
            /** Allow Export */
            readonly allow_export: boolean;
            /** Allowed App Ids */
            readonly allowed_app_ids: readonly string[];
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /** Enrolled */
            readonly enrolled: boolean;
            /** Enrolment Pending */
            readonly enrolment_pending: boolean;
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Idle Seconds */
            readonly idle_seconds: number;
            /** Location */
            readonly location: string;
            /** Max Session Minutes */
            readonly max_session_minutes: number;
            /** Name */
            readonly name: string;
            /** Revoked At */
            readonly revoked_at: string | null;
        };
        /**
         * KioskDevicePatch
         * @description Fields to change.
         */
        readonly KioskDevicePatch: {
            /** Allow Export */
            readonly allow_export?: boolean | null;
            /** Allowed App Ids */
            readonly allowed_app_ids?: readonly string[] | null;
            /** Idle Seconds */
            readonly idle_seconds?: number | null;
            /** Location */
            readonly location?: string | null;
            /** Max Session Minutes */
            readonly max_session_minutes?: number | null;
            /** Name */
            readonly name?: string | null;
        };
        /**
         * LaunchOut
         * @description Signed launch descriptor: everything the runner needs to start one release.
         *
         *     ``signature`` is an HMAC over the other fields (ADR-0023); the gateway or
         *     the control plane can check that the shell did not alter release id,
         *     digest or granted scopes. The descriptor never grants anything by itself:
         *     the gateway re-evaluates every call.
         */
        readonly LaunchOut: {
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            /** Bundle Path */
            readonly bundle_path: string | null;
            /** Bundle Url */
            readonly bundle_url: string | null;
            /** Criticality */
            readonly criticality: ("low" | "medium" | "high") | null;
            /** Data Access */
            readonly data_access: readonly components["schemas"]["DataAccessItemOut"][];
            /** Digest */
            readonly digest: string;
            /** Entry */
            readonly entry: string;
            /**
             * Expires At
             * Format: date-time
             */
            readonly expires_at: string;
            /** File Class */
            readonly file_class?: ("public" | "internal" | "partner_contact" | "personal" | "employee" | "confidential" | "special" | "professional_secret") | null;
            readonly frame_policy: components["schemas"]["FramePolicyOut"];
            /** Frozen */
            readonly frozen: boolean;
            /** Granted Scopes */
            readonly granted_scopes: readonly string[];
            readonly home_screen: components["schemas"]["HomeScreenOut"];
            /**
             * Issued At
             * Format: date-time
             */
            readonly issued_at: string;
            readonly killed: components["schemas"]["KillNoticeOut"] | null;
            readonly link_policy: components["schemas"]["LinkPolicyOut"];
            /** Llm Notice */
            readonly llm_notice: boolean;
            /** Media Class */
            readonly media_class?: ("public" | "internal" | "partner_contact" | "personal" | "employee" | "confidential" | "special" | "professional_secret") | null;
            /** Name */
            readonly name: string;
            /**
             * Offline Tables
             * @default []
             */
            readonly offline_tables?: readonly string[];
            readonly owner: components["schemas"]["PersonRefOut"] | null;
            /**
             * Release Id
             * Format: uuid
             */
            readonly release_id: string;
            /** Release Number */
            readonly release_number: number;
            /**
             * Session Label Ceiling
             * @enum {string}
             */
            readonly session_label_ceiling: "public" | "internal" | "partner_contact" | "personal" | "employee" | "confidential" | "special" | "professional_secret";
            /** Signature */
            readonly signature: string;
            /** Slug */
            readonly slug: string;
            /** State */
            readonly state: string;
            /**
             * Status
             * @enum {string}
             */
            readonly status: "private" | "testgroup" | "post_review_pending" | "reviewed" | "self_approved" | "no_approval_needed" | "rejected" | "preview";
            /** Team */
            readonly team: string | null;
        };
        /**
         * LaunchVerifyIn
         * @description The signed fields of a launch descriptor.
         */
        readonly LaunchVerifyIn: {
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            /** Digest */
            readonly digest: string;
            /**
             * Expires At
             * Format: date-time
             */
            readonly expires_at: string;
            /** Granted Scopes */
            readonly granted_scopes: readonly string[];
            /**
             * Release Id
             * Format: uuid
             */
            readonly release_id: string;
            /** Signature */
            readonly signature: string;
            /** Sub */
            readonly sub: string;
            /** Tenant */
            readonly tenant: string;
        };
        /**
         * LaunchVerifyOut
         * @description Whether a descriptor is genuine and still valid.
         */
        readonly LaunchVerifyOut: {
            /**
             * Reason
             * @enum {string}
             */
            readonly reason: "ok" | "bad_signature" | "expired";
            /** Valid */
            readonly valid: boolean;
        };
        /**
         * LegacyToolIn
         * @description Register a tool that is not hosted on papaia Studio.
         */
        readonly LegacyToolIn: {
            /** Accountable */
            readonly accountable: string;
            /**
             * Criticality
             * @default low
             * @enum {string}
             */
            readonly criticality?: "low" | "medium" | "high";
            readonly data_class: components["schemas"]["DataClass"];
            /** Deputy */
            readonly deputy?: string | null;
            /**
             * Kind
             * @enum {string}
             */
            readonly kind: "spreadsheet" | "desktop_db" | "low_code" | "external_web" | "chat_artifact" | "other";
            /** Location */
            readonly location: string;
            /** Name */
            readonly name: string;
            /**
             * Purpose
             * @default
             */
            readonly purpose?: string;
            /** Target Date */
            readonly target_date?: string | null;
            /** Team */
            readonly team: string;
        };
        /**
         * LegacyToolOut
         * @description A legacy tool.
         */
        readonly LegacyToolOut: {
            /** Accountable Sub */
            readonly accountable_sub: string;
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /** Criticality */
            readonly criticality: string;
            /** Data Class */
            readonly data_class: string;
            /** Decommission Evidence */
            readonly decommission_evidence: string | null;
            /** Deputy Sub */
            readonly deputy_sub: string | null;
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Kind */
            readonly kind: string;
            /** Location */
            readonly location: string;
            /** Migrated To App Id */
            readonly migrated_to_app_id: string | null;
            /** Name */
            readonly name: string;
            /** Next Recert Due At */
            readonly next_recert_due_at: string | null;
            /** Purpose */
            readonly purpose: string;
            /** Status */
            readonly status: string;
            /** Target Date */
            readonly target_date: string | null;
            /** Team */
            readonly team: string;
        };
        /**
         * LegacyToolPatch
         * @description Update a legacy tool.
         */
        readonly LegacyToolPatch: {
            /** Criticality */
            readonly criticality?: ("low" | "medium" | "high") | null;
            readonly data_class?: components["schemas"]["DataClass"] | null;
            /** Decommission Evidence */
            readonly decommission_evidence?: string | null;
            /** Location */
            readonly location?: string | null;
            /** Migrated To App Id */
            readonly migrated_to_app_id?: string | null;
            /** Purpose */
            readonly purpose?: string | null;
            /** Status */
            readonly status?: ("active" | "migrating" | "decommissioned") | null;
            /** Target Date */
            readonly target_date?: string | null;
        };
        /**
         * LiftIn
         * @description Lift a kill switch.
         */
        readonly LiftIn: {
            /** Reason */
            readonly reason: string;
        };
        /**
         * LinkPolicyOut
         * @description Tenant policy for external links requested by the app (ADR-0010).
         *
         *     Delivered with the launch so the shell bridge can decide ``ui.openLink``
         *     without another round trip; the shell still asks the user to confirm.
         */
        readonly LinkPolicyOut: {
            /** Allow Hosts */
            readonly allow_hosts: readonly string[];
            /** Allow Unlisted */
            readonly allow_unlisted: boolean;
        };
        /** @enum {string} */
        readonly ListedLevel: "app" | "release" | "owner" | "connector" | "source" | "view";
        /**
         * LiveBelowOut
         * @description A running version the rules of today would not let run without an approval.
         */
        readonly LiveBelowOut: {
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            /** App Name */
            readonly app_name: string;
            /** App Slug */
            readonly app_slug: string;
            /**
             * Needs
             * @enum {string}
             */
            readonly needs: "none" | "live_first" | "before_use";
            /** Release Number */
            readonly release_number: number;
            /**
             * Tier
             * @enum {string}
             */
            readonly tier: "G" | "T" | "H" | "K";
        };
        /**
         * LlmBackendIn
         * @description A chat-completions compatible endpoint serving one alias.
         */
        readonly LlmBackendIn: {
            /** Api Key Ref */
            readonly api_key_ref?: string | null;
            /** Base Url */
            readonly base_url: string;
            /** Id */
            readonly id: string;
            /**
             * Images
             * @default false
             */
            readonly images?: boolean;
            /**
             * Location
             * @enum {string}
             */
            readonly location: "local" | "eu" | "third_country";
            readonly max_class: components["schemas"]["DataClass"];
            /** Model */
            readonly model: string;
        };
        /**
         * LlmModelIn
         * @description Register or update a model alias with backends in preference order.
         */
        readonly LlmModelIn: {
            /** Alias */
            readonly alias: string;
            /** Backends */
            readonly backends: readonly components["schemas"]["LlmBackendIn"][];
            /**
             * Enabled
             * @default true
             */
            readonly enabled?: boolean;
            /** Required Groups */
            readonly required_groups?: readonly string[];
        };
        /**
         * LlmModelOut
         * @description A model alias.
         */
        readonly LlmModelOut: {
            /** Alias */
            readonly alias: string;
            /** Backends */
            readonly backends: readonly {
                readonly [key: string]: unknown;
            }[];
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /** Enabled */
            readonly enabled: boolean;
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Location */
            readonly location: string;
            /** Max Class */
            readonly max_class: string;
            /** Pending Change Id */
            readonly pending_change_id?: string | null;
            /**
             * Platform Bound
             * @default none
             * @enum {string}
             */
            readonly platform_bound?: "none" | "within" | "bounded" | "closed";
            /** Platform Max Class */
            readonly platform_max_class?: string | null;
            /** Required Groups */
            readonly required_groups: readonly string[];
            /**
             * State
             * @default active
             * @enum {string}
             */
            readonly state?: "active" | "pending_creation";
        };
        /**
         * LlmOptionOut
         * @description An LLM alias the author may use.
         */
        readonly LlmOptionOut: {
            /** Alias */
            readonly alias: string;
            readonly decision: components["schemas"]["OptionDecisionOut"];
            /** Images */
            readonly images: boolean;
            /** Location */
            readonly location: string;
            /** Max Class */
            readonly max_class: string;
            readonly with_data: components["schemas"]["OptionDecisionOut"];
        };
        /**
         * LogoutReport
         * @description A back-channel logout the gateway received from the IdP.
         */
        readonly LogoutReport: {
            /**
             * Kind
             * @enum {string}
             */
            readonly kind: "logout_all" | "logout_session";
            /** Sid */
            readonly sid?: string | null;
            /** Sub */
            readonly sub: string;
        };
        /**
         * ManagerRolesOut
         * @description Where build requests are acted on: the Manager's role page (``https:``) or ``None``.
         */
        readonly ManagerRolesOut: {
            /** Roles Url */
            readonly roles_url: string | null;
        };
        /**
         * ManifestOptionsOut
         * @description Choices for the manifest form of the signed-in author.
         */
        readonly ManifestOptionsOut: {
            readonly author: components["schemas"]["OptionAuthorOut"];
            /** Connectors */
            readonly connectors: readonly components["schemas"]["ConnectorOptionOut"][];
            /** Egress Targets */
            readonly egress_targets: readonly components["schemas"]["EgressOptionOut"][];
            /** Export Formats */
            readonly export_formats: readonly components["schemas"]["ExportOptionOut"][];
            /** Llm Models */
            readonly llm_models: readonly components["schemas"]["LlmOptionOut"][];
            readonly preset: components["schemas"]["PresetFactsOut"];
            /** Teams */
            readonly teams: readonly components["schemas"]["TeamOptionOut"][];
            /** Views */
            readonly views: readonly components["schemas"]["ViewOptionOut"][];
        };
        /**
         * MeOut
         * @description The caller as seen by the control plane.
         */
        readonly MeOut: {
            /** Deputy Max Days */
            readonly deputy_max_days: number;
            /**
             * Four Eyes
             * @default on
             * @enum {string}
             */
            readonly four_eyes?: "on" | "off";
            /** Groups */
            readonly groups: readonly string[];
            readonly qualification: components["schemas"]["QualificationOut"];
            /** Roles */
            readonly roles: readonly string[];
            /** Sub */
            readonly sub: string;
            /** Tenant */
            readonly tenant: string;
            readonly ui_profile?: components["schemas"]["UiProfileOut"] | null;
        };
        /**
         * MetricsAppsOut
         * @description App counts.
         */
        readonly MetricsAppsOut: {
            /** By State */
            readonly by_state: {
                readonly [key: string]: number;
            };
            /** By Tier */
            readonly by_tier: {
                readonly [key: string]: number;
            };
            /** Total */
            readonly total: number;
        };
        /**
         * MetricsLegacyOut
         * @description Legacy tool counts.
         */
        readonly MetricsLegacyOut: {
            /** By Status */
            readonly by_status: {
                readonly [key: string]: number;
            };
            /** Total */
            readonly total: number;
        };
        /**
         * MetricsOut
         * @description Aggregated platform metrics (spec 11; figures about fewer than k people suppressed).
         */
        readonly MetricsOut: {
            readonly apps: components["schemas"]["MetricsAppsOut"];
            /**
             * Generated At
             * Format: date-time
             */
            readonly generated_at: string;
            /** K Min */
            readonly k_min: number;
            readonly legacy_tools: components["schemas"]["MetricsLegacyOut"];
            readonly qualification: components["schemas"]["MetricsQualificationOut"];
            readonly recertification: components["schemas"]["MetricsRecertOut"];
            readonly reviews: components["schemas"]["MetricsReviewsOut"];
            /** Usage Last 30 Days */
            readonly usage_last_30_days: readonly components["schemas"]["MetricsUsageOut"][];
        };
        /**
         * MetricsQualificationOut
         * @description People per level (``None`` below k).
         */
        readonly MetricsQualificationOut: {
            /** Principals By Level */
            readonly principals_by_level: {
                readonly [key: string]: number | null;
            };
        };
        /**
         * MetricsRecertOut
         * @description Recertification figures.
         */
        readonly MetricsRecertOut: {
            /** Due Last Year */
            readonly due_last_year: number;
            /** On Time Percent */
            readonly on_time_percent: string | null;
        };
        /**
         * MetricsReviewsOut
         * @description Review figures.
         */
        readonly MetricsReviewsOut: {
            /** Closed Last Year */
            readonly closed_last_year: number;
            /** Closed Within Sla Percent */
            readonly closed_within_sla_percent: string | null;
            /** Open */
            readonly open: number;
            /** Overdue */
            readonly overdue: number;
        };
        /**
         * MetricsUsageOut
         * @description Usage of one app over 30 days (suppressed below k).
         */
        readonly MetricsUsageOut: {
            /** App */
            readonly app: string | null;
            /** Calls */
            readonly calls: number | null;
            /** Max Daily Users */
            readonly max_daily_users: number | null;
        };
        /**
         * ModelTestIn
         * @description Which address of a model alias the gateway is about to test (ADR-0110).
         */
        readonly ModelTestIn: {
            /** Alias */
            readonly alias: string;
            /** Backend */
            readonly backend: string;
        };
        /**
         * MyDataOut
         * @description Everything the platform holds about the caller (counts for app data).
         */
        readonly MyDataOut: {
            /** Apps Owned */
            readonly apps_owned: readonly {
                readonly [key: string]: string;
            }[];
            /**
             * Favourite Apps
             * @default 0
             */
            readonly favourite_apps?: number;
            /** Legacy Tools Owned */
            readonly legacy_tools_owned: number;
            /** Not Held */
            readonly not_held: readonly string[];
            /** Profile */
            readonly profile: {
                readonly [key: string]: unknown;
            };
            /** Qualifications */
            readonly qualifications: readonly {
                readonly [key: string]: unknown;
            }[];
            /**
             * Recent Apps
             * @default 0
             */
            readonly recent_apps?: number;
            /** Requests */
            readonly requests: readonly components["schemas"]["MyRequestOut"][];
            /**
             * Started Workflows
             * @default 0
             */
            readonly started_workflows?: number;
            /** Store Rows */
            readonly store_rows: readonly {
                readonly [key: string]: unknown;
            }[];
            /**
             * Workflow Requests
             * @default 0
             */
            readonly workflow_requests?: number;
            readonly works_council_digest?: components["schemas"]["MyDigestOut"] | null;
        };
        /**
         * MyDigestOut
         * @description The caller's works-council mail digest subscription (M8, ADR-0056).
         */
        readonly MyDigestOut: {
            /** Address Hint */
            readonly address_hint: string | null;
            /**
             * Cadence
             * @enum {string}
             */
            readonly cadence: "weekly" | "daily";
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /** Enabled */
            readonly enabled: boolean;
            /** Idp Locale */
            readonly idp_locale: string | null;
            /** Immediate */
            readonly immediate: boolean;
            /** Last Sent At */
            readonly last_sent_at: string | null;
            /** Locale */
            readonly locale: ("de" | "en") | null;
            /** Pending Mails */
            readonly pending_mails: number;
            /** Served Periods */
            readonly served_periods: number;
        };
        /**
         * MyProblemReportOut
         * @description One of the caller's own problem reports: what happened to it, not what it said.
         */
        readonly MyProblemReportOut: {
            /** App Name */
            readonly app_name: string | null;
            /** Category */
            readonly category: string;
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Resolved At */
            readonly resolved_at: string | null;
            /**
             * Status
             * @enum {string}
             */
            readonly status: "open" | "resolved";
            /** Support Code */
            readonly support_code: string;
        };
        /**
         * MyQualificationOut
         * @description The caller's qualification, and whether reviews may wait for them.
         */
        readonly MyQualificationOut: {
            /** Grace Until */
            readonly grace_until?: string | null;
            /** Level */
            readonly level: string;
            /** Maintenance Level */
            readonly maintenance_level: string;
            /** Reminder Days */
            readonly reminder_days?: number | null;
            /**
             * Reviewer
             * @default false
             */
            readonly reviewer?: boolean;
            /** State */
            readonly state: string;
            /** Valid Until */
            readonly valid_until?: string | null;
        };
        /**
         * MyRequestIn
         * @description Ask for a copy, for a correction or for erasure.
         */
        readonly MyRequestIn: {
            /**
             * Kind
             * @enum {string}
             */
            readonly kind: "access" | "erasure" | "rectification";
            /**
             * Note
             * @default
             */
            readonly note?: string;
        };
        /**
         * MyRequestOut
         * @description A self-service request and its status.
         */
        readonly MyRequestOut: {
            /** Answer */
            readonly answer?: string | null;
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /**
             * Due At
             * Format: date-time
             * @description Until when the person has an answer: one calendar month.
             */
            readonly due_at: string;
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /**
             * Kind
             * @enum {string}
             */
            readonly kind: "access" | "erasure" | "rectification";
            /** Status */
            readonly status: string;
        };
        /**
         * NameOut
         * @description A name in both console languages, as it was when it was written down.
         */
        readonly NameOut: {
            /** De */
            readonly de: string;
            /** En */
            readonly en: string;
        };
        /**
         * NotPersonalOut
         * @description The author's declaration that a column or table holds no personal data (ADR-0061).
         */
        readonly NotPersonalOut: {
            /**
             * Column
             * @description The column; empty for the whole table.
             */
            readonly column: string | null;
            /** Reason */
            readonly reason: string;
        };
        /**
         * NoticeClaimIn
         * @description How many notices the caller can deliver now, and which.
         */
        readonly NoticeClaimIn: {
            /**
             * Limit
             * @default 20
             */
            readonly limit?: number;
            /** Min Age Seconds */
            readonly min_age_seconds?: number | null;
            /** Requested By */
            readonly requested_by?: string | null;
        };
        /**
         * NoticeClaimOut
         * @description Notices leased to the caller.
         */
        readonly NoticeClaimOut: {
            /** Items */
            readonly items: readonly components["schemas"]["StudioNoticeOut"][];
        };
        /**
         * NoticeMailOut
         * @description A plain-text notice for one recipient.
         */
        readonly NoticeMailOut: {
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Subject */
            readonly subject: string;
            /** Text */
            readonly text: string;
            /** To */
            readonly to: string;
        };
        /**
         * NoticeResultIn
         * @description Outcome of one notice: counts per channel, and named people held back.
         */
        readonly NoticeResultIn: {
            /**
             * Chat Window
             * @default 0
             */
            readonly chat_window?: number;
            /** Deferred */
            readonly deferred?: readonly string[];
            /**
             * Failed
             * @default 0
             */
            readonly failed?: number;
            /**
             * Mail
             * @default 0
             */
            readonly mail?: number;
            /** Not Before */
            readonly not_before?: string | null;
            /**
             * Task Only
             * @default 0
             */
            readonly task_only?: number;
            /**
             * Task Only Groups
             * @default 0
             */
            readonly task_only_groups?: number;
        };
        /**
         * NoticeResultOut
         * @description ``recorded`` is false for an unknown or already settled notice.
         */
        readonly NoticeResultOut: {
            /** Recorded */
            readonly recorded: boolean;
        };
        /**
         * NotificationOut
         * @description One notification.
         */
        readonly NotificationOut: {
            /** App Id */
            readonly app_id: string | null;
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /** Data */
            readonly data: {
                readonly [key: string]: unknown;
            };
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Kind */
            readonly kind: string;
            /** Read At */
            readonly read_at: string | null;
        };
        /**
         * ObjectIn
         * @description Reason for an objection.
         */
        readonly ObjectIn: {
            /** Reason */
            readonly reason: string;
        };
        /**
         * ObservedOut
         * @description What the gateway observed at a sink in the last 30 days.
         */
        readonly ObservedOut: {
            /** Allowed */
            readonly allowed: number;
            /** Denied */
            readonly denied: number;
            /** Last Day */
            readonly last_day: string | null;
            /** Max Class */
            readonly max_class: string | null;
        };
        /**
         * OfferedFunctionOut
         * @description A declared function: what it does to data and the highest class it handles.
         */
        readonly OfferedFunctionOut: {
            /** Data Class */
            readonly data_class: string;
            /** Effect */
            readonly effect: string;
            /** Name */
            readonly name: string;
            /** Title */
            readonly title: {
                readonly [key: string]: string;
            };
        };
        /**
         * OfferedSourceOut
         * @description A catalog entry offered as a connection.
         */
        readonly OfferedSourceOut: {
            /** Audience */
            readonly audience?: string | null;
            /** Connectable */
            readonly connectable: boolean;
            /** Connectors */
            readonly connectors?: readonly string[];
            /** Functions */
            readonly functions?: readonly components["schemas"]["OfferedFunctionOut"][];
            /** Id */
            readonly id: string;
            /** Kind */
            readonly kind: string;
            /** Max Class */
            readonly max_class?: string | null;
            /** Origin */
            readonly origin: string;
            /** Provider */
            readonly provider: string;
            /** Reason */
            readonly reason?: string | null;
            /** Reason Code */
            readonly reason_code?: string | null;
            /** State */
            readonly state: string;
            /** Title */
            readonly title: {
                readonly [key: string]: string;
            };
            /** Version */
            readonly version: string;
        };
        /**
         * OptionAuthorOut
         * @description The author's usable qualification and the names of their claims.
         */
        readonly OptionAuthorOut: {
            /** Attribute Names */
            readonly attribute_names: readonly string[];
            /** Level */
            readonly level: string;
            /** State */
            readonly state: string;
        };
        /**
         * OptionDecisionOut
         * @description Whether the author may request a scope (author ceiling) and the tier it implies.
         */
        readonly OptionDecisionOut: {
            /** Allowed */
            readonly allowed: boolean;
            /** Reason Code */
            readonly reason_code: string;
            /** Required Level */
            readonly required_level: string;
            /**
             * Tier
             * @enum {string}
             */
            readonly tier: "G" | "T" | "H" | "K";
        };
        /**
         * OwnersIn
         * @description New owners of an app.
         */
        readonly OwnersIn: {
            /** Accountable */
            readonly accountable: string;
            /** Deputy */
            readonly deputy?: string | null;
        };
        /**
         * OwnersOut
         * @description Owners of an app, with their display names where the directory knows them.
         */
        readonly OwnersOut: {
            /** Accountable */
            readonly accountable?: string | null;
            /** Accountable Name */
            readonly accountable_name?: string | null;
            /** Deputy */
            readonly deputy?: string | null;
            /** Deputy Name */
            readonly deputy_name?: string | null;
        };
        /**
         * OwnershipOut
         * @description One ownership entry.
         */
        readonly OwnershipOut: {
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            /** Role */
            readonly role: string;
            /** Sub */
            readonly sub: string;
        };
        /** @enum {string} */
        readonly PageOrder: "asc" | "desc";
        /** Page[AppOut] */
        readonly Page_AppOut_: {
            /** Items */
            readonly items: readonly components["schemas"]["AppOut"][];
            /** Next Page Token */
            readonly next_page_token?: string | null;
        };
        /** Page[CatalogAppOut] */
        readonly Page_CatalogAppOut_: {
            /** Items */
            readonly items: readonly components["schemas"]["CatalogAppOut"][];
            /** Next Page Token */
            readonly next_page_token?: string | null;
        };
        /** Page[CommitOut] */
        readonly Page_CommitOut_: {
            /** Items */
            readonly items: readonly components["schemas"]["CommitOut"][];
            /** Next Page Token */
            readonly next_page_token?: string | null;
        };
        /** Page[ConfigChangeOut] */
        readonly Page_ConfigChangeOut_: {
            /** Items */
            readonly items: readonly components["schemas"]["ConfigChangeOut"][];
            /** Next Page Token */
            readonly next_page_token?: string | null;
        };
        /** Page[HandoverOut] */
        readonly Page_HandoverOut_: {
            /** Items */
            readonly items: readonly components["schemas"]["HandoverOut"][];
            /** Next Page Token */
            readonly next_page_token?: string | null;
        };
        /** Page[KillSwitchOut] */
        readonly Page_KillSwitchOut_: {
            /** Items */
            readonly items: readonly components["schemas"]["KillSwitchOut"][];
            /** Next Page Token */
            readonly next_page_token?: string | null;
        };
        /** Page[LegacyToolOut] */
        readonly Page_LegacyToolOut_: {
            /** Items */
            readonly items: readonly components["schemas"]["LegacyToolOut"][];
            /** Next Page Token */
            readonly next_page_token?: string | null;
        };
        /** Page[NotificationOut] */
        readonly Page_NotificationOut_: {
            /** Items */
            readonly items: readonly components["schemas"]["NotificationOut"][];
            /** Next Page Token */
            readonly next_page_token?: string | null;
        };
        /** Page[PolicyOut] */
        readonly Page_PolicyOut_: {
            /** Items */
            readonly items: readonly components["schemas"]["PolicyOut"][];
            /** Next Page Token */
            readonly next_page_token?: string | null;
        };
        /** Page[ProblemReportOut] */
        readonly Page_ProblemReportOut_: {
            /** Items */
            readonly items: readonly components["schemas"]["ProblemReportOut"][];
            /** Next Page Token */
            readonly next_page_token?: string | null;
        };
        /** Page[RecertificationOut] */
        readonly Page_RecertificationOut_: {
            /** Items */
            readonly items: readonly components["schemas"]["RecertificationOut"][];
            /** Next Page Token */
            readonly next_page_token?: string | null;
        };
        /** Page[ReleaseOut] */
        readonly Page_ReleaseOut_: {
            /** Items */
            readonly items: readonly components["schemas"]["ReleaseOut"][];
            /** Next Page Token */
            readonly next_page_token?: string | null;
        };
        /** Page[ReviewOut] */
        readonly Page_ReviewOut_: {
            /** Items */
            readonly items: readonly components["schemas"]["ReviewOut"][];
            /** Next Page Token */
            readonly next_page_token?: string | null;
        };
        /** Page[SecurityEventOut] */
        readonly Page_SecurityEventOut_: {
            /** Items */
            readonly items: readonly components["schemas"]["SecurityEventOut"][];
            /** Next Page Token */
            readonly next_page_token?: string | null;
        };
        /** Page[UserOut] */
        readonly Page_UserOut_: {
            /** Items */
            readonly items: readonly components["schemas"]["UserOut"][];
            /** Next Page Token */
            readonly next_page_token?: string | null;
        };
        /** Page[WcFeedItemOut] */
        readonly Page_WcFeedItemOut_: {
            /** Items */
            readonly items: readonly components["schemas"]["WcFeedItemOut"][];
            /** Next Page Token */
            readonly next_page_token?: string | null;
        };
        /**
         * PersonRefOut
         * @description A person as the API shows them: display name only, never the subject id.
         */
        readonly PersonRefOut: {
            /** Display Name */
            readonly display_name: string;
        };
        /**
         * PersonalAppOut
         * @description An app in one of the caller's lists (just enough for a link).
         */
        readonly PersonalAppOut: {
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Name */
            readonly name: string;
            /** Slug */
            readonly slug: string;
            /** Team */
            readonly team: string;
        };
        /**
         * PersonalAppsOut
         * @description The caller's favourites and recently used apps, newest first.
         */
        readonly PersonalAppsOut: {
            /** Favourites */
            readonly favourites: readonly components["schemas"]["PersonalAppOut"][];
            /** Recent */
            readonly recent: readonly components["schemas"]["PersonalAppOut"][];
        };
        /**
         * PolicyChangeOut
         * @description One changed field.
         */
        readonly PolicyChangeOut: {
            /** Field */
            readonly field: string;
            /** New */
            readonly new: unknown;
            /** Old */
            readonly old: unknown;
            /** Weakens */
            readonly weakens: boolean;
        };
        /**
         * PolicyDetailOut
         * @description Policy version with content.
         */
        readonly PolicyDetailOut: {
            /** Content */
            readonly content: string;
            /** Content Hash */
            readonly content_hash: string;
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /** Decided At */
            readonly decided_at: string | null;
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Is Own */
            readonly is_own?: boolean | null;
            /** Kind */
            readonly kind: string;
            /** Name */
            readonly name: string;
            /** Status */
            readonly status: string;
            /** Version */
            readonly version: number;
        };
        /**
         * PolicyDiffOut
         * @description A proposal against the active preset.
         */
        readonly PolicyDiffOut: {
            /** Changes */
            readonly changes: readonly components["schemas"]["PolicyChangeOut"][];
            /** Unified Diff */
            readonly unified_diff: string;
        };
        /**
         * PolicyIn
         * @description Propose a preset version (YAML).
         */
        readonly PolicyIn: {
            /** Content */
            readonly content: string;
        };
        /**
         * PolicyOut
         * @description A policy version.
         */
        readonly PolicyOut: {
            /** Content Hash */
            readonly content_hash: string;
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /** Decided At */
            readonly decided_at: string | null;
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Is Own */
            readonly is_own?: boolean | null;
            /** Kind */
            readonly kind: string;
            /** Name */
            readonly name: string;
            /** Status */
            readonly status: string;
            /** Version */
            readonly version: number;
        };
        /**
         * PolicyRejectIn
         * @description Reject a proposal.
         */
        readonly PolicyRejectIn: {
            /** Reason */
            readonly reason: string;
        };
        /**
         * PresetFactsOut
         * @description Facts of the active preset that the form explains.
         */
        readonly PresetFactsOut: {
            /** Assistant Max Class */
            readonly assistant_max_class: string;
            /** Egress Max Class */
            readonly egress_max_class: string;
            /** Export Rules */
            readonly export_rules: {
                readonly [key: string]: string;
            };
            /** Name */
            readonly name: string;
            /** Offline Max Class */
            readonly offline_max_class: string;
            readonly purpose_categories: components["schemas"]["PurposeCategoriesOut"];
            /** Reach Review Threshold */
            readonly reach_review_threshold: number;
            /** Review */
            readonly review: readonly components["schemas"]["ReviewTierOut"][];
            /** Testgroup Max */
            readonly testgroup_max: number;
            /** Works Council Enabled */
            readonly works_council_enabled: boolean;
        };
        /**
         * PresetFieldOut
         * @description How the console's preset editor renders one field (C6, core ``field_metadata``).
         */
        readonly PresetFieldOut: {
            /** Allowed */
            readonly allowed: readonly string[];
            /** Ceiling */
            readonly ceiling?: string | null;
            /** Floor Key */
            readonly floor_key: string | null;
            /** Help Key */
            readonly help_key: string;
            /** Maximum */
            readonly maximum?: number | null;
            /** Minimum */
            readonly minimum?: number | null;
            /** Name */
            readonly name: string;
            /** Type */
            readonly type: string;
        };
        /**
         * PresetIssueOut
         * @description One problem.
         */
        readonly PresetIssueOut: {
            /** Code */
            readonly code: string;
            /** Field */
            readonly field: string;
            /** Message Key */
            readonly message_key: string;
        };
        /**
         * PresetSelectIn
         * @description Propose switching to a built-in preset (an administrator approves).
         */
        readonly PresetSelectIn: {
            /** Preset */
            readonly preset: string;
        };
        /**
         * PresetValidationOut
         * @description Whether the document would be accepted as a proposal.
         *
         *     ``document`` is the parsed YAML mapping (also when it breaks a floor), so
         *     the console's form can follow edits made in its YAML tab without a second
         *     YAML parser in the browser; ``None`` when the text is not a YAML mapping.
         */
        readonly PresetValidationOut: {
            /** Document */
            readonly document?: {
                readonly [key: string]: unknown;
            } | null;
            /** Errors */
            readonly errors: readonly components["schemas"]["PresetIssueOut"][];
            /** Valid */
            readonly valid: boolean;
        };
        /**
         * PresetYamlIn
         * @description A preset document as YAML.
         */
        readonly PresetYamlIn: {
            /** Yaml */
            readonly yaml: string;
        };
        /**
         * PresetsOut
         * @description Built-in presets and the active one.
         */
        readonly PresetsOut: {
            /** Active */
            readonly active: {
                readonly [key: string]: unknown;
            };
            /** Active Name */
            readonly active_name: string;
            /** Active Version */
            readonly active_version: number | null;
            /** Builtin */
            readonly builtin: readonly string[];
            /** Builtin Documents */
            readonly builtin_documents?: {
                readonly [key: string]: {
                    readonly [key: string]: unknown;
                };
            };
            /** Fields */
            readonly fields?: readonly components["schemas"]["PresetFieldOut"][];
        };
        /**
         * PreviewDocument
         * @description A builder preview for the gateway (served against demo data only).
         */
        readonly PreviewDocument: {
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            /** Commit */
            readonly commit: string;
            /** Created By */
            readonly created_by: string;
            /**
             * Demo Data Only
             * @constant
             */
            readonly demo_data_only: true;
            /** Digest */
            readonly digest: string;
            /** Draft */
            readonly draft: string;
            /**
             * Expires At
             * Format: date-time
             */
            readonly expires_at: string;
            /** Manifest */
            readonly manifest: {
                readonly [key: string]: unknown;
            };
            /**
             * Preview Id
             * Format: uuid
             */
            readonly preview_id: string;
            /** Tenant */
            readonly tenant: string;
        };
        /**
         * PreviewOut
         * @description A draft build for the builder preview (runs against demo data, ADR-0023).
         */
        readonly PreviewOut: {
            /** Bundle Path */
            readonly bundle_path: string;
            /** Bundle Url */
            readonly bundle_url: string | null;
            /** Commit Id */
            readonly commit_id: string;
            /** Digest */
            readonly digest: string;
            /**
             * Expires At
             * Format: date-time
             */
            readonly expires_at: string;
            /** Release Id */
            readonly release_id: string;
        };
        /**
         * PrincipalStatus
         * @description What the gateway needs to refresh a grant's identity snapshot.
         */
        readonly PrincipalStatus: {
            /** Active */
            readonly active: boolean;
            /** Department */
            readonly department: string | null;
            /** Groups */
            readonly groups: readonly string[];
            /** Roles */
            readonly roles: readonly string[];
            /**
             * Updated At
             * Format: date-time
             */
            readonly updated_at: string;
        };
        /**
         * ProblemReportIn
         * @description A problem report from the frame bar (no app data).
         */
        readonly ProblemReportIn: {
            /**
             * Category
             * @enum {string}
             */
            readonly category: "wrong_data" | "not_working" | "suspicious" | "access" | "other";
            /** Inner Path */
            readonly inner_path?: string | null;
            /** Message */
            readonly message: string;
        };
        /**
         * ProblemReportOut
         * @description A problem report as owners and the helpdesk see it (reporter stays pseudonymous).
         */
        readonly ProblemReportOut: {
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            /** Category */
            readonly category: string;
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Inner Path */
            readonly inner_path: string | null;
            /** Message */
            readonly message: string;
            /** Release Id */
            readonly release_id: string | null;
            /** Resolved At */
            readonly resolved_at: string | null;
            /**
             * Status
             * @enum {string}
             */
            readonly status: "open" | "resolved";
            /** Support Code */
            readonly support_code: string;
        };
        /**
         * ProblemReportReceiptOut
         * @description Receipt with a support code the user can quote.
         */
        readonly ProblemReportReceiptOut: {
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Support Code */
            readonly support_code: string;
        };
        /**
         * ProfileIn
         * @description The profile to choose.
         */
        readonly ProfileIn: {
            /**
             * Activate Now
             * @default false
             */
            readonly activate_now?: boolean;
            /**
             * Size Profile
             * @enum {string}
             */
            readonly size_profile: "small" | "professional" | "midsize" | "large";
            /**
             * Works Council Present
             * @default false
             */
            readonly works_council_present?: boolean;
        };
        /**
         * ProfileOptionOut
         * @description What one choice (profile and works council) would bring, read from its preset.
         */
        readonly ProfileOptionOut: {
            /** Bootstrap Allowed */
            readonly bootstrap_allowed: boolean;
            /** Hidden Areas */
            readonly hidden_areas: readonly string[];
            /** Max Tier */
            readonly max_tier: string;
            /** Post Review */
            readonly post_review: boolean;
            /** Preset Name */
            readonly preset_name: string;
            /** Role Minimums */
            readonly role_minimums: {
                readonly [key: string]: number;
            };
            /**
             * Size Profile
             * @enum {string}
             */
            readonly size_profile: "small" | "professional" | "midsize" | "large";
            /** Works Council Features */
            readonly works_council_features: boolean;
            /** Works Council Present */
            readonly works_council_present: boolean;
        };
        /**
         * ProfileOut
         * @description The profile, the preset in force and whether the required roles are staffed.
         */
        readonly ProfileOut: {
            /** Bootstrap Available */
            readonly bootstrap_available: boolean;
            /** Hidden Areas */
            readonly hidden_areas: readonly string[];
            /** Options */
            readonly options: readonly components["schemas"]["ProfileOptionOut"][];
            /** Pending Policy Id */
            readonly pending_policy_id: string | null;
            /** Preset Name */
            readonly preset_name: string;
            /** Role Counts */
            readonly role_counts: {
                readonly [key: string]: number;
            };
            /** Role Minimums */
            readonly role_minimums: {
                readonly [key: string]: number;
            };
            /** Size Profile */
            readonly size_profile: ("small" | "professional" | "midsize" | "large") | null;
            /** Unmet */
            readonly unmet: readonly string[];
            /** Works Council Present */
            readonly works_council_present: boolean;
        };
        /**
         * PromptPackOut
         * @description Rules for building apps with any chat assistant, plus the vetted libraries (S3).
         */
        readonly PromptPackOut: {
            /** Libraries */
            readonly libraries: readonly {
                readonly [key: string]: unknown;
            }[];
            /** Locale */
            readonly locale: string;
            /** Markdown */
            readonly markdown: string;
        };
        /**
         * PublishAuthorizationOut
         * @description Whether the caller's qualification allows the request (spec principle 6).
         */
        readonly PublishAuthorizationOut: {
            /** Allowed */
            readonly allowed: boolean;
            /** Message Key */
            readonly message_key: string;
            /** Reason Code */
            readonly reason_code: string;
            /** Required Level */
            readonly required_level: string | null;
        };
        /**
         * PublishOwnersOut
         * @description The owner rule of spec 6.4, checked up front (ADR-0060).
         */
        readonly PublishOwnersOut: {
            /** Accountable Missing */
            readonly accountable_missing: boolean;
            /**
             * Deputy
             * @description Display name of the current deputy.
             */
            readonly deputy: string | null;
            /** Deputy Missing */
            readonly deputy_missing: boolean;
            /** Emergency Contact Missing */
            readonly emergency_contact_missing: boolean;
            /**
             * May Choose Deputy
             * @description The caller is the accountable person.
             */
            readonly may_choose_deputy: boolean;
            /**
             * Required
             * @description The draft is shared, so it needs owners.
             */
            readonly required: boolean;
        };
        /**
         * PublishPreviewOut
         * @description What requesting a release of the draft head would do (nothing is written).
         */
        readonly PublishPreviewOut: {
            readonly approval?: components["schemas"]["ApprovalOut"] | null;
            /** Approvers */
            readonly approvers: readonly string[];
            readonly authorization: components["schemas"]["PublishAuthorizationOut"];
            /** Capability Diff */
            readonly capability_diff: readonly components["schemas"]["CapabilityChangeOut"][];
            readonly check_report: components["schemas"]["CheckReportOut"];
            /** Commit Id */
            readonly commit_id: string;
            readonly data_sheet: components["schemas"]["DataSheetOut"];
            /** Forbidden Purpose */
            readonly forbidden_purpose: boolean;
            /**
             * Outcome
             * @enum {string}
             */
            readonly outcome: "review" | "post_review" | "auto_promote" | "blocked";
            readonly owners: components["schemas"]["PublishOwnersOut"];
            /** Purpose Required */
            readonly purpose_required: boolean;
            /** Retention Required */
            readonly retention_required: boolean;
            /** Review Required */
            readonly review_required: boolean;
            /** Sla Working Days */
            readonly sla_working_days: number;
            /** @description The draft moves the app to another team. */
            readonly team_change?: components["schemas"]["TeamChangeOut"] | null;
            /**
             * Tier
             * @enum {string}
             */
            readonly tier: "G" | "T" | "H" | "K";
            /** Triggers */
            readonly triggers: readonly string[];
            /** Works Council */
            readonly works_council: string;
        };
        /**
         * PurposeCategoriesOut
         * @description Purpose categories of the works-council policy.
         */
        readonly PurposeCategoriesOut: {
            /** Allowed */
            readonly allowed: readonly string[];
            /** Case By Case */
            readonly case_by_case: readonly string[];
            /** Forbidden */
            readonly forbidden: readonly string[];
        };
        /**
         * QualificationModuleOut
         * @description A learning or quiz module.
         */
        readonly QualificationModuleOut: {
            /** Completed At */
            readonly completed_at: string | null;
            /** Duration Minutes */
            readonly duration_minutes: number;
            /** Has Quiz */
            readonly has_quiz: boolean;
            /** Id */
            readonly id: string;
            /** Level */
            readonly level: number;
            /** Title */
            readonly title: string;
            /** Version */
            readonly version: string;
        };
        /**
         * QualificationOut
         * @description Effective qualification of a principal.
         */
        readonly QualificationOut: {
            /** Grace Until */
            readonly grace_until?: string | null;
            /** Level */
            readonly level: string;
            /** Maintenance Level */
            readonly maintenance_level: string;
            /** Reminder Days */
            readonly reminder_days?: number | null;
            /** State */
            readonly state: string;
            /** Valid Until */
            readonly valid_until?: string | null;
        };
        /**
         * QualificationSelfOut
         * @description The caller's qualification and the modules on offer.
         */
        readonly QualificationSelfOut: {
            /** Achieved At */
            readonly achieved_at: string | null;
            /** Grace Until */
            readonly grace_until: string | null;
            /** Level */
            readonly level: number;
            /** Level Name */
            readonly level_name: string;
            /** Maintenance Level */
            readonly maintenance_level: string;
            /** Modules */
            readonly modules: readonly components["schemas"]["QualificationModuleOut"][];
            /** Reminder Days */
            readonly reminder_days: number | null;
            /** Source */
            readonly source: string | null;
            /** State */
            readonly state: string;
            /** Valid Until */
            readonly valid_until: string | null;
        };
        /**
         * QuizAnswerResultOut
         * @description Pass/fail and the resulting level; scores are never stored (spec 6.1).
         */
        readonly QuizAnswerResultOut: {
            /** Level */
            readonly level: number;
            /** Level Name */
            readonly level_name: string;
            /** Passed */
            readonly passed: boolean;
            /** State */
            readonly state: string;
        };
        /**
         * QuizAnswersIn
         * @description Answers per question id; ``version`` defaults to the module's current version.
         */
        readonly QuizAnswersIn: {
            /** Answers */
            readonly answers: {
                readonly [key: string]: readonly string[];
            };
            /** Version */
            readonly version?: string | null;
        };
        /**
         * QuizOptionOut
         * @description An answer option (never marked correct).
         */
        readonly QuizOptionOut: {
            /** Id */
            readonly id: string;
            /** Text */
            readonly text: string;
        };
        /**
         * QuizOut
         * @description A quiz module in one locale (no answer key).
         */
        readonly QuizOut: {
            /** Id */
            readonly id: string;
            /** Level */
            readonly level: string;
            /** Questions */
            readonly questions: readonly components["schemas"]["QuizQuestionOut"][];
            /** Title */
            readonly title: string;
            /** Version */
            readonly version: string;
        };
        /**
         * QuizQuestionOut
         * @description A question without its answer key.
         */
        readonly QuizQuestionOut: {
            /** Id */
            readonly id: string;
            /** Multiple */
            readonly multiple: boolean;
            /** Options */
            readonly options: readonly components["schemas"]["QuizOptionOut"][];
            /** Text */
            readonly text: string;
        };
        /**
         * QuizResult
         * @description Pass/fail and the resulting qualification.
         */
        readonly QuizResult: {
            /** Passed */
            readonly passed: boolean;
            readonly qualification: components["schemas"]["QualificationOut"];
        };
        /**
         * QuizSubmit
         * @description Answers to a quiz module.
         */
        readonly QuizSubmit: {
            /** Answers */
            readonly answers: {
                readonly [key: string]: readonly string[];
            };
            /** Version */
            readonly version: string;
        };
        /**
         * QuotaIn
         * @description New limit (``null`` removes the budget).
         */
        readonly QuotaIn: {
            /** Limit */
            readonly limit: number | null;
        };
        /**
         * QuotaOut
         * @description A budget and its use: LLM tokens per month, or what an app keeps (ADR-0118).
         */
        readonly QuotaOut: {
            /** Effective Limit */
            readonly effective_limit?: number | null;
            /**
             * Enforced By
             * @constant
             */
            readonly enforced_by: "gateway";
            /** Id */
            readonly id: string;
            /**
             * Kind
             * @enum {string}
             */
            readonly kind: "llm_tokens" | "store_rows" | "file_bytes";
            /** Limit */
            readonly limit: number | null;
            /**
             * Period
             * @enum {string}
             */
            readonly period: "month" | "total";
            /**
             * Scope
             * @enum {string}
             */
            readonly scope: "app" | "team" | "default_app" | "default_team";
            /** Target */
            readonly target: string;
            /** Used */
            readonly used: number;
        };
        /**
         * RbacOverviewOut
         * @description IdP groups -> platform roles -> qualification -> effective app permissions.
         */
        readonly RbacOverviewOut: {
            /** Apps */
            readonly apps: readonly components["schemas"]["AppAccessOut"][];
            /** K Min */
            readonly k_min: number;
            /** Mappings */
            readonly mappings: readonly components["schemas"]["RoleMappingOut"][];
            /** Qualification By Level */
            readonly qualification_by_level: {
                readonly [key: string]: number | null;
            };
            /** Roles */
            readonly roles: readonly components["schemas"]["RoleHoldersOut"][];
        };
        /**
         * RecertificationConfirm
         * @description Each item must be confirmed (``true``).
         */
        readonly RecertificationConfirm: {
            /** Audience */
            readonly audience: boolean;
            /** Criticality */
            readonly criticality: boolean;
            /** Purpose */
            readonly purpose: boolean;
            /** Retention */
            readonly retention: boolean;
            /** Scopes */
            readonly scopes: boolean;
        };
        /**
         * RecertificationOut
         * @description A recertification.
         */
        readonly RecertificationOut: {
            /** App Id */
            readonly app_id: string | null;
            /** Confirmed At */
            readonly confirmed_at: string | null;
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /**
             * Due At
             * Format: date-time
             */
            readonly due_at: string;
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Legacy Tool Id */
            readonly legacy_tool_id: string | null;
            /** Status */
            readonly status: string;
        };
        /**
         * ReidentifyIn
         * @description Break-glass re-identification.
         */
        readonly ReidentifyIn: {
            /** Incident Reference */
            readonly incident_reference: string;
            /** Justification */
            readonly justification: string;
            /** Pseudonyms */
            readonly pseudonyms: readonly string[];
        };
        /**
         * ReleaseCompareOut
         * @description What changes from one version to another (spec S-12 no. 3).
         */
        readonly ReleaseCompareOut: {
            /** Changes */
            readonly changes: readonly components["schemas"]["CapabilityChangeOut"][];
            /** Files */
            readonly files: readonly components["schemas"]["FileChangeOut"][];
            /** From Number */
            readonly from_number: number;
            /**
             * From Release Id
             * Format: uuid
             */
            readonly from_release_id: string;
            /** To Number */
            readonly to_number: number;
            /**
             * To Release Id
             * Format: uuid
             */
            readonly to_release_id: string;
        };
        /**
         * ReleaseCreate
         * @description Request a release (the human publish click).
         */
        readonly ReleaseCreate: {
            /** Commit */
            readonly commit?: string | null;
            /**
             * Draft
             * @default main
             */
            readonly draft?: string;
            /**
             * Promote On Approval
             * @default true
             */
            readonly promote_on_approval?: boolean;
        };
        /**
         * ReleaseDecisionOut
         * @description One approver decision as the people responsible for the app see it: no name.
         *
         *     ``reason`` is set for a rejection and for requested changes.
         */
        readonly ReleaseDecisionOut: {
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /** Decision */
            readonly decision: string;
            /** Reason */
            readonly reason?: string | null;
            /** Role */
            readonly role: string;
            /**
             * Self Approval
             * @default false
             */
            readonly self_approval?: boolean;
        };
        /**
         * ReleaseDetailOut
         * @description Release with manifest, check report and SBOM.
         */
        readonly ReleaseDetailOut: {
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            /** Approved Scopes */
            readonly approved_scopes: readonly string[];
            /** Check Report */
            readonly check_report: {
                readonly [key: string]: unknown;
            };
            /** Commit Sha */
            readonly commit_sha: string;
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /** Data Class */
            readonly data_class: string;
            /** Diff */
            readonly diff: readonly {
                readonly [key: string]: unknown;
            }[];
            /** Digest */
            readonly digest: string;
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Manifest */
            readonly manifest: {
                readonly [key: string]: unknown;
            };
            /** Number */
            readonly number: number;
            /** Promoted At */
            readonly promoted_at: string | null;
            /** Restored From Release Id */
            readonly restored_from_release_id?: string | null;
            readonly review?: components["schemas"]["ReleaseReviewOut"] | null;
            /** Reviewed */
            readonly reviewed: boolean;
            /** Risk */
            readonly risk: {
                readonly [key: string]: unknown;
            };
            /** Sampled */
            readonly sampled: boolean;
            /** Sbom */
            readonly sbom: {
                readonly [key: string]: unknown;
            };
            /** Status */
            readonly status: string;
            /** Tier */
            readonly tier: string;
            readonly works_council?: components["schemas"]["ReleaseWorksCouncilOut"] | null;
        };
        /**
         * ReleaseOut
         * @description An immutable release.
         */
        readonly ReleaseOut: {
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            /** Approved Scopes */
            readonly approved_scopes: readonly string[];
            /** Commit Sha */
            readonly commit_sha: string;
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /** Data Class */
            readonly data_class: string;
            /** Diff */
            readonly diff: readonly {
                readonly [key: string]: unknown;
            }[];
            /** Digest */
            readonly digest: string;
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Number */
            readonly number: number;
            /** Promoted At */
            readonly promoted_at: string | null;
            /** Restored From Release Id */
            readonly restored_from_release_id?: string | null;
            readonly review?: components["schemas"]["ReleaseReviewOut"] | null;
            /** Reviewed */
            readonly reviewed: boolean;
            /** Risk */
            readonly risk: {
                readonly [key: string]: unknown;
            };
            /** Sampled */
            readonly sampled: boolean;
            /** Status */
            readonly status: string;
            /** Tier */
            readonly tier: string;
            readonly works_council?: components["schemas"]["ReleaseWorksCouncilOut"] | null;
        };
        /**
         * ReleaseReviewOut
         * @description Where the review of a release stands: who has to approve, who has, until when.
         */
        readonly ReleaseReviewOut: {
            /** Decisions */
            readonly decisions: readonly components["schemas"]["ReleaseDecisionOut"][];
            /**
             * Due At
             * Format: date-time
             */
            readonly due_at: string;
            /** Entries */
            readonly entries?: readonly components["schemas"]["ApprovalEntryOut"][];
            /** Required Roles */
            readonly required_roles: readonly string[];
            /** Status */
            readonly status: string;
        };
        /**
         * ReleaseWorksCouncilOut
         * @description The works council's state of a release; reasons without the name of who objected.
         */
        readonly ReleaseWorksCouncilOut: {
            /** Holds */
            readonly holds: boolean;
            /** Objection Deadline */
            readonly objection_deadline?: string | null;
            /** Reasons */
            readonly reasons: readonly string[];
            /** Status */
            readonly status: string;
        };
        /**
         * RestoreIn
         * @description Restore an earlier commit as a new commit on a draft.
         */
        readonly RestoreIn: {
            /**
             * Draft
             * @default main
             */
            readonly draft?: string;
            /** Note */
            readonly note: string;
        };
        /**
         * ReviewApproveIn
         * @description Approval with an optional comment.
         */
        readonly ReviewApproveIn: {
            /** Comment */
            readonly comment?: string | null;
            /** Role */
            readonly role: string;
        };
        /**
         * ReviewChangesIn
         * @description Send a review back for changes, with what should change (ADR-0065).
         */
        readonly ReviewChangesIn: {
            /** Comment */
            readonly comment: string;
            /** Role */
            readonly role: string;
        };
        /**
         * ReviewCodeDiffOut
         * @description Every file that differs from the last version a reviewer approved.
         */
        readonly ReviewCodeDiffOut: {
            /** Base Release Number */
            readonly base_release_number: number | null;
            /** Files */
            readonly files: readonly components["schemas"]["FileDiffOut"][];
            /** Release Number */
            readonly release_number: number;
        };
        /**
         * ReviewDataSheetOut
         * @description The data sheet of a reviewed release: its tables and how long rows are kept.
         */
        readonly ReviewDataSheetOut: {
            /** Retention Days */
            readonly retention_days: number | null;
            /** Tables */
            readonly tables: readonly components["schemas"]["ReviewTableOut"][];
        };
        /**
         * ReviewDecisionOut
         * @description One approver decision on a review.
         *
         *     ``decided_by_name`` is the display name of the person who decided (never
         *     the subject id): the next approver must know whom to ask (ADR-0065).
         *     ``reason`` is what the person wrote; everybody who may read the review reads it.
         */
        readonly ReviewDecisionOut: {
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /** Decided By Name */
            readonly decided_by_name?: string | null;
            /** Decision */
            readonly decision: string;
            /** Reason */
            readonly reason?: string | null;
            /** Role */
            readonly role: string;
            /**
             * Self Approval
             * @default false
             */
            readonly self_approval?: boolean;
        };
        /**
         * ReviewDelegateIn
         * @description Delegate a role on one review.
         */
        readonly ReviewDelegateIn: {
            /** Role */
            readonly role: string;
            /** To */
            readonly to: string;
        };
        /**
         * ReviewDiffOut
         * @description What a reviewer needs to decide: typed changes and findings of the release.
         */
        readonly ReviewDiffOut: {
            /** Approved Scopes */
            readonly approved_scopes: readonly string[];
            /** Blocked */
            readonly blocked: boolean;
            /** Changes */
            readonly changes: readonly components["schemas"]["CapabilityChangeOut"][];
            /**
             * Company Memory Models
             * @description Model aliases that get what the company keeps (ADR-0102).
             */
            readonly company_memory_models: readonly string[];
            /** Counts */
            readonly counts: {
                readonly [key: string]: number;
            };
            readonly data_sheet?: components["schemas"]["ReviewDataSheetOut"] | null;
            /** Findings */
            readonly findings: readonly components["schemas"]["CheckFindingOut"][];
            /** Models */
            readonly models?: readonly components["schemas"]["ReviewModelOut"][];
            /** Previous Release Id */
            readonly previous_release_id: string | null;
            /**
             * Release Id
             * Format: uuid
             */
            readonly release_id: string;
            /**
             * Review Id
             * Format: uuid
             */
            readonly review_id: string;
            /** Risk */
            readonly risk: {
                readonly [key: string]: unknown;
            };
            /** Tier */
            readonly tier: string;
        };
        /**
         * ReviewGrantOut
         * @description Who may do what with the rows of one app table.
         */
        readonly ReviewGrantOut: {
            /**
             * Assign
             * @default false
             */
            readonly assign?: boolean;
            /** Group */
            readonly group?: string | null;
            /** Label */
            readonly label?: string | null;
            /** Operations */
            readonly operations: readonly string[];
            /** Rows */
            readonly rows: string;
            /**
             * Who
             * @enum {string}
             */
            readonly who: "owner" | "group" | "audience";
        };
        /**
         * ReviewModelOut
         * @description A model a reviewed release uses, with where it runs (usability review).
         *
         *     ``locations`` and ``hosts`` follow the backends in preference order: the
         *     first one serves, the others stand in. ``None``/empty when the alias is
         *     not in the catalog.
         */
        readonly ReviewModelOut: {
            /** Alias */
            readonly alias: string;
            /** Hosts */
            readonly hosts?: readonly string[];
            /** Locations */
            readonly locations?: readonly ("local" | "eu" | "third_country")[];
            /** Max Class */
            readonly max_class?: string | null;
            /** With Data */
            readonly with_data: boolean;
        };
        /**
         * ReviewOut
         * @description A review.
         */
        readonly ReviewOut: {
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            /** App Name */
            readonly app_name: string | null;
            /** App Slug */
            readonly app_slug: string | null;
            /** Claimed By */
            readonly claimed_by: string | null;
            /** Claimed By Me */
            readonly claimed_by_me: boolean;
            /** Closed At */
            readonly closed_at: string | null;
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /** Data Class */
            readonly data_class?: string | null;
            /** Decisions */
            readonly decisions: readonly components["schemas"]["ReviewDecisionOut"][];
            /**
             * Due At
             * Format: date-time
             */
            readonly due_at: string;
            /** Entries */
            readonly entries: readonly components["schemas"]["ApprovalEntryOut"][];
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Kind */
            readonly kind: string;
            /** My Roles */
            readonly my_roles?: readonly string[];
            /** Purpose */
            readonly purpose?: string | null;
            /** Reach */
            readonly reach?: string | null;
            /**
             * Release Id
             * Format: uuid
             */
            readonly release_id: string;
            /** Release Number */
            readonly release_number?: number | null;
            /** Requested By Name */
            readonly requested_by_name?: string | null;
            /** Required Roles */
            readonly required_roles: readonly string[];
            /** Status */
            readonly status: string;
            /** Team */
            readonly team?: string | null;
            /** Tier */
            readonly tier: string;
            /**
             * Waits For Owner
             * @default false
             */
            readonly waits_for_owner?: boolean;
        };
        /**
         * ReviewPreviewOut
         * @description What the review page can show of the version before the decision (usability review).
         *
         *     ``blocks``: the version is a block app; ``screens`` is its ``app.screens.json``,
         *     which the console renders with its own block runtime on generated sample data
         *     (no gateway call, no real data). ``code``: the version runs its own code, which
         *     is not executed outside the sandbox before approval; the page shows the code.
         */
        readonly ReviewPreviewOut: {
            /**
             * Kind
             * @enum {string}
             */
            readonly kind: "blocks" | "code";
            /** Screens */
            readonly screens?: {
                readonly [key: string]: unknown;
            } | null;
        };
        /**
         * ReviewReassignIn
         * @description Move the review to the approvers of the rule in force today.
         */
        readonly ReviewReassignIn: {
            /** Reason */
            readonly reason: string;
        };
        /**
         * ReviewRejectIn
         * @description Rejection with a mandatory reason.
         */
        readonly ReviewRejectIn: {
            /** Reason */
            readonly reason: string;
            /** Role */
            readonly role: string;
        };
        /**
         * ReviewRoleIn
         * @description Act on one entry of the review.
         *
         *     ``role`` is the entry's ``key``: the name of an approver role
         *     (``team_reviewer``, ``data_owner``, ``iso``, ``dpo``, ``works_council``,
         *     ``peer``) for an entry of that role alone, else ``entry-…``.
         */
        readonly ReviewRoleIn: {
            /** Role */
            readonly role: string;
        };
        /**
         * ReviewTableOut
         * @description One app table of a reviewed release in words: class, personal columns, rights.
         */
        readonly ReviewTableOut: {
            /** Columns */
            readonly columns: number;
            /**
             * Data Class
             * @enum {string}
             */
            readonly data_class: "public" | "internal" | "partner_contact" | "personal" | "employee" | "confidential" | "special" | "professional_secret";
            /** Grants */
            readonly grants: readonly components["schemas"]["ReviewGrantOut"][];
            /** Name */
            readonly name: string;
            /**
             * Not Personal
             * @description Columns and the table the author declared not personal, with the reason.
             */
            readonly not_personal?: readonly components["schemas"]["NotPersonalOut"][];
            /** Personal Columns */
            readonly personal_columns: readonly string[];
        };
        /**
         * ReviewTierOut
         * @description Who approves a tier under the approval rules and the active preset.
         */
        readonly ReviewTierOut: {
            /** Approver Roles */
            readonly approver_roles: readonly string[];
            /** Blocked */
            readonly blocked: boolean;
            /** Entries */
            readonly entries: readonly components["schemas"]["ApprovalEntryOut"][];
            /** Post Review */
            readonly post_review: boolean;
            /** Sla Working Days */
            readonly sla_working_days: number;
            /**
             * Tier
             * @enum {string}
             */
            readonly tier: "G" | "T" | "H" | "K";
        };
        /**
         * ReviewerCapacityOut
         * @description Capacity per tier and warnings (aggregates only).
         */
        readonly ReviewerCapacityOut: {
            /** Per Tier */
            readonly per_tier: readonly components["schemas"]["TierCapacity"][];
            /** Warnings */
            readonly warnings: readonly ("no_holder" | "single_holder" | "overdue_share_high")[];
        };
        /**
         * RevocationFeed
         * @description Entries after ``after_seq`` in order; ``last_seq`` is the highest returned (or given).
         */
        readonly RevocationFeed: {
            /** Items */
            readonly items: readonly components["schemas"]["RevocationItem"][];
            /** Last Seq */
            readonly last_seq: number;
        };
        /**
         * RevocationItem
         * @description One feed entry.
         */
        readonly RevocationItem: {
            /**
             * At
             * Format: date-time
             */
            readonly at: string;
            /** Device Id */
            readonly device_id: string | null;
            /** Kind */
            readonly kind: string;
            /** Seq */
            readonly seq: number;
            /** Sid */
            readonly sid: string | null;
            /** Sub */
            readonly sub: string;
            /** Tenant */
            readonly tenant: string;
        };
        /**
         * RevokeAccessIn
         * @description Why access ends (kept in the governance trail).
         */
        readonly RevokeAccessIn: {
            /** Reason */
            readonly reason: string;
        };
        /**
         * RevokeAccessOut
         * @description Sequence number of the feed entry; the gateway applies it within one poll.
         */
        readonly RevokeAccessOut: {
            /** Revocation Seq */
            readonly revocation_seq: number;
        };
        /**
         * RevokeIn
         * @description Revoke evidence.
         */
        readonly RevokeIn: {
            /** Reason */
            readonly reason: string;
        };
        /**
         * RoleHoldersOut
         * @description How many active accounts hold a platform role.
         */
        readonly RoleHoldersOut: {
            /** Holders */
            readonly holders: number;
            /** Role */
            readonly role: string;
            /** Via Mappings */
            readonly via_mappings: readonly string[];
        };
        /**
         * RoleMappingDocument
         * @description One approved mapping of IdP groups to platform roles.
         */
        readonly RoleMappingDocument: {
            /** Idp Groups */
            readonly idp_groups: readonly string[];
            /** Name */
            readonly name: string;
            /** Qualification */
            readonly qualification: string | null;
            /** Roles */
            readonly roles: readonly string[];
        };
        /**
         * RoleMappingOut
         * @description IdP groups mapped to platform roles (four-eyes configuration).
         */
        readonly RoleMappingOut: {
            /** Idp Groups */
            readonly idp_groups: readonly string[];
            /** Name */
            readonly name: string;
            /** Qualification */
            readonly qualification: string | null;
            /** Roles */
            readonly roles: readonly string[];
        };
        /**
         * RoleMappingsDocument
         * @description All approved role mappings of a tenant.
         */
        readonly RoleMappingsDocument: {
            /** Mappings */
            readonly mappings: readonly components["schemas"]["RoleMappingDocument"][];
            /** Tenant */
            readonly tenant: string;
        };
        /**
         * RuleApproverOut
         * @description An alternative with its id, for the people who edit the rules.
         */
        readonly RuleApproverOut: {
            /** Id */
            readonly id: string;
            /**
             * Kind
             * @enum {string}
             */
            readonly kind: "person" | "group" | "role";
            readonly label?: components["schemas"]["NameOut"] | null;
            /** Problem */
            readonly problem?: ("person_inactive" | "person_erased" | "group_missing" | "group_empty" | "role_empty") | null;
        };
        /**
         * RuleEntryOut
         * @description One entry; ``reachable`` is false when nobody can decide it: such versions wait.
         *
         *     ``only_one``: a single person can decide it. While four eyes are on, that
         *     person's own versions wait, and everybody's while the person is away.
         */
        readonly RuleEntryOut: {
            /** Alternatives */
            readonly alternatives: readonly components["schemas"]["RuleApproverOut"][];
            readonly because?: components["schemas"]["ApprovalBecauseOut"] | null;
            /** Key */
            readonly key: string;
            /** Only One */
            readonly only_one: boolean;
            /**
             * Origin
             * @enum {string}
             */
            readonly origin: "preset" | "rule" | "additional" | "egress" | "works_council";
            /** Reachable */
            readonly reachable: boolean;
        };
        /**
         * RuleOptionOut
         * @description Something a rule can name: ``id`` goes into the document.
         */
        readonly RuleOptionOut: {
            /** Id */
            readonly id: string;
            readonly label: components["schemas"]["NameOut"];
        };
        /**
         * RuleRowOut
         * @description What a version of one tier needs under the rules and the active preset.
         */
        readonly RuleRowOut: {
            /** Choices */
            readonly choices: readonly ("none" | "live_first" | "before_use")[];
            /** Configured */
            readonly configured: boolean;
            /** Days */
            readonly days: number | null;
            /** Entries */
            readonly entries: readonly components["schemas"]["RuleEntryOut"][];
            /**
             * Mode
             * @enum {string}
             */
            readonly mode: "none" | "live_first" | "before_use";
            /** On Overdue */
            readonly on_overdue: ("notify" | "revert_private") | null;
            /**
             * Tier
             * @enum {string}
             */
            readonly tier: "G" | "T" | "H" | "K";
        };
        /**
         * SaveFileIn
         * @description Save one file of a draft (optimistic concurrency on the head commit).
         */
        readonly SaveFileIn: {
            /** Base Commit Id */
            readonly base_commit_id: string;
            /** Content */
            readonly content?: string | null;
            /** Content B64 */
            readonly content_b64?: string | null;
            /**
             * Note
             * @default Edit file
             */
            readonly note?: string;
        };
        /**
         * ScopeDecisionOut
         * @description The decision for one scope with the rule trace.
         */
        readonly ScopeDecisionOut: {
            /** Allow */
            readonly allow: boolean;
            /** Data Class */
            readonly data_class: string;
            /** Kind */
            readonly kind: string;
            /** Obligations */
            readonly obligations: readonly string[];
            /**
             * Outcome
             * @enum {string}
             */
            readonly outcome: "granted" | "granted_with_constraints" | "denied";
            /** Reason Code */
            readonly reason_code: string;
            /** Scope */
            readonly scope: string;
            /** Trace */
            readonly trace: readonly {
                readonly [key: string]: string;
            }[];
        };
        /**
         * SecurityAckIn
         * @description Acknowledge an event.
         */
        readonly SecurityAckIn: {
            /** Note */
            readonly note?: string | null;
        };
        /**
         * SecurityBulkAckIn
         * @description Acknowledge several events with one note (F10).
         */
        readonly SecurityBulkAckIn: {
            /** Ids */
            readonly ids: readonly string[];
            /** Note */
            readonly note: string;
        };
        /**
         * SecurityBulkAckOut
         * @description What a bulk acknowledgement did.
         */
        readonly SecurityBulkAckOut: {
            /** Acknowledged */
            readonly acknowledged: readonly string[];
            /** Skipped */
            readonly skipped: number;
        };
        /**
         * SecurityEventBatch
         * @description Batch of security events.
         */
        readonly SecurityEventBatch: {
            /** Events */
            readonly events: readonly components["schemas"]["SecurityEventIn"][];
        };
        /**
         * SecurityEventIn
         * @description One security event; never payloads, arguments or plain subject ids.
         */
        readonly SecurityEventIn: {
            /** Actor Pseudonym */
            readonly actor_pseudonym?: string | null;
            /** App Id */
            readonly app_id?: string | null;
            /**
             * Count
             * @default 1
             */
            readonly count?: number;
            /** Data Class */
            readonly data_class?: string | null;
            /** Details */
            readonly details?: {
                readonly [key: string]: string | number | boolean | null;
            };
            /** Kind */
            readonly kind: string;
            /**
             * Occurred At
             * Format: date-time
             */
            readonly occurred_at: string;
            /** Reason Code */
            readonly reason_code?: string | null;
            /** Release Id */
            readonly release_id?: string | null;
            /** Scope */
            readonly scope?: string | null;
            /**
             * Severity
             * @enum {string}
             */
            readonly severity: "info" | "warn" | "high" | "critical";
            /** Sink */
            readonly sink?: ("store" | "llm" | "export" | "egress" | "share" | "read") | null;
        };
        /**
         * SecurityEventOut
         * @description A security event (pseudonymous actor, no payloads).
         */
        readonly SecurityEventOut: {
            /** Ack Note */
            readonly ack_note: string | null;
            /** Acknowledged At */
            readonly acknowledged_at: string | null;
            /** Actor Pseudonym */
            readonly actor_pseudonym: string | null;
            /** App Id */
            readonly app_id: string | null;
            /** Count */
            readonly count: number;
            /** Data Class */
            readonly data_class: string | null;
            /** Details */
            readonly details: {
                readonly [key: string]: unknown;
            };
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Kind */
            readonly kind: string;
            /**
             * Occurred At
             * Format: date-time
             */
            readonly occurred_at: string;
            /** Reason Code */
            readonly reason_code: string | null;
            /** Release Id */
            readonly release_id: string | null;
            /** Response */
            readonly response: string | null;
            /** Scope */
            readonly scope: string | null;
            /** Severity */
            readonly severity: string;
            /** Sink */
            readonly sink: string | null;
            /** Source */
            readonly source: string;
        };
        /**
         * SecuritySheetOut
         * @description The security and data-protection sheet of an app's current release.
         */
        readonly SecuritySheetOut: {
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            /** App Name */
            readonly app_name: string;
            /** Approvals */
            readonly approvals: readonly components["schemas"]["SheetApprovalOut"][];
            /** Connector Count */
            readonly connector_count: number;
            /** Connectors */
            readonly connectors?: readonly string[];
            /**
             * Data Class
             * @enum {string}
             */
            readonly data_class: "public" | "internal" | "partner_contact" | "personal" | "employee" | "confidential" | "special" | "professional_secret";
            /** Data Leaves Infrastructure */
            readonly data_leaves_infrastructure: boolean;
            readonly data_sheet: components["schemas"]["ReviewDataSheetOut"];
            /** Egress */
            readonly egress: readonly components["schemas"]["SheetEgressOut"][];
            /** Exports */
            readonly exports: readonly string[];
            readonly files?: components["schemas"]["SheetFilesOut"] | null;
            /**
             * Generated At
             * Format: date-time
             */
            readonly generated_at: string;
            /** Groups */
            readonly groups?: readonly string[];
            /** Media */
            readonly media: readonly string[];
            /** Models */
            readonly models: readonly components["schemas"]["ReviewModelOut"][];
            /** Offline Tables */
            readonly offline_tables: readonly string[];
            /** Personal Data */
            readonly personal_data: boolean;
            /** Purpose */
            readonly purpose: string | null;
            /** Reach */
            readonly reach: string;
            /** Release Number */
            readonly release_number: number;
            /** Released At */
            readonly released_at: string | null;
            /** Team */
            readonly team: string;
            /**
             * View
             * @enum {string}
             */
            readonly view: "user" | "full";
        };
        /**
         * SetupOut
         * @description State of the three setup steps.
         */
        readonly SetupOut: {
            /** Active Connections */
            readonly active_connections: number;
            readonly four_eyes: components["schemas"]["FourEyesOut"];
            /** Reviewers */
            readonly reviewers: number;
            /** Second Reviewer Missing */
            readonly second_reviewer_missing: boolean;
        };
        /**
         * ShareGroupOut
         * @description A directory group offered for sharing.
         */
        readonly ShareGroupOut: {
            /** Id */
            readonly id: string;
            readonly label: components["schemas"]["ShareLabel"];
            /** Mine */
            readonly mine: boolean;
            /** Path */
            readonly path: string;
        };
        /**
         * ShareIn
         * @description A share request: recipients and the role (``viewer`` for now).
         */
        readonly ShareIn: {
            /**
             * Audience Kind
             * @enum {string}
             */
            readonly audience_kind: "only_me" | "persons" | "idp_group" | "organisation";
            /** Principal */
            readonly principal?: string | null;
            /**
             * Role
             * @default viewer
             * @constant
             */
            readonly role?: "viewer";
        };
        /**
         * ShareLabel
         * @description Display name in both interface languages.
         */
        readonly ShareLabel: {
            /** De */
            readonly de: string;
            /** En */
            readonly en: string;
        };
        /**
         * ShareOptionsOut
         * @description What the share dialog offers and the inputs of its fixed texts.
         */
        readonly ShareOptionsOut: {
            /** Audiences */
            readonly audiences: readonly string[];
            /** Connections */
            readonly connections: readonly string[];
            /**
             * Directory
             * @enum {string}
             */
            readonly directory: "ok" | "absent" | "invalid";
            /** Groups */
            readonly groups: readonly components["schemas"]["ShareGroupOut"][];
            /** List Limit */
            readonly list_limit: number;
            /** Tables */
            readonly tables: readonly components["schemas"]["ShareTableOut"][];
        };
        /**
         * ShareOut
         * @description One share of an app.
         */
        readonly ShareOut: {
            /** Audience Kind */
            readonly audience_kind: string;
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            readonly label: components["schemas"]["ShareLabel"] | null;
            /** Principal */
            readonly principal: string | null;
            /** Revoked At */
            readonly revoked_at: string | null;
            /** Role */
            readonly role: string;
            /**
             * State
             * @enum {string}
             */
            readonly state: "pending_review" | "active" | "revoked";
        };
        /**
         * ShareReachOut
         * @description Who may open the app through the audience of its live version.
         */
        readonly ShareReachOut: {
            /** Audience Kind */
            readonly audience_kind: string;
            readonly label: components["schemas"]["ShareLabel"] | null;
            /** Principal */
            readonly principal: string | null;
        };
        /**
         * ShareSubjectOut
         * @description Who a table grant is for: the owners, everyone who may open the app, or a group.
         */
        readonly ShareSubjectOut: {
            /**
             * Audience
             * @default false
             */
            readonly audience?: boolean;
            /** Label */
            readonly label: string | null;
            /** Owner */
            readonly owner: boolean;
        };
        /**
         * ShareTableOut
         * @description One line of the dialog per app table (S-13 no. 4).
         */
        readonly ShareTableOut: {
            /** Readers */
            readonly readers: readonly components["schemas"]["ShareSubjectOut"][];
            /** Table */
            readonly table: string;
            /** Writers */
            readonly writers: readonly components["schemas"]["ShareSubjectOut"][];
        };
        /**
         * SharesOut
         * @description The app's shares; ``owner_active`` is false once the accountable owner left (PLT-68).
         */
        readonly SharesOut: {
            /**
             * After Review
             * @default []
             */
            readonly after_review?: readonly components["schemas"]["ShareReachOut"][];
            /** From Release */
            readonly from_release: readonly components["schemas"]["ShareReachOut"][];
            /** List Decides */
            readonly list_decides: boolean;
            /** Owner Active */
            readonly owner_active: boolean;
            /** Shares */
            readonly shares: readonly components["schemas"]["ShareOut"][];
        };
        /**
         * SheetApprovalOut
         * @description One approval of a version of the app.
         */
        readonly SheetApprovalOut: {
            /** Approver */
            readonly approver?: string | null;
            /**
             * Decided At
             * Format: date-time
             */
            readonly decided_at: string;
            /** Release Number */
            readonly release_number: number;
            /** Role */
            readonly role: string;
            /**
             * Self Approval
             * @default false
             */
            readonly self_approval?: boolean;
        };
        /**
         * SheetEgressOut
         * @description One channel data may leave the app through; targets only in the full view.
         */
        readonly SheetEgressOut: {
            /**
             * Channel
             * @enum {string}
             */
            readonly channel: "workflow" | "mail" | "web_search" | "flow";
            /** Count */
            readonly count: number;
            /** Targets */
            readonly targets?: readonly string[];
        };
        /**
         * SheetFilesOut
         * @description How the app keeps files people pick (ADR-0117); ``None`` on the sheet without files.
         */
        readonly SheetFilesOut: {
            /**
             * Data Class
             * @enum {string}
             */
            readonly data_class: "public" | "internal" | "partner_contact" | "personal" | "employee" | "confidential" | "special" | "professional_secret";
            /** Kinds */
            readonly kinds?: readonly string[];
            /** Max Bytes */
            readonly max_bytes?: number | null;
            /** Retention Days */
            readonly retention_days?: number | null;
            /**
             * Scanner
             * @default unknown
             * @enum {string}
             */
            readonly scanner?: "on" | "off" | "unknown";
            /**
             * Scanner Required
             * @default false
             */
            readonly scanner_required?: boolean;
        };
        /**
         * SimilarAppOut
         * @description A visible app that looks like the one being planned (duplicate hint).
         */
        readonly SimilarAppOut: {
            /** Description */
            readonly description: string;
            /** Features */
            readonly features?: readonly ("display" | "voice")[];
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Matched Terms */
            readonly matched_terms: readonly string[];
            /** Name */
            readonly name: string;
            /** Purpose */
            readonly purpose: string | null;
            /** Score */
            readonly score: number;
            /** Slug */
            readonly slug: string;
            /** Team */
            readonly team: string;
            /** Tier */
            readonly tier: string | null;
        };
        /**
         * SimilarAppsOut
         * @description Visible apps with a similar purpose, best match first, plus registered legacy tools.
         */
        readonly SimilarAppsOut: {
            /** Items */
            readonly items: readonly components["schemas"]["SimilarAppOut"][];
            /** Legacy Tools */
            readonly legacy_tools: number;
        };
        /**
         * SinkCheckOut
         * @description Whether the session's highest label may reach a sink.
         */
        readonly SinkCheckOut: {
            /** Allowed */
            readonly allowed: boolean;
            /** Label */
            readonly label: string;
            /** Obligations */
            readonly obligations: readonly string[];
            /** Reason Code */
            readonly reason_code: string;
            /** Scope */
            readonly scope: string | null;
            /** Sink */
            readonly sink: string;
            /** Target */
            readonly target: string;
        };
        /**
         * StorageUseIn
         * @description What one app keeps now; unknown fields of a newer gateway are ignored.
         */
        readonly StorageUseIn: {
            /** App Id */
            readonly app_id: string;
            /** File Bytes */
            readonly file_bytes: number;
            /** Store Rows */
            readonly store_rows: number;
        };
        /**
         * StorageUseReport
         * @description Absolute numbers per app, as the gateway counted them.
         */
        readonly StorageUseReport: {
            /** Apps */
            readonly apps: readonly components["schemas"]["StorageUseIn"][];
        };
        /**
         * StoredOut
         * @description ``stored`` is false for a refused bundle (hash, size, lease, budget).
         */
        readonly StoredOut: {
            /** Stored */
            readonly stored: boolean;
        };
        /**
         * StudioNoticeOut
         * @description One notice: what the texts need and the recipients, never a member list.
         */
        readonly StudioNoticeOut: {
            /** Actor Name */
            readonly actor_name: string | null;
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            /** Decision */
            readonly decision: ("approved" | "rejected") | null;
            /** Groups */
            readonly groups: readonly string[];
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /**
             * Kind
             * @enum {string}
             */
            readonly kind: "review_result" | "app_shared";
            /** Link */
            readonly link: string;
            /** Organisation */
            readonly organisation: boolean;
            /** Persons */
            readonly persons: readonly string[];
            /** Shared With */
            readonly shared_with: string | null;
            /**
             * Shared With Organisation
             * @default false
             */
            readonly shared_with_organisation?: boolean;
            /** Skip */
            readonly skip: readonly string[];
            /** Title */
            readonly title: string;
            /** Version */
            readonly version: number;
            /**
             * Waits For Owner
             * @default false
             */
            readonly waits_for_owner?: boolean;
        };
        /**
         * SubjectEraseIn
         * @description Request erasure for a searched request.
         */
        readonly SubjectEraseIn: {
            /**
             * Request Id
             * Format: uuid
             */
            readonly request_id: string;
        };
        /**
         * SubjectExportTableOut
         * @description Rows of one app table for a data subject (Art. 15 copy; content is the subject's data).
         */
        readonly SubjectExportTableOut: {
            /** App */
            readonly app: string;
            /** Data Class */
            readonly data_class: string | null;
            /** Rows */
            readonly rows: readonly {
                readonly [key: string]: unknown;
            }[];
            /** Table */
            readonly table: string;
        };
        /**
         * SubjectListOut
         * @description How many entries of one of the platform's own lists a request covers.
         */
        readonly SubjectListOut: {
            /** Entries */
            readonly entries: number;
            /**
             * Table
             * @enum {string}
             */
            readonly table: "flow_run_starts" | "flow_enable_requests" | "personal_apps" | "approver_names";
        };
        /**
         * SubjectMatchOut
         * @description Rows found for a data subject in one app table.
         */
        readonly SubjectMatchOut: {
            /** App */
            readonly app: string;
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            /** Data Class */
            readonly data_class: ("public" | "internal" | "partner_contact" | "personal" | "employee" | "confidential" | "special" | "professional_secret") | null;
            /** Rows */
            readonly rows: number;
            /** Table */
            readonly table: string;
            /**
             * Written
             * @default false
             */
            readonly written?: boolean;
        };
        /**
         * SubjectRequestCloseIn
         * @description Close a correction request (Art. 16): done, or rejected with a reason.
         */
        readonly SubjectRequestCloseIn: {
            /**
             * Outcome
             * @enum {string}
             */
            readonly outcome: "done" | "rejected";
            /** Reason */
            readonly reason?: string | null;
        };
        /**
         * SubjectRequestOut
         * @description A data subject request (no identifiers).
         */
        readonly SubjectRequestOut: {
            /** Approved By Name */
            readonly approved_by_name?: string | null;
            /** Completed At */
            readonly completed_at: string | null;
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /**
             * Due At
             * Format: date-time
             * @description Until when the person must have an answer: one calendar month.
             */
            readonly due_at: string;
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Kind */
            readonly kind: string;
            /** Matched Accounts */
            readonly matched_accounts?: number | null;
            /** Note */
            readonly note?: string | null;
            /**
             * Own Lists
             * @default []
             */
            readonly own_lists?: readonly components["schemas"]["SubjectListOut"][];
            /** Person Name */
            readonly person_name?: string | null;
            /** Reference */
            readonly reference: string;
            /** Results */
            readonly results: readonly {
                readonly [key: string]: unknown;
            }[];
            /** Status */
            readonly status: string;
        };
        /**
         * SubjectRequestRejectIn
         * @description Reject a request (another person while the platform four-eyes setting is on).
         */
        readonly SubjectRequestRejectIn: {
            /** Reason */
            readonly reason?: string | null;
        };
        /**
         * SubjectRequestSummaryOut
         * @description A data subject request in the coordinators' list (no identifiers).
         */
        readonly SubjectRequestSummaryOut: {
            /** Completed At */
            readonly completed_at: string | null;
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /**
             * Due At
             * Format: date-time
             * @description Until when the person must have an answer: one calendar month.
             */
            readonly due_at: string;
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Is Own */
            readonly is_own: boolean;
            /**
             * Kind
             * @enum {string}
             */
            readonly kind: "access" | "erasure" | "rectification";
            /** Matches */
            readonly matches: readonly components["schemas"]["SubjectMatchOut"][];
            /** Reference */
            readonly reference: string;
            /**
             * State
             * @enum {string}
             */
            readonly state: "awaiting_second_person" | "approved" | "completed" | "rejected" | "searching" | "open";
            /** Status */
            readonly status: string;
        };
        /**
         * SubjectSearchIn
         * @description Open a data subject request.
         */
        readonly SubjectSearchIn: {
            /** Identifiers */
            readonly identifiers: readonly string[];
            /**
             * Kind
             * @default access
             * @enum {string}
             */
            readonly kind?: "access" | "erasure";
            /** Reference */
            readonly reference: string;
        };
        /**
         * TaskDecideOut
         * @description Where and how the item is decided: never in the list itself.
         */
        readonly TaskDecideOut: {
            /**
             * Max Age S
             * @default 300
             */
            readonly max_age_s?: number;
            /**
             * One Click
             * @default false
             * @constant
             */
            readonly one_click?: false;
            /**
             * Where
             * @default studio
             * @constant
             */
            readonly where?: "studio";
        };
        /**
         * TaskItemOut
         * @description One ``papaia.task-item/1`` item.
         */
        readonly TaskItemOut: {
            /** Created At */
            readonly created_at: string | null;
            readonly decide?: components["schemas"]["TaskDecideOut"];
            /** Due At */
            readonly due_at: string | null;
            /** Folder */
            readonly folder: string | null;
            /**
             * Format
             * @default papaia.task-item/1
             * @constant
             */
            readonly format?: "papaia.task-item/1";
            /** Href */
            readonly href: string;
            /** Id */
            readonly id: string;
            /**
             * Kind
             * @enum {string}
             */
            readonly kind: "review" | "deputy_review" | "kill_confirmation" | "policy_change" | "config_change" | "branding_change" | "catalog_change" | "tool_change" | "privacy_request" | "app_view" | "assigned_entry" | "build_request" | "integration_request" | "approval_unreachable";
            readonly open_in?: components["schemas"]["TaskOpenInOut"] | null;
            /** Ref */
            readonly ref?: {
                readonly [key: string]: string;
            };
            /** Risk Level */
            readonly risk_level?: ("G" | "T" | "H" | "K") | null;
            /**
             * Source
             * @default studio
             * @constant
             */
            readonly source?: "studio";
            /** Subject */
            readonly subject: string | null;
            readonly title: components["schemas"]["TaskTitleOut"];
        };
        /**
         * TaskListOut
         * @description The caller's open items, due ones first, then the newest (``#/$defs/list``).
         */
        readonly TaskListOut: {
            /**
             * Format
             * @default papaia.task-item/1
             * @constant
             */
            readonly format?: "papaia.task-item/1";
            /** Tasks */
            readonly tasks: readonly components["schemas"]["TaskItemOut"][];
        };
        /**
         * TaskOpenInOut
         * @description User interface of another module that opens the item (``open_in``): ids only, no URL.
         */
        readonly TaskOpenInOut: {
            /**
             * Id
             * @constant
             */
            readonly id: "studio";
            /**
             * Module
             * @constant
             */
            readonly module: "manager";
            /**
             * Target
             * @constant
             */
            readonly target: "roles";
        };
        /**
         * TaskSummaryOut
         * @description The caller's counts (``#/$defs/summary``); ``open`` may exceed the list's length.
         */
        readonly TaskSummaryOut: {
            /** Open */
            readonly open: number;
            /** Overdue */
            readonly overdue: number;
            /** Revision */
            readonly revision: string;
        };
        /**
         * TaskTitleOut
         * @description The item's title in both console languages, from fixed sentences.
         */
        readonly TaskTitleOut: {
            /** De */
            readonly de: string;
            /** En */
            readonly en: string;
        };
        /**
         * TeamChangeOut
         * @description The team in the draft's manifest differs from the app's current team.
         */
        readonly TeamChangeOut: {
            /** After */
            readonly after: string;
            /** Before */
            readonly before: string;
        };
        /**
         * TeamOptionOut
         * @description A team the author belongs to.
         */
        readonly TeamOptionOut: {
            /** Display Name */
            readonly display_name: string;
            /** Name */
            readonly name: string;
        };
        /**
         * TenantSettings
         * @description Per-tenant settings (validated; unknown keys are refused).
         */
        readonly TenantSettings: {
            /**
             * Anomaly Response
             * @default notify
             * @enum {string}
             */
            readonly anomaly_response?: "notify" | "freeze" | "kill";
            /**
             * Anomaly Spike Factor
             * @default 5
             */
            readonly anomaly_spike_factor?: number;
            /** App Daily Row Budget */
            readonly app_daily_row_budget?: number | null;
            /**
             * Default Locale
             * @default de
             * @enum {string}
             */
            readonly default_locale?: "de" | "en";
            /** Display Name */
            readonly display_name?: string | null;
            /** Escalation Contact */
            readonly escalation_contact?: string | null;
            /**
             * Internal Mail Domains
             * @default []
             */
            readonly internal_mail_domains?: readonly string[];
            /**
             * Link Allow Hosts
             * @default []
             */
            readonly link_allow_hosts?: readonly string[];
            /**
             * Link Allow Unlisted
             * @default false
             */
            readonly link_allow_unlisted?: boolean;
            /**
             * Problem Report Retention Days
             * @default 180
             */
            readonly problem_report_retention_days?: number;
            /**
             * Security Event Retention Days
             * @default 365
             */
            readonly security_event_retention_days?: number;
            /** Size Profile */
            readonly size_profile?: ("small" | "professional" | "midsize" | "large") | null;
            /** Support Contact */
            readonly support_contact?: string | null;
            /** User Daily Row Budget */
            readonly user_daily_row_budget?: number | null;
            /**
             * Works Council Present
             * @default false
             */
            readonly works_council_present?: boolean;
        };
        /**
         * TenantSettingsOut
         * @description Tenant settings plus the active preset.
         */
        readonly TenantSettingsOut: {
            /** Active Preset */
            readonly active_preset: string;
            /** Active Preset Version */
            readonly active_preset_version: number | null;
            /** Builtin Presets */
            readonly builtin_presets: readonly string[];
            /** Pending Change Id */
            readonly pending_change_id?: string | null;
            /** Settings */
            readonly settings: {
                readonly [key: string]: unknown;
            };
            /** Version */
            readonly version: number | null;
        };
        /**
         * TierCapacity
         * @description Aggregated review load of one tier.
         */
        readonly TierCapacity: {
            /** Holders With Deputy */
            readonly holders_with_deputy: number;
            /** Median Hours To Decision 90D */
            readonly median_hours_to_decision_90d: number | null;
            /** Open */
            readonly open: number;
            /** Overdue */
            readonly overdue: number;
            /** Role Holders */
            readonly role_holders: number;
            /** Tier */
            readonly tier: string;
        };
        /**
         * TokenExchangeIn
         * @description How the gateway obtains an IdP token for a ``token_exchange`` connector.
         */
        readonly TokenExchangeIn: {
            /** Audience */
            readonly audience?: string | null;
            /** Client Id */
            readonly client_id: string;
            /** Client Secret Ref */
            readonly client_secret_ref: string;
            /**
             * Kind
             * @enum {string}
             */
            readonly kind: "rfc8693" | "entra_obo";
            /** Scope */
            readonly scope?: string | null;
            /** Token Endpoint */
            readonly token_endpoint: string;
        };
        /**
         * ToolAccessOut
         * @description One access mode of a tool, up to the tool's maximum.
         */
        readonly ToolAccessOut: {
            /**
             * Access
             * @enum {string}
             */
            readonly access: "read" | "write" | "delete";
            /** Allowed */
            readonly allowed: boolean;
            /** Reason Code */
            readonly reason_code: string;
            /** Required Level */
            readonly required_level: string;
            /**
             * Tier
             * @enum {string}
             */
            readonly tier: "G" | "T" | "H" | "K";
        };
        /**
         * ToolArgumentOut
         * @description One top-level argument of a pinned tool.
         */
        readonly ToolArgumentOut: {
            /** Description */
            readonly description?: string | null;
            /** Enum */
            readonly enum?: readonly (string | number)[] | null;
            /** Maximum */
            readonly maximum?: number | null;
            /** Type */
            readonly type?: string | null;
        };
        /**
         * ToolChangeOut
         * @description A pending weakening of a tool's protection, waiting for a data owner (F2).
         */
        readonly ToolChangeOut: {
            /** Connector */
            readonly connector: string;
            readonly current: components["schemas"]["ToolProtection"];
            /** Mine */
            readonly mine: boolean;
            readonly proposed: components["schemas"]["ToolProtection"];
            /** Proposed At */
            readonly proposed_at: string | null;
            /** Proposed By Name */
            readonly proposed_by_name: string | null;
            /** Tool */
            readonly tool: string;
        };
        /**
         * ToolFieldOut
         * @description One field of the entries a tool answers with.
         */
        readonly ToolFieldOut: {
            /** Name */
            readonly name: string;
            /** Options */
            readonly options?: readonly string[] | null;
            /** Type */
            readonly type?: ("text" | "number" | "boolean" | "date" | "datetime") | null;
        };
        /**
         * ToolInputOut
         * @description Compact form of a pinned input schema: top-level arguments and the required ones.
         */
        readonly ToolInputOut: {
            /** Properties */
            readonly properties: {
                readonly [key: string]: components["schemas"]["ToolArgumentOut"];
            };
            /** Required */
            readonly required: readonly string[];
        };
        /**
         * ToolListOut
         * @description A list of entries in the answer of a tool.
         */
        readonly ToolListOut: {
            /** Fields */
            readonly fields: readonly components["schemas"]["ToolFieldOut"][];
            /** Path */
            readonly path: string;
        };
        /**
         * ToolOptionOut
         * @description A pinned tool the author may use.
         */
        readonly ToolOptionOut: {
            /** Access */
            readonly access: readonly components["schemas"]["ToolAccessOut"][];
            /** Arguments */
            readonly arguments: readonly string[];
            /** Data Class */
            readonly data_class: string;
            /** Description */
            readonly description: string;
            readonly input_schema: components["schemas"]["ToolInputOut"];
            /**
             * Max Access
             * @enum {string}
             */
            readonly max_access: "read" | "write" | "delete";
            /** Name */
            readonly name: string;
            /** Output Lists */
            readonly output_lists: readonly components["schemas"]["ToolListOut"][];
        };
        /**
         * ToolOut
         * @description A pinned tool with drift state.
         */
        readonly ToolOut: {
            /** Access */
            readonly access: string;
            /** Data Class */
            readonly data_class: string;
            /** Drift */
            readonly drift: boolean;
            /** Missing */
            readonly missing: boolean;
            /** Name */
            readonly name: string;
            /** Observed At */
            readonly observed_at: string | null;
            /** Observed Schema Hash */
            readonly observed_schema_hash: string | null;
            /** Pending Change */
            readonly pending_change?: {
                readonly [key: string]: unknown;
            } | null;
            /**
             * Pinned At
             * Format: date-time
             */
            readonly pinned_at: string;
            /** Required Groups */
            readonly required_groups: readonly string[];
            /** Schema Hash */
            readonly schema_hash: string;
        };
        /**
         * ToolPin
         * @description Pin a tool with its definition as the MCP server lists it.
         */
        readonly ToolPin: {
            /**
             * Access
             * @default read
             * @enum {string}
             */
            readonly access?: "read" | "write" | "delete";
            readonly data_class: components["schemas"]["DataClass"];
            /** Description */
            readonly description?: string | null;
            /** Input Schema */
            readonly input_schema?: {
                readonly [key: string]: unknown;
            };
            /** Name */
            readonly name: string;
            /** Output Schema */
            readonly output_schema?: {
                readonly [key: string]: unknown;
            } | null;
            /** Required Groups */
            readonly required_groups?: readonly string[];
        };
        /**
         * ToolPins
         * @description Pin (or re-pin) several tools at once.
         */
        readonly ToolPins: {
            /** Tools */
            readonly tools: readonly components["schemas"]["ToolPin"][];
        };
        /**
         * ToolProtection
         * @description Access, data class and groups of a tool.
         */
        readonly ToolProtection: {
            /** Access */
            readonly access: string;
            /** Data Class */
            readonly data_class: string;
            /** Required Groups */
            readonly required_groups: readonly string[];
        };
        /**
         * TrailEventOut
         * @description A trail event.
         */
        readonly TrailEventOut: {
            /** Actor */
            readonly actor: string | null;
            /** App Id */
            readonly app_id?: string | null;
            /** App Name */
            readonly app_name?: string | null;
            /** Body */
            readonly body: {
                readonly [key: string]: unknown;
            };
            /** Event Type */
            readonly event_type: string;
            /** Hash */
            readonly hash: string;
            /**
             * Occurred At
             * Format: date-time
             */
            readonly occurred_at: string;
            /** Prev Hash */
            readonly prev_hash: string;
            /** Seq */
            readonly seq: number;
        };
        /**
         * TrailPage
         * @description A page of trail events (ordered by sequence, ascending or descending).
         */
        readonly TrailPage: {
            /** Items */
            readonly items: readonly components["schemas"]["TrailEventOut"][];
            /** Next After Seq */
            readonly next_after_seq: number | null;
            /** Next Before Seq */
            readonly next_before_seq?: number | null;
        };
        /**
         * TrailVerifyOut
         * @description Chain verification result.
         */
        readonly TrailVerifyOut: {
            /** Anchor Day */
            readonly anchor_day: string | null;
            /** Checked */
            readonly checked: number;
            /** First Invalid Seq */
            readonly first_invalid_seq: number | null;
            /** Last Hash */
            readonly last_hash: string;
            /** Last Seq */
            readonly last_seq: number | null;
            /** Ok */
            readonly ok: boolean;
        };
        /**
         * UiProfileOut
         * @description What the console hides or shows (display only; the server enforces everything).
         */
        readonly UiProfileOut: {
            /** Hidden Areas */
            readonly hidden_areas: readonly string[];
            /**
             * Module Audit View
             * @default true
             */
            readonly module_audit_view?: boolean;
            /** Size Profile */
            readonly size_profile: ("small" | "professional" | "midsize" | "large") | null;
            /** Works Council Features */
            readonly works_council_features: boolean;
            /**
             * Works Council Pending
             * @default 0
             */
            readonly works_council_pending?: number;
        };
        /**
         * UsageEntry
         * @description Aggregated usage of one app on one day.
         */
        readonly UsageEntry: {
            /**
             * App Id
             * Format: uuid
             */
            readonly app_id: string;
            /** Calls */
            readonly calls: number;
            /**
             * Day
             * Format: date
             */
            readonly day: string;
            /** Distinct Users */
            readonly distinct_users: number;
            /** Llm Tokens */
            readonly llm_tokens?: number | null;
        };
        /**
         * UsageReport
         * @description Batch of usage entries.
         */
        readonly UsageReport: {
            /** Entries */
            readonly entries: readonly components["schemas"]["UsageEntry"][];
        };
        /**
         * UserContextIn
         * @description Which claim names the person for row-level security (S5, PostgreSQL only).
         *
         *     Default ``sub``: the one claim the person can never change (RT-11). The
         *     gateway uses ``email`` only when the IdP marks it verified, and
         *     ``preferred_username`` is safe only where people cannot edit it.
         */
        readonly UserContextIn: {
            /**
             * Groups
             * @default true
             */
            readonly groups?: boolean;
            /**
             * User Claim
             * @default sub
             * @enum {string}
             */
            readonly user_claim?: "preferred_username" | "sub" | "email";
        };
        /**
         * UserDetailOut
         * @description An account with qualification evidence and effective app access.
         */
        readonly UserDetailOut: {
            /** Account Type */
            readonly account_type: string;
            /** Active */
            readonly active: boolean;
            /** Apps */
            readonly apps: readonly {
                readonly [key: string]: unknown;
            }[];
            /** Department */
            readonly department: string | null;
            /** Display Name */
            readonly display_name: string | null;
            /** Evidence */
            readonly evidence: readonly components["schemas"]["EvidenceAdminOut"][];
            /** Groups */
            readonly groups: readonly string[];
            /** Last Seen At */
            readonly last_seen_at: string | null;
            /** Qualification */
            readonly qualification: string;
            /** Qualification State */
            readonly qualification_state: string;
            /** Roles */
            readonly roles: readonly string[];
            /** Sub */
            readonly sub: string;
        };
        /**
         * UserOut
         * @description An account from the principal cache.
         */
        readonly UserOut: {
            /** Account Type */
            readonly account_type: string;
            /** Active */
            readonly active: boolean;
            /** Department */
            readonly department: string | null;
            /** Display Name */
            readonly display_name: string | null;
            /** Groups */
            readonly groups: readonly string[];
            /** Last Seen At */
            readonly last_seen_at: string | null;
            /** Roles */
            readonly roles: readonly string[];
            /** Sub */
            readonly sub: string;
        };
        /** ValidationError */
        readonly ValidationError: {
            /** Context */
            readonly ctx?: Record<string, never>;
            /** Input */
            readonly input?: unknown;
            /** Location */
            readonly loc: readonly (string | number)[];
            /** Message */
            readonly msg: string;
            /** Error Type */
            readonly type: string;
        };
        /**
         * VerifyIn
         * @description Either an enrolment code (exchanged once) or a device id with its secret.
         */
        readonly VerifyIn: {
            /** Device Id */
            readonly device_id?: string | null;
            /** Enrolment Code */
            readonly enrolment_code?: string | null;
            /** Secret */
            readonly secret?: string | null;
            /** Tenant */
            readonly tenant: string;
        };
        /**
         * VersionInfo
         * @description Change indicators polled every second.
         */
        readonly VersionInfo: {
            /** Policy Version */
            readonly policy_version: number;
            /**
             * Revocation Seq
             * @default 0
             */
            readonly revocation_seq?: number;
            /** Version */
            readonly version: number;
        };
        /**
         * VersionRef
         * @description An identifier with its version in papaia Data.
         */
        readonly VersionRef: {
            /** Id */
            readonly id: string;
            /** Version */
            readonly version: number;
        };
        /**
         * ViewColumnOut
         * @description A result column of a data view.
         */
        readonly ViewColumnOut: {
            /** Data Class */
            readonly data_class?: string | null;
            /** Name */
            readonly name: string;
            /** Type */
            readonly type?: string | null;
        };
        /**
         * ViewIn
         * @description Register or update a data view (ADR-0006).
         *
         *     ``query`` is SQL (PostgreSQL, MS SQL), a REST path or OData entity set, or
         *     a DAX query (Power BI); file sources use ``file_view`` instead (C3).
         */
        readonly ViewIn: {
            /**
             * Aggregating
             * @default false
             */
            readonly aggregating?: boolean;
            /** Columns */
            readonly columns?: readonly string[];
            readonly data_class: components["schemas"]["DataClass"];
            /**
             * Enabled
             * @default true
             */
            readonly enabled?: boolean;
            readonly file_view?: components["schemas"]["FileViewIn"] | null;
            /**
             * K Column
             * @default n
             */
            readonly k_column?: string;
            /** K Min */
            readonly k_min?: number | null;
            /**
             * Max Rows
             * @default 1000
             */
            readonly max_rows?: number;
            /** Name */
            readonly name: string;
            /** Owner */
            readonly owner: string;
            /** Params */
            readonly params?: {
                readonly [key: string]: components["schemas"]["ViewParamSpec"];
            };
            /** Purpose */
            readonly purpose: string;
            /**
             * Query
             * @default
             */
            readonly query?: string;
            /** Required Groups */
            readonly required_groups?: readonly string[];
            /** Rows Path */
            readonly rows_path?: string | null;
            /** Source */
            readonly source: string;
            /** Stale After Hours */
            readonly stale_after_hours?: number | null;
        };
        /**
         * ViewOptionOut
         * @description A data view the author may use.
         */
        readonly ViewOptionOut: {
            /** Aggregating */
            readonly aggregating: boolean;
            /** Columns */
            readonly columns: readonly components["schemas"]["ViewColumnOut"][];
            /** Data Class */
            readonly data_class: string;
            readonly decision: components["schemas"]["OptionDecisionOut"];
            /** Identity Mode */
            readonly identity_mode: string;
            /** Name */
            readonly name: string;
            /** Params */
            readonly params: readonly components["schemas"]["ViewParamOut"][];
            /** Purpose */
            readonly purpose: string;
            /** Works Council */
            readonly works_council: boolean;
        };
        /**
         * ViewOut
         * @description A data view.
         */
        readonly ViewOut: {
            /** Aggregating */
            readonly aggregating: boolean;
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /** Data Class */
            readonly data_class: string;
            /** Definition */
            readonly definition: {
                readonly [key: string]: unknown;
            };
            /** Enabled */
            readonly enabled: boolean;
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /**
             * Identity Mode
             * @default service
             * @enum {string}
             */
            readonly identity_mode?: "service" | "user_context" | "user_token";
            /** K Min */
            readonly k_min: number | null;
            /** Name */
            readonly name: string;
            /** Owner Sub */
            readonly owner_sub: string;
            /** Params */
            readonly params: {
                readonly [key: string]: unknown;
            };
            /** Pending Change Id */
            readonly pending_change_id?: string | null;
            /** Purpose */
            readonly purpose: string;
            /** Required Groups */
            readonly required_groups: readonly string[];
        };
        /**
         * ViewParamOut
         * @description A declared parameter of a data view.
         */
        readonly ViewParamOut: {
            /** Enum */
            readonly enum: readonly (string | number)[];
            /** Name */
            readonly name: string;
            /** Required */
            readonly required: boolean;
            /** Type */
            readonly type: string;
        };
        /**
         * ViewParamSpec
         * @description A declared view parameter; undeclared parameters are rejected by the gateway.
         */
        readonly ViewParamSpec: {
            /** Enum */
            readonly enum?: readonly (string | number)[] | null;
            /**
             * Max Length
             * @default 256
             */
            readonly max_length?: number;
            /**
             * Required
             * @default false
             */
            readonly required?: boolean;
            /**
             * Type
             * @enum {string}
             */
            readonly type: "string" | "integer" | "number" | "boolean" | "date";
        };
        /**
         * WcDigestIn
         * @description New digest settings of the caller.
         */
        readonly WcDigestIn: {
            /**
             * Cadence
             * @default weekly
             * @enum {string}
             */
            readonly cadence?: "weekly" | "daily";
            /** Enabled */
            readonly enabled: boolean;
            /**
             * Immediate
             * @default true
             */
            readonly immediate?: boolean;
            /** Locale */
            readonly locale?: ("de" | "en") | null;
        };
        /**
         * WcDigestOut
         * @description The caller's mail digest settings (M8, ADR-0056).
         *
         *     ``available`` is false while the operator has not switched the digest on.
         *     The address itself is never returned, only a hint to recognise it;
         *     ``address_known`` is false until a works-council request carried an
         *     IdP-verified address, ``address_refused`` when that address lies outside
         *     the organisation's mail domains.
         */
        readonly WcDigestOut: {
            /** Address Hint */
            readonly address_hint: string | null;
            /** Address Known */
            readonly address_known: boolean;
            /** Address Refused */
            readonly address_refused: boolean;
            /** Available */
            readonly available: boolean;
            /**
             * Cadence
             * @enum {string}
             */
            readonly cadence: "weekly" | "daily";
            /**
             * Effective Locale
             * @enum {string}
             */
            readonly effective_locale: "de" | "en";
            /** Enabled */
            readonly enabled: boolean;
            /** Immediate */
            readonly immediate: boolean;
            /** Last Sent At */
            readonly last_sent_at: string | null;
            /** Locale */
            readonly locale: ("de" | "en") | null;
        };
        /**
         * WcFeedItemOut
         * @description A feed item as the works council sees it.
         */
        readonly WcFeedItemOut: {
            /** Agreement Ref */
            readonly agreement_ref: string | null;
            /** App */
            readonly app: {
                readonly [key: string]: string | null;
            };
            /** Can Object */
            readonly can_object: boolean;
            /** Carried From */
            readonly carried_from?: string | null;
            /**
             * Category
             * @enum {string}
             */
            readonly category: "allowed" | "case_by_case";
            /** Days Left */
            readonly days_left: number | null;
            /** Decided At */
            readonly decided_at: string | null;
            /** Feed Mode */
            readonly feed_mode?: ("hold_until_deadline" | "live_during_period") | null;
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Objection Deadline */
            readonly objection_deadline: string | null;
            /** Objections */
            readonly objections?: readonly components["schemas"]["WcObjectionOut"][] | null;
            /**
             * Published At
             * Format: date-time
             */
            readonly published_at: string;
            /**
             * Purpose
             * @default
             */
            readonly purpose?: string;
            /** Purpose Category */
            readonly purpose_category: string;
            /** Release Number */
            readonly release_number: number;
            /** Release Status */
            readonly release_status: string;
            /** Review Waiting */
            readonly review_waiting?: string | null;
            /**
             * Sources
             * @default []
             */
            readonly sources?: readonly components["schemas"]["WcSourceOut"][];
            /**
             * Status
             * @enum {string}
             */
            readonly status: "open" | "objected" | "awaiting_decision" | "deemed_consented" | "agreed";
            /** Summary */
            readonly summary: {
                readonly [key: string]: unknown;
            };
        };
        /**
         * WcObjectionOut
         * @description One objection. The objecting person is not named (spec: no individual data).
         */
        readonly WcObjectionOut: {
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /**
             * Is Own
             * @default false
             */
            readonly is_own?: boolean;
            /**
             * Raised At
             * Format: date-time
             */
            readonly raised_at: string;
            /** Reason */
            readonly reason: string;
            /** Withdrawn At */
            readonly withdrawn_at: string | null;
        };
        /**
         * WcSourceOut
         * @description A data source of the app in words a works council can judge (UI-08).
         *
         *     ``name`` is the technical name from the summary; ``purpose`` is the data
         *     view's stated purpose, ``None`` for connectors and for entries that no
         *     longer exist. No addresses, no SQL, no personal data.
         */
        readonly WcSourceOut: {
            /** Aggregating */
            readonly aggregating?: boolean | null;
            /** K Min */
            readonly k_min?: number | null;
            /**
             * Kind
             * @enum {string}
             */
            readonly kind: "view" | "connector" | "unknown";
            /** Name */
            readonly name: string;
            /** Purpose */
            readonly purpose?: string | null;
        };
        /**
         * WithdrawIn
         * @description Optional note on a withdrawal.
         *
         *     Without ``resolution_ref`` only the caller's own objection is withdrawn.
         *     With it, every standing objection is withdrawn as a decision of the
         *     works-council body, and the reference is recorded in the trail (RT-16).
         */
        readonly WithdrawIn: {
            /**
             * Note
             * @default
             */
            readonly note?: string;
            /** Resolution Ref */
            readonly resolution_ref?: string | null;
        };
        /**
         * WorksCouncilItemOut
         * @description An app release that involves the works council (no individual performance data).
         */
        readonly WorksCouncilItemOut: {
            /** Active Users */
            readonly active_users: number | null;
            /** App */
            readonly app: {
                readonly [key: string]: string;
            };
            /**
             * Category
             * @enum {string}
             */
            readonly category: "allowed" | "case_by_case" | "forbidden";
            /**
             * Created At
             * Format: date-time
             */
            readonly created_at: string;
            /** Data Classes */
            readonly data_classes: readonly ("public" | "internal" | "partner_contact" | "personal" | "employee" | "confidential" | "special" | "professional_secret")[];
            /**
             * Id
             * Format: uuid
             */
            readonly id: string;
            /** Objection Deadline */
            readonly objection_deadline: string | null;
            /** Purpose */
            readonly purpose: string | null;
            /** Reach */
            readonly reach: string;
            /** Release Number */
            readonly release_number: number;
            /**
             * State
             * @enum {string}
             */
            readonly state: "information" | "pending" | "approved" | "objected" | "blocked";
        };
        /**
         * WriteAction
         * @description How one function writes (wire model shared by control plane and gateway).
         */
        readonly WriteAction: {
            /**
             * Affects
             * @default []
             */
            readonly affects?: readonly string[];
            /**
             * Effect
             * @enum {string}
             */
            readonly effect: "write" | "send" | "delete";
            /** Resource */
            readonly resource?: string | null;
            /** Title */
            readonly title?: {
                readonly [key: string]: string;
            };
            /** Undo */
            readonly undo?: string | null;
        };
        /**
         * ClaimIn
         * @description How many sources the caller fetches now.
         */
        readonly papaia_studio_control_plane__api__app_catalog_internal__ClaimIn: {
            /**
             * Limit
             * @default 5
             */
            readonly limit?: number;
        };
        /**
         * ClaimOut
         * @description Sources leased to the caller.
         */
        readonly papaia_studio_control_plane__api__app_catalog_internal__ClaimOut: {
            /** Items */
            readonly items: readonly components["schemas"]["FetchJobOut"][];
        };
        /**
         * ResultIn
         * @description What the gateway fetched (index and signature base64) or why it failed.
         */
        readonly papaia_studio_control_plane__api__app_catalog_internal__ResultIn: {
            /** Etag */
            readonly etag?: string | null;
            /** Index */
            readonly index?: string | null;
            /**
             * Outcome
             * @enum {string}
             */
            readonly outcome: "fetched" | "not_modified" | "failed";
            /** Problem */
            readonly problem?: string | null;
            /** Signature */
            readonly signature?: string | null;
        };
        /**
         * ResultOut
         * @description ``recorded`` false: unknown or not leased; ``problem``: what was stored as refusal.
         */
        readonly papaia_studio_control_plane__api__app_catalog_internal__ResultOut: {
            /** Problem */
            readonly problem: string | null;
            /** Recorded */
            readonly recorded: boolean;
        };
        /**
         * DeputyCandidateOut
         * @description A person who can stand in for at least one of the caller's approver roles.
         */
        readonly papaia_studio_control_plane__api__deputies__DeputyCandidateOut: {
            /** Display Name */
            readonly display_name: string | null;
            /** Roles */
            readonly roles: readonly string[];
            /** Sub */
            readonly sub: string;
        };
        /**
         * ClaimIn
         * @description How many mails the caller can deliver now.
         */
        readonly papaia_studio_control_plane__api__notice_mail__ClaimIn: {
            /**
             * Limit
             * @default 20
             */
            readonly limit?: number;
        };
        /**
         * ClaimOut
         * @description Mails leased to the caller.
         */
        readonly papaia_studio_control_plane__api__notice_mail__ClaimOut: {
            /** Items */
            readonly items: readonly components["schemas"]["NoticeMailOut"][];
        };
        /**
         * ResultIn
         * @description Outcome of one delivery attempt (no relay answer: it may name the address).
         */
        readonly papaia_studio_control_plane__api__notice_mail__ResultIn: {
            /** Delivered */
            readonly delivered: boolean;
        };
        /**
         * ResultOut
         * @description ``recorded`` is false for an unknown or already settled mail.
         */
        readonly papaia_studio_control_plane__api__notice_mail__ResultOut: {
            /** Recorded */
            readonly recorded: boolean;
        };
        /**
         * DeputyCandidateOut
         * @description A team member the accountable person may choose as deputy (ADR-0060).
         *
         *     Only the display name and an opaque handle: no account id, e-mail, user
         *     name, department or qualification.
         */
        readonly papaia_studio_control_plane__api__schemas__DeputyCandidateOut: {
            /** Current */
            readonly current: boolean;
            /** Display Name */
            readonly display_name: string;
            /** Handle */
            readonly handle: string;
        };
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export interface operations {
    readonly simulate_access_api_v1_admin_access_simulations_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["AccessSimulationIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["AccessSimulationOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly anomalies_api_v1_admin_anomalies_get: {
        readonly parameters: {
            readonly query?: {
                /** @description Maximum number of items */
                readonly limit?: number;
                /** @description Opaque token from a previous page */
                readonly page_token?: string | null;
                /** @description Oldest first (`asc`, default) or newest first (`desc`) by creation time; a page token is only valid with the order that produced it */
                readonly order?: components["schemas"]["PageOrder"];
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["Page_SecurityEventOut_"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly get_admin_branding_api_v1_admin_branding_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["BrandingAdminOut"];
                };
            };
        };
    };
    readonly put_admin_branding_api_v1_admin_branding_put: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["BrandingIn"];
            };
        };
        readonly responses: {
            /** @description Nothing to change. */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["BrandingAdminOut"];
                };
            };
            /** @description Successful Response */
            readonly 202: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["BrandingAdminOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly put_logo_api_v1_admin_branding_logo_put: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "multipart/form-data": components["schemas"]["Body_put_logo_api_v1_admin_branding_logo_put"];
            };
        };
        readonly responses: {
            /** @description The same logo is already in place. */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["BrandingAdminOut"];
                };
            };
            /** @description Successful Response */
            readonly 202: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["BrandingAdminOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly delete_logo_api_v1_admin_branding_logo_delete: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description There is no logo. */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["BrandingAdminOut"];
                };
            };
            /** @description Successful Response */
            readonly 202: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["BrandingAdminOut"];
                };
            };
        };
    };
    readonly get_pending_logo_api_v1_admin_branding_pending_logo_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "image/jpeg": unknown;
                    readonly "image/png": unknown;
                    readonly "image/svg+xml": unknown;
                    readonly "image/webp": unknown;
                };
            };
        };
    };
    readonly reset_branding_api_v1_admin_branding_reset_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description The defaults are in place already. */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["BrandingAdminOut"];
                };
            };
            /** @description Successful Response */
            readonly 202: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["BrandingAdminOut"];
                };
            };
        };
    };
    readonly dashboard_api_v1_admin_dashboard_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["DashboardOut"];
                };
            };
        };
    };
    readonly data_flows_api_v1_admin_data_flows_get: {
        readonly parameters: {
            readonly query?: {
                /** @description Only apps with blocked or violating sinks */
                readonly only_issues?: boolean;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["AppFlowsOut"][];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly simulate_group_api_v1_admin_group_simulations_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["GroupSimulationIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["GroupSimulationOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly list_devices_api_v1_admin_kiosk_devices_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["KioskDeviceOut"][];
                };
            };
        };
    };
    readonly create_device_api_v1_admin_kiosk_devices_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["KioskDeviceIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["KioskDeviceOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly list_app_choices_api_v1_admin_kiosk_devices_app_choices_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["KioskAppChoiceOut"][];
                };
            };
        };
    };
    readonly change_device_api_v1_admin_kiosk_devices__device_id__patch: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly device_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["KioskDevicePatch"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["KioskDeviceOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly enrolment_code_api_v1_admin_kiosk_devices__device_id__enrolment_code_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly device_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["EnrolmentCodeOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly revoke_device_api_v1_admin_kiosk_devices__device_id__revoke_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly device_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["KioskDeviceOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly get_profile_api_v1_admin_profile_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ProfileOut"];
                };
            };
        };
    };
    readonly put_profile_api_v1_admin_profile_put: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["ProfileIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ProfileOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly rbac_overview_api_v1_admin_rbac_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["RbacOverviewOut"];
                };
            };
        };
    };
    readonly reviewer_capacity_api_v1_admin_reviewer_capacity_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ReviewerCapacityOut"];
                };
            };
        };
    };
    readonly security_events_api_v1_admin_security_events_get: {
        readonly parameters: {
            readonly query?: {
                readonly kind?: string | null;
                readonly severity?: string | null;
                readonly app_id?: string | null;
                readonly acknowledged?: boolean | null;
                readonly since?: string | null;
                /** @description Maximum number of items */
                readonly limit?: number;
                /** @description Opaque token from a previous page */
                readonly page_token?: string | null;
                /** @description Oldest first (`asc`, default) or newest first (`desc`) by creation time; a page token is only valid with the order that produced it */
                readonly order?: components["schemas"]["PageOrder"];
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["Page_SecurityEventOut_"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly acknowledge_event_api_v1_admin_security_events__event_id__acknowledge_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly event_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: {
            readonly content: {
                readonly "application/json": components["schemas"]["SecurityAckIn"] | null;
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["SecurityEventOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly acknowledge_events_api_v1_admin_security_events_acknowledge_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["SecurityBulkAckIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["SecurityBulkAckOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly get_settings_api_v1_admin_settings_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["TenantSettingsOut"];
                };
            };
        };
    };
    readonly put_settings_api_v1_admin_settings_put: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["TenantSettings"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["TenantSettingsOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly select_preset_api_v1_admin_settings_preset_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["PresetSelectIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["PolicyOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly get_setup_api_v1_admin_setup_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["SetupOut"];
                };
            };
        };
    };
    readonly users_api_v1_admin_users_get: {
        readonly parameters: {
            readonly query?: {
                readonly q?: string | null;
                readonly active?: boolean | null;
                /** @description Holders of this role */
                readonly role?: string | null;
                /** @description Maximum number of items */
                readonly limit?: number;
                /** @description Opaque token from a previous page */
                readonly page_token?: string | null;
                /** @description Oldest first (`asc`, default) or newest first (`desc`) by creation time; a page token is only valid with the order that produced it */
                readonly order?: components["schemas"]["PageOrder"];
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["Page_UserOut_"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly user_detail_api_v1_admin_users__sub__get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly sub: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["UserDetailOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly grant_qualification_api_v1_admin_users__sub__qualifications_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly sub: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["GrantQualificationIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["UserDetailOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly revoke_qualification_api_v1_admin_users__sub__qualifications__evidence_id__revoke_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly sub: string;
                readonly evidence_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["RevokeIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["UserDetailOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly revoke_access_api_v1_admin_users__sub__revoke_access_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly sub: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["RevokeAccessIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 202: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["RevokeAccessOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly list_catalogs_api_v1_app_catalog_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["AppCatalogListOut"];
                };
            };
        };
    };
    readonly source_statuses_api_v1_app_catalog_sources_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["AppCatalogSourceStatusOut"][];
                };
            };
        };
    };
    readonly import_source_api_v1_app_catalog_sources__key__import_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly key: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "multipart/form-data": components["schemas"]["Body_import_source_api_v1_app_catalog_sources__key__import_post"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["AppCatalogSourceStatusOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly refresh_source_api_v1_app_catalog_sources__key__refresh_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly key: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["AppCatalogSourceStatusOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly install_api_v1_app_catalog__catalog__apps__entry__install_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly catalog: string;
                readonly entry: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["AppCatalogInstallIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["AppCatalogImportOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly read_rules_api_v1_approval_rules_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ApprovalRulesOut"];
                };
            };
        };
    };
    readonly rule_options_api_v1_approval_rules_options_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ApprovalRuleOptionsOut"];
                };
            };
        };
    };
    readonly list_apps_api_v1_apps_get: {
        readonly parameters: {
            readonly query?: {
                /** @description Only apps the caller owns */
                readonly mine?: boolean;
                /** @description ``mine``, ``catalog`` (apps the caller can open) or ``all`` (readers) */
                readonly view?: ("mine" | "catalog" | "all") | null;
                /** @description Exact slug */
                readonly slug?: string | null;
                /** @description Search in name and description */
                readonly q?: string | null;
                /** @description Maximum number of items */
                readonly limit?: number;
                /** @description Opaque token from a previous page */
                readonly page_token?: string | null;
                /** @description Oldest first (`asc`, default) or newest first (`desc`) by creation time; a page token is only valid with the order that produced it */
                readonly order?: components["schemas"]["PageOrder"];
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["Page_AppOut_"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly create_app_api_v1_apps_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["AppCreate"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["AppOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly catalog_api_v1_apps_catalog_get: {
        readonly parameters: {
            readonly query?: {
                readonly q?: string | null;
                readonly department?: string | null;
                readonly team?: string | null;
                readonly data_source?: string | null;
                readonly purpose?: string | null;
                readonly data_class?: string | null;
                readonly tier?: string | null;
                /** @description Maximum number of items */
                readonly limit?: number;
                /** @description Opaque token from a previous page */
                readonly page_token?: string | null;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["Page_CatalogAppOut_"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly catalog_suggestion_api_v1_apps_catalog_suggestion_get: {
        readonly parameters: {
            readonly query: {
                readonly q: string;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["CatalogSuggestionOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly catalog_facets_api_v1_apps_facets_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["CatalogFacetsOut"];
                };
            };
        };
    };
    readonly similar_api_v1_apps_similar_get: {
        readonly parameters: {
            readonly query: {
                readonly purpose: string;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["SimilarAppsOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly get_app_endpoint_api_v1_apps__app_id__get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["AppOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly patch_app_api_v1_apps__app_id__patch: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["AppPatch"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["AppOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly put_accountable_api_v1_apps__app_id__accountable_put: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["DeputyChoiceIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["AccountableChoiceOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly get_accountable_candidates_api_v1_apps__app_id__accountable_candidates_get: {
        readonly parameters: {
            readonly query?: {
                readonly q?: string;
            };
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["DeputyCandidatesOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly audience_estimate_of_api_v1_apps__app_id__audience_estimate_get: {
        readonly parameters: {
            readonly query: {
                readonly kind: "only_me" | "persons" | "team" | "idp_group" | "organisation";
                readonly principal?: string | null;
                readonly names?: boolean;
            };
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["AudienceEstimateOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly block_runtime_api_v1_apps__app_id__block_runtime_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["BlockRuntimeOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly upgrade_block_runtime_api_v1_apps__app_id__block_runtime_upgrade_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["BlockRuntimeUpgradeOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly catalog_origin_api_v1_apps__app_id__catalog_origin_get: {
        readonly parameters: {
            readonly query?: {
                readonly commit?: string | null;
            };
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["AppCatalogOriginOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly apply_update_api_v1_apps__app_id__catalog_origin_update_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["AppCatalogImportOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly list_co_authors_api_v1_apps__app_id__co_authors_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["CoAuthorOut"][];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly invite_co_author_api_v1_apps__app_id__co_authors_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["CoAuthorIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["CoAuthorOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly remove_co_author_api_v1_apps__app_id__co_authors__sub__delete: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
                readonly sub: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 204: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly list_commits_api_v1_apps__app_id__commits_get: {
        readonly parameters: {
            readonly query?: {
                readonly draft?: string | null;
                /** @description Maximum number of items */
                readonly limit?: number;
                /** @description Opaque token from a previous page */
                readonly page_token?: string | null;
                /** @description Oldest first (`asc`, default) or newest first (`desc`) by creation time; a page token is only valid with the order that produced it */
                readonly order?: components["schemas"]["PageOrder"];
            };
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["Page_CommitOut_"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly create_commit_api_v1_apps__app_id__commits_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["CommitCreate"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["CommitOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly commit_diff_api_v1_apps__app_id__commits__sha__diff_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
                readonly sha: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["CommitDiffOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly list_files_api_v1_apps__app_id__commits__sha__files_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
                readonly sha: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["FileListOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly read_file_api_v1_apps__app_id__commits__sha__files__path__get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
                readonly sha: string;
                readonly path: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["FileOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly restore_commit_api_v1_apps__app_id__commits__sha__restore_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
                readonly sha: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["RestoreIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["CommitOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly app_data_flows_api_v1_apps__app_id__data_flows_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["AppFlowsOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly put_deputy_api_v1_apps__app_id__deputy_put: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["DeputyChoiceIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["DeputyChoiceOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly get_deputy_candidates_api_v1_apps__app_id__deputy_candidates_get: {
        readonly parameters: {
            readonly query?: {
                readonly q?: string;
            };
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["DeputyCandidatesOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly list_drafts_api_v1_apps__app_id__drafts_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["DraftOut"][];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly create_draft_api_v1_apps__app_id__drafts_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["DraftCreate"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["DraftOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly get_current_draft_api_v1_apps__app_id__drafts_current_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["DraftDetailOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly get_draft_api_v1_apps__app_id__drafts__draft__get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
                readonly draft: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["DraftDetailOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly draft_bundle_api_v1_apps__app_id__drafts__draft__bundle_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
                readonly draft: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["DraftBundleOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly draft_commit_api_v1_apps__app_id__drafts__draft__commits_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
                readonly draft: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["DraftCommitIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["CommitOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly draft_files_api_v1_apps__app_id__drafts__draft__files_get: {
        readonly parameters: {
            readonly query?: {
                readonly path?: string | null;
            };
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
                readonly draft: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["DraftFilesOut"] | components["schemas"]["DraftFileContentOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly save_file_api_v1_apps__app_id__drafts__draft__files_put: {
        readonly parameters: {
            readonly query: {
                readonly path: string;
            };
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
                readonly draft: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["SaveFileIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["CommitOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly draft_file_api_v1_apps__app_id__drafts__draft__files__path__get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
                readonly draft: string;
                readonly path: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["DraftFileContentOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly apply_fixes_api_v1_apps__app_id__drafts__draft__imports__import_id__apply_fixes_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
                readonly draft: string;
                readonly import_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["ApplyFixesIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ImportResultOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly preview_api_v1_apps__app_id__drafts__draft__preview_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
                readonly draft: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["PreviewOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly publish_preview_api_v1_apps__app_id__drafts__draft__publish_preview_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
                readonly draft: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["PublishPreviewOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly import_draft_api_v1_apps__app_id__drafts__draft__import_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
                readonly draft: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: {
            readonly content: {
                readonly "multipart/form-data": components["schemas"]["Body_import_draft_api_v1_apps__app_id__drafts__draft__import_post"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ImportResultOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly app_flow_links_api_v1_apps__app_id__flow_links_get: {
        readonly parameters: {
            readonly query?: {
                /** @description A release of this app; default: in force */
                readonly release_id?: string | null;
            };
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["AppFlowLinksOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly handover_banner_api_v1_apps__app_id__handover_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HandoverBannerOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly get_owners_api_v1_apps__app_id__owners_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["OwnersOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly put_owners_api_v1_apps__app_id__owners_put: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["OwnersIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["OwnersOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly list_problem_reports_api_v1_apps__app_id__problem_reports_get: {
        readonly parameters: {
            readonly query?: {
                /** @description Maximum number of items */
                readonly limit?: number;
                /** @description Opaque token from a previous page */
                readonly page_token?: string | null;
                /** @description Oldest first (`asc`, default) or newest first (`desc`) by creation time; a page token is only valid with the order that produced it */
                readonly order?: components["schemas"]["PageOrder"];
            };
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["Page_ProblemReportOut_"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly report_problem_api_v1_apps__app_id__problem_reports_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["ProblemReportIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ProblemReportReceiptOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly resolve_problem_report_api_v1_apps__app_id__problem_reports__report_id__resolve_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
                readonly report_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ProblemReportOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly list_releases_api_v1_apps__app_id__releases_get: {
        readonly parameters: {
            readonly query?: {
                /** @description Maximum number of items */
                readonly limit?: number;
                /** @description Opaque token from a previous page */
                readonly page_token?: string | null;
                /** @description Oldest first (`asc`, default) or newest first (`desc`) by creation time; a page token is only valid with the order that produced it */
                readonly order?: components["schemas"]["PageOrder"];
            };
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["Page_ReleaseOut_"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly request_release_api_v1_apps__app_id__releases_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["ReleaseCreate"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ReleaseOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly get_release_api_v1_apps__app_id__releases__release_id__get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
                readonly release_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ReleaseDetailOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly export_release_api_v1_apps__app_id__releases__release_id__archive_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
                readonly release_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/zip": unknown;
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly compare_releases_api_v1_apps__app_id__releases__release_id__compare__other_id__get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
                readonly release_id: string;
                readonly other_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ReleaseCompareOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly promote_api_v1_apps__app_id__releases__release_id__promote_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
                readonly release_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ReleaseOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly restore_release_api_v1_apps__app_id__releases__release_id__restore_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
                readonly release_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ReleaseOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly rollback_api_v1_apps__app_id__releases__release_id__rollback_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
                readonly release_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ReleaseOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly withdraw_api_v1_apps__app_id__releases__release_id__withdraw_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
                readonly release_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ReleaseOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly get_security_sheet_api_v1_apps__app_id__security_sheet_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["SecuritySheetOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly share_options_api_v1_apps__app_id__share_options_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ShareOptionsOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly list_shares_api_v1_apps__app_id__shares_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["SharesOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly create_share_api_v1_apps__app_id__shares_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["ShareIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ShareOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly revoke_share_api_v1_apps__app_id__shares__share_id__revoke_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
                readonly share_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ShareOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly archive_api_v1_apps__app_id__archive_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["AppOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly erase_api_v1_apps__app_id__erase_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 204: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly fork_api_v1_apps__app_id__fork_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["ForkCreate"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["AppOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly freeze_api_v1_apps__app_id__freeze_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["AppOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly keep_api_v1_apps__app_id__keep_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["AppOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly restore_api_v1_apps__app_id__restore_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["AppOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly seasonal_api_v1_apps__app_id__seasonal_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["AppOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly set_audit_relevant_api_v1_apps__app_id__set_audit_relevant_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["AuditRelevantIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["AppOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly unfreeze_api_v1_apps__app_id__unfreeze_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["AppOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly launch_api_v1_apps__app_ref__launch_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_ref: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["LaunchOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly web_app_manifest_api_v1_apps__app_ref__manifest_webmanifest_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_ref: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": unknown;
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly import_app_api_v1_apps_import_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "multipart/form-data": components["schemas"]["Body_import_app_api_v1_apps_import_post"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ImportResultOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly get_branding_api_v1_branding_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["BrandingOut"];
                };
            };
        };
    };
    readonly get_logo_api_v1_branding_logo_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "image/jpeg": unknown;
                    readonly "image/png": unknown;
                    readonly "image/svg+xml": unknown;
                    readonly "image/webp": unknown;
                };
            };
        };
    };
    readonly manager_roles_api_v1_build_requests_manager_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ManagerRolesOut"];
                };
            };
        };
    };
    readonly get_manifest_options_api_v1_builder_manifest_options_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ManifestOptionsOut"];
                };
            };
        };
    };
    readonly builder_prompt_pack_api_v1_builder_prompt_pack_get: {
        readonly parameters: {
            readonly query?: {
                readonly locale?: ("de" | "en") | null;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["PromptPackOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly works_council_api_v1_compliance_works_council_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["WorksCouncilItemOut"][];
                };
            };
        };
    };
    readonly list_changes_api_v1_config_changes_get: {
        readonly parameters: {
            readonly query?: {
                /** @description Only changes waiting for a decision */
                readonly pending?: boolean;
                /** @description Only changes of this collection */
                readonly collection?: ("connectors" | "data-sources" | "views" | "llm-models" | "presets" | "role-mappings" | "builder-clients" | "egress-targets" | "clearances" | "qualification-courses" | "tenant-settings" | "approval-rules" | "app-catalogs") | null;
                /** @description Maximum number of items */
                readonly limit?: number;
                /** @description Opaque token from a previous page */
                readonly page_token?: string | null;
                /** @description Oldest first (`asc`, default) or newest first (`desc`) by creation time; a page token is only valid with the order that produced it */
                readonly order?: components["schemas"]["PageOrder"];
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["Page_ConfigChangeOut_"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly approve_change_api_v1_config_changes__change_id__approve_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly change_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: {
            readonly content: {
                readonly "application/json": components["schemas"]["ConfigDecisionIn"] | null;
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ConfigChangeOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly reject_change_api_v1_config_changes__change_id__reject_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly change_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: {
            readonly content: {
                readonly "application/json": components["schemas"]["ConfigDecisionIn"] | null;
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ConfigChangeOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly export_collection_api_v1_config__collection__get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly collection: "connectors" | "data-sources" | "views" | "llm-models" | "presets" | "role-mappings" | "builder-clients" | "egress-targets" | "clearances" | "qualification-courses" | "tenant-settings" | "approval-rules" | "app-catalogs";
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["ConfigDocumentOut"][];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly apply_document_api_v1_config__collection___name__put: {
        readonly parameters: {
            readonly query?: {
                readonly dry_run?: boolean;
            };
            readonly header?: never;
            readonly path: {
                readonly collection: "connectors" | "data-sources" | "views" | "llm-models" | "presets" | "role-mappings" | "builder-clients" | "egress-targets" | "clearances" | "qualification-courses" | "tenant-settings" | "approval-rules" | "app-catalogs";
                readonly name: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["ConfigDocumentIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ApplyResultOut"];
                };
            };
            /** @description The change waits for an approval. */
            readonly 202: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ApplyResultOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly remove_document_api_v1_config__collection___name__delete: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly collection: "connectors" | "data-sources" | "views" | "llm-models" | "presets" | "role-mappings" | "builder-clients" | "egress-targets" | "clearances" | "qualification-courses" | "tenant-settings" | "approval-rules" | "app-catalogs";
                readonly name: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description The removal waits for an approval. */
            readonly 202: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ApplyResultOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly list_connectors_api_v1_connectors_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["ConnectorOut"][];
                };
            };
        };
    };
    readonly put_connector_api_v1_connectors__name__put: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly name: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["ConnectorIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ConnectorOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly drift_report_api_v1_connectors__name__drift_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly name: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["DriftReport"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly list_tools_api_v1_connectors__name__tools_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly name: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["ToolOut"][];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly pin_tools_api_v1_connectors__name__tools_put: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly name: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["ToolPins"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["ToolOut"][];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly approve_tool_change_api_v1_connectors__name__tools__tool__approve_change_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly name: string;
                readonly tool: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ToolOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly pin_observed_tool_api_v1_connectors__name__tools__tool__pin_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly name: string;
                readonly tool: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ToolOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly list_sources_api_v1_data_sources_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["DataSourceOut"][];
                };
            };
        };
    };
    readonly put_source_api_v1_data_sources__name__put: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly name: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["DataSourceIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["DataSourceOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly export_inventory_api_v1_exports_inventory_get: {
        readonly parameters: {
            readonly query?: {
                readonly format?: string;
                /** @description Name, slug, team or owner contains */
                readonly q?: string | null;
                readonly kind?: string | null;
                readonly team?: string | null;
                readonly state?: string | null;
                readonly tier?: string | null;
                readonly data_class?: string | null;
                /** @description Only entries due for recertification (30 days) */
                readonly recert_due?: boolean;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": unknown;
                    readonly "text/csv": unknown;
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly export_vvt_api_v1_exports_vvt_get: {
        readonly parameters: {
            readonly query?: {
                readonly format?: string;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": unknown;
                    readonly "text/csv": unknown;
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly flow_links_overview_api_v1_flow_links_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["AppFlowLinksOut"][];
                };
            };
        };
    };
    readonly handover_tasks_api_v1_handover_tasks_get: {
        readonly parameters: {
            readonly query?: {
                readonly status?: string | null;
                /** @description Maximum number of items */
                readonly limit?: number;
                /** @description Opaque token from a previous page */
                readonly page_token?: string | null;
                /** @description Oldest first (`asc`, default) or newest first (`desc`) by creation time; a page token is only valid with the order that produced it */
                readonly order?: components["schemas"]["PageOrder"];
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["Page_HandoverOut_"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly complete_handover_api_v1_handover_tasks__task_id__complete_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly task_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["HandoverComplete"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HandoverOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly create_handover_draft_api_v1_handovers__handover_id__draft_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly handover_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["DraftIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["AppOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly request_integration_api_v1_integration_requests_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["IntegrationRequestIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 202: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["IntegrationRequestOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly inventory_api_v1_inventory_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["InventoryRowOut"][];
                };
            };
        };
    };
    readonly outdated_block_runtimes_api_v1_inventory_block_runtime_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["BlockRuntimeInventoryOut"];
                };
            };
        };
    };
    readonly list_killswitches_api_v1_killswitches_get: {
        readonly parameters: {
            readonly query?: {
                readonly active?: boolean | null;
                /** @description Maximum number of items */
                readonly limit?: number;
                /** @description Opaque token from a previous page */
                readonly page_token?: string | null;
                /** @description Oldest first (`asc`, default) or newest first (`desc`) by creation time; a page token is only valid with the order that produced it */
                readonly order?: components["schemas"]["PageOrder"];
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["Page_KillSwitchOut_"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly trigger_killswitch_api_v1_killswitches_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["KillSwitchIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["KillSwitchOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly confirm_killswitch_api_v1_killswitches__switch_id__confirm_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly switch_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["KillSwitchOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly lift_killswitch_api_v1_killswitches__switch_id__lift_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly switch_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["LiftIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["KillSwitchOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly preview_killswitch_api_v1_killswitches_preview_get: {
        readonly parameters: {
            readonly query: {
                readonly level: components["schemas"]["KillLevel"];
                readonly target: string;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ImpactOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly kill_impact_api_v1_killswitches_preview_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["KillTargetIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["KillImpactOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly find_kill_targets_api_v1_killswitches_targets_get: {
        readonly parameters: {
            readonly query: {
                readonly level: components["schemas"]["ListedLevel"];
                /** @description Words of the name, or the exact id */
                readonly q?: string;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["KillTargetsOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly list_legacy_tools_api_v1_legacy_tools_get: {
        readonly parameters: {
            readonly query?: {
                /** @description Maximum number of items */
                readonly limit?: number;
                /** @description Opaque token from a previous page */
                readonly page_token?: string | null;
                /** @description Oldest first (`asc`, default) or newest first (`desc`) by creation time; a page token is only valid with the order that produced it */
                readonly order?: components["schemas"]["PageOrder"];
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["Page_LegacyToolOut_"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly create_legacy_tool_api_v1_legacy_tools_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["LegacyToolIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["LegacyToolOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly patch_legacy_tool_api_v1_legacy_tools__tool_id__patch: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly tool_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["LegacyToolPatch"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["LegacyToolOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly list_models_api_v1_llm_models_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["LlmModelOut"][];
                };
            };
        };
    };
    readonly put_model_api_v1_llm_models__alias__put: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly alias: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["LlmModelIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["LlmModelOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly me_api_v1_me_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["MeOut"];
                };
            };
        };
    };
    readonly my_apps_lists_api_v1_me_apps_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["PersonalAppsOut"];
                };
            };
        };
    };
    readonly my_data_api_v1_me_data_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["MyDataOut"];
                };
            };
        };
    };
    readonly my_requests_api_v1_me_data_requests_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["MyRequestOut"][];
                };
            };
        };
    };
    readonly create_request_api_v1_me_data_requests_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["MyRequestIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["MyRequestOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly list_deputies_api_v1_me_deputies_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["DeputyOut"][];
                };
            };
        };
    };
    readonly add_deputy_api_v1_me_deputies_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["DeputyIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["DeputyOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly deputy_candidates_api_v1_me_deputies_candidates_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["papaia_studio_control_plane__api__deputies__DeputyCandidateOut"][];
                };
            };
        };
    };
    readonly remove_deputy_api_v1_me_deputies__deputy_id__delete: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly deputy_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 204: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly add_favourite_api_v1_me_favourites__app_id__put: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 204: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly remove_favourite_api_v1_me_favourites__app_id__delete: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 204: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly my_problem_reports_api_v1_me_problem_reports_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["MyProblemReportOut"][];
                };
            };
        };
    };
    readonly clear_recent_api_v1_me_recent_apps_delete: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 204: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content?: never;
            };
        };
    };
    readonly my_tasks_api_v1_me_tasks_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["TaskListOut"];
                };
            };
        };
    };
    readonly my_task_summary_api_v1_me_tasks_summary_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["TaskSummaryOut"];
                };
            };
        };
    };
    readonly notifications_api_v1_notifications_get: {
        readonly parameters: {
            readonly query?: {
                readonly unread?: boolean;
                /** @description Maximum number of items */
                readonly limit?: number;
                /** @description Opaque token from a previous page */
                readonly page_token?: string | null;
                /** @description Oldest first (`asc`, default) or newest first (`desc`) by creation time; a page token is only valid with the order that produced it */
                readonly order?: components["schemas"]["PageOrder"];
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["Page_NotificationOut_"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly mark_read_api_v1_notifications__notification_id__read_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly notification_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["NotificationOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly owners_api_v1_owners_get: {
        readonly parameters: {
            readonly query?: {
                readonly sub?: string | null;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["OwnershipOut"][];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly list_offered_api_v1_platform_sources_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["OfferedSourceOut"][];
                };
            };
        };
    };
    readonly connect_source_api_v1_platform_sources__source_id__connect_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly source_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["ConnectIn"];
            };
        };
        readonly responses: {
            /** @description Connector proposal waiting for approval */
            readonly 202: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ConnectorOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly list_policies_api_v1_policies_get: {
        readonly parameters: {
            readonly query?: {
                /** @description Only versions in this state; `proposed` lists the open four-eyes proposals */
                readonly status?: ("proposed" | "active" | "superseded" | "rejected") | null;
                /** @description Maximum number of items */
                readonly limit?: number;
                /** @description Opaque token from a previous page */
                readonly page_token?: string | null;
                /** @description Oldest first (`asc`, default) or newest first (`desc`) by creation time; a page token is only valid with the order that produced it */
                readonly order?: components["schemas"]["PageOrder"];
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["Page_PolicyOut_"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly propose_policy_api_v1_policies_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["PolicyIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["PolicyOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly get_policy_api_v1_policies__policy_id__get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly policy_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["PolicyDetailOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly policy_diff_api_v1_policies__policy_id__diff_get: {
        readonly parameters: {
            readonly query?: {
                readonly against?: "active";
            };
            readonly header?: never;
            readonly path: {
                readonly policy_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["PolicyDiffOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly approve_policy_api_v1_policies__policy_id__approve_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly policy_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["PolicyOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly reject_policy_api_v1_policies__policy_id__reject_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly policy_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["PolicyRejectIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["PolicyOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly presets_api_v1_presets_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["PresetsOut"];
                };
            };
        };
    };
    readonly preview_preset_diff_api_v1_presets_diff_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["PresetYamlIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["PolicyDiffOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly validate_preset_api_v1_presets_validate_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["PresetYamlIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["PresetValidationOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly my_qualification_api_v1_qualifications_me_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["MyQualificationOut"];
                };
            };
        };
    };
    readonly qualification_self_api_v1_qualifications_self_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["QualificationSelfOut"];
                };
            };
        };
    };
    readonly import_json_api_v1_qualifications_import_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["EvidenceImport"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ImportResult"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly import_csv_api_v1_qualifications_import_csv_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "text/csv": string;
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ImportResult"];
                };
            };
        };
    };
    readonly list_quizzes_api_v1_quiz_get: {
        readonly parameters: {
            readonly query?: {
                readonly locale?: string;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["QuizOut"][];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly get_quiz_api_v1_quiz__module_id__get: {
        readonly parameters: {
            readonly query?: {
                readonly locale?: string;
            };
            readonly header?: never;
            readonly path: {
                readonly module_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["QuizOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly quiz_answers_api_v1_quiz__module_id__answers_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly module_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["QuizAnswersIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["QuizAnswerResultOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly submit_quiz_api_v1_quiz__module_id__submit_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly module_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["QuizSubmit"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["QuizResult"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly list_quotas_api_v1_quotas_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["QuotaOut"][];
                };
            };
        };
    };
    readonly put_quota_api_v1_quotas__quota_id__put: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly quota_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["QuotaIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["QuotaOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly delete_quota_api_v1_quotas__quota_id__delete: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly quota_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 204: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly recertifications_api_v1_recertifications_get: {
        readonly parameters: {
            readonly query?: {
                /** @description Maximum number of items */
                readonly limit?: number;
                /** @description Opaque token from a previous page */
                readonly page_token?: string | null;
                /** @description Oldest first (`asc`, default) or newest first (`desc`) by creation time; a page token is only valid with the order that produced it */
                readonly order?: components["schemas"]["PageOrder"];
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["Page_RecertificationOut_"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly confirm_recertification_api_v1_recertifications__recert_id__confirm_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly recert_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["RecertificationConfirm"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["RecertificationOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly metrics_api_v1_reports_metrics_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["MetricsOut"];
                };
            };
        };
    };
    readonly queue_api_v1_reviews_get: {
        readonly parameters: {
            readonly query?: {
                readonly status?: string | null;
                /** @description Maximum number of items */
                readonly limit?: number;
                /** @description Opaque token from a previous page */
                readonly page_token?: string | null;
                /** @description Oldest first (`asc`, default) or newest first (`desc`) by creation time; a page token is only valid with the order that produced it */
                readonly order?: components["schemas"]["PageOrder"];
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["Page_ReviewOut_"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly get_review_api_v1_reviews__review_id__get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly review_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ReviewOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly get_code_diff_api_v1_reviews__review_id__code_diff_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly review_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ReviewCodeDiffOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly get_diff_api_v1_reviews__review_id__diff_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly review_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ReviewDiffOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly get_preview_api_v1_reviews__review_id__preview_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly review_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ReviewPreviewOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly approve_api_v1_reviews__review_id__approve_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly review_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["ReviewApproveIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ReviewOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly claim_api_v1_reviews__review_id__claim_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly review_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["ReviewRoleIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ReviewOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly delegate_api_v1_reviews__review_id__delegate_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly review_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["ReviewDelegateIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ReviewOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly reassign_api_v1_reviews__review_id__reassign_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly review_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["ReviewReassignIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ReviewOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly reject_api_v1_reviews__review_id__reject_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly review_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["ReviewRejectIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ReviewOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly request_changes_api_v1_reviews__review_id__request_changes_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly review_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["ReviewChangesIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ReviewOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly subject_erase_api_v1_subjects_erase_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["SubjectEraseIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["SubjectRequestOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly reapply_journal_api_v1_subjects_journal_reapply_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["JournalReapplyOut"];
                };
            };
        };
    };
    readonly subject_requests_api_v1_subjects_requests_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["SubjectRequestSummaryOut"][];
                };
            };
        };
    };
    readonly subject_request_api_v1_subjects_requests__request_id__get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly request_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["SubjectRequestOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly subject_export_api_v1_subjects_requests__request_id__export_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly request_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["SubjectExportTableOut"][];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly approve_subject_request_api_v1_subjects_requests__request_id__approve_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly request_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["SubjectRequestSummaryOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly subject_approve_erasure_api_v1_subjects_requests__request_id__approve_erasure_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly request_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["SubjectRequestOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly subject_approve_export_api_v1_subjects_requests__request_id__approve_export_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly request_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["SubjectRequestOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly subject_close_api_v1_subjects_requests__request_id__close_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly request_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["SubjectRequestCloseIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["SubjectRequestOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly reject_subject_request_api_v1_subjects_requests__request_id__reject_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly request_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: {
            readonly content: {
                readonly "application/json": components["schemas"]["SubjectRequestRejectIn"] | null;
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["SubjectRequestSummaryOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly subject_search_api_v1_subjects_search_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["SubjectSearchIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 201: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["SubjectRequestOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly list_tool_changes_api_v1_tool_changes_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["ToolChangeOut"][];
                };
            };
        };
    };
    readonly trail_api_v1_trail_get: {
        readonly parameters: {
            readonly query?: {
                readonly after_seq?: number;
                /** @description Descending pages: events below */
                readonly before_seq?: number | null;
                /** @description Chain order or newest first */
                readonly order?: "asc" | "desc";
                readonly limit?: number;
                readonly event_type?: string | null;
                readonly since?: string | null;
                readonly until?: string | null;
                /** @description Events about this app */
                readonly app_id?: string | null;
                /** @description Events of this pseudonym */
                readonly actor?: string | null;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["TrailPage"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly export_trail_api_v1_trail_export_get: {
        readonly parameters: {
            readonly query?: {
                readonly after_seq?: number;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/x-ndjson": unknown;
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly verify_trail_path_api_v1_trail_verify_get: {
        readonly parameters: {
            readonly query?: {
                /** @description Start from the latest stored daily anchor */
                readonly from_anchor?: boolean;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["TrailVerifyOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly reidentify_api_v1_trail_reidentify_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["ReidentifyIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": {
                        readonly [key: string]: string | null;
                    };
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly verify_trail_api_v1_trail_verify_get: {
        readonly parameters: {
            readonly query?: {
                /** @description Start from the latest stored daily anchor */
                readonly from_anchor?: boolean;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["TrailVerifyOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly list_views_api_v1_views_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": readonly components["schemas"]["ViewOut"][];
                };
            };
        };
    };
    readonly put_view_api_v1_views__name__put: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly name: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["ViewIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["ViewOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly digest_settings_api_v1_works_council_digest_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["WcDigestOut"];
                };
            };
        };
    };
    readonly change_digest_api_v1_works_council_digest_put: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["WcDigestIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["WcDigestOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly feed_api_v1_works_council_feed_get: {
        readonly parameters: {
            readonly query?: {
                readonly status?: ("open" | "objected" | "awaiting_decision" | "deemed_consented" | "agreed") | null;
                /** @description Maximum number of items */
                readonly limit?: number;
                /** @description Opaque token from a previous page */
                readonly page_token?: string | null;
                /** @description Oldest first (`asc`, default) or newest first (`desc`) by creation time; a page token is only valid with the order that produced it */
                readonly order?: components["schemas"]["PageOrder"];
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["Page_WcFeedItemOut_"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly feed_item_api_v1_works_council_feed__item_id__get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly item_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["WcFeedItemOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly object_item_api_v1_works_council_feed__item_id__object_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly item_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["ObjectIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["WcFeedItemOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly record_agreement_api_v1_works_council_feed__item_id__record_agreement_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly item_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["AgreementIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["WcFeedItemOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly withdraw_api_v1_works_council_feed__item_id__withdraw_objection_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly item_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["WithdrawIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["WcFeedItemOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly healthz_healthz_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": {
                        readonly [key: string]: string;
                    };
                };
            };
        };
    };
    readonly put_bundle_internal_v1_app_catalog_fetch__tenant___source__bundles__sha256__put: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly tenant: string;
                readonly source: string;
                readonly sha256: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["StoredOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly result_internal_v1_app_catalog_fetch__tenant___source__result_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly tenant: string;
                readonly source: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["papaia_studio_control_plane__api__app_catalog_internal__ResultIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["papaia_studio_control_plane__api__app_catalog_internal__ResultOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly claim_internal_v1_app_catalog_fetch_claim_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["papaia_studio_control_plane__api__app_catalog_internal__ClaimIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["papaia_studio_control_plane__api__app_catalog_internal__ClaimOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly app_people_internal_v1_apps_people_post: {
        readonly parameters: {
            readonly query: {
                readonly tenant: string;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["AppPeopleIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": {
                        readonly [key: string]: unknown;
                    };
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly assistant_apps_internal_v1_assistant_apps_get: {
        readonly parameters: {
            readonly query: {
                readonly tenant: string;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": {
                        readonly [key: string]: unknown;
                    };
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly assistant_members_internal_v1_assistant_members_post: {
        readonly parameters: {
            readonly query: {
                readonly tenant: string;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["AssistantMembersIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": {
                        readonly [key: string]: unknown;
                    };
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly drift_reports_internal_v1_drift_reports_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["DriftReportIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": {
                        readonly [key: string]: boolean;
                    };
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly flow_enable_requests_internal_v1_flow_enable_requests_get: {
        readonly parameters: {
            readonly query: {
                readonly tenant: string;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["FlowEnableRequestsOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly request_flow_enabling_internal_v1_flow_enable_requests_post: {
        readonly parameters: {
            readonly query: {
                readonly tenant: string;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["FlowEnableIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 202: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["FlowEnableOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly flow_requested_internal_v1_flow_enable_requests_open_get: {
        readonly parameters: {
            readonly query: {
                readonly tenant: string;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["FlowRequestedOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly decline_flow_enabling_internal_v1_flow_enable_requests__request_id__decline_post: {
        readonly parameters: {
            readonly query: {
                readonly tenant: string;
            };
            readonly header?: never;
            readonly path: {
                readonly request_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: {
            readonly content: {
                readonly "application/json": components["schemas"]["FlowDeclineIn"] | null;
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 204: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly own_flow_runs_internal_v1_flow_runs_get: {
        readonly parameters: {
            readonly query: {
                readonly tenant: string;
                readonly app_id: string;
                readonly target: string;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["FlowRunsOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly record_flow_run_internal_v1_flow_runs_post: {
        readonly parameters: {
            readonly query: {
                readonly tenant: string;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["FlowRunIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 204: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly killswitch_set_internal_v1_killswitch_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["KillSwitchDocument"];
                };
            };
        };
    };
    readonly kill_list_internal_v1_killswitch_releases_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["KillListDocument"];
                };
            };
        };
    };
    readonly killswitch_version_internal_v1_killswitch_version_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["VersionInfo"];
                };
            };
        };
    };
    readonly verify_device_internal_v1_kiosk_devices_verify_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["VerifyIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["DeviceConfigOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly verify_launch_internal_v1_launch_descriptors_verify_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["LaunchVerifyIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["LaunchVerifyOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly record_model_test_internal_v1_llm_model_tests_post: {
        readonly parameters: {
            readonly query: {
                readonly tenant: string;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["ModelTestIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 204: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly result_internal_v1_notice_mail__mail_id__result_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly mail_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["papaia_studio_control_plane__api__notice_mail__ResultIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["papaia_studio_control_plane__api__notice_mail__ResultOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly claim_internal_v1_notice_mail_claim_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["papaia_studio_control_plane__api__notice_mail__ClaimIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["papaia_studio_control_plane__api__notice_mail__ClaimOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly policy_bundle_internal_v1_policy_bundle_get: {
        readonly parameters: {
            readonly query: {
                readonly tenant: string;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": {
                        readonly [key: string]: unknown;
                    };
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly resolve_release_internal_v1_releases_resolve_get: {
        readonly parameters: {
            readonly query: {
                readonly tenant: string;
                readonly slug: string;
                readonly release: string;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": {
                        readonly [key: string]: unknown;
                    };
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly revocation_feed_internal_v1_revocations_get: {
        readonly parameters: {
            readonly query?: {
                readonly after_seq?: number;
                readonly limit?: number;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["RevocationFeed"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly result_internal_v1_studio_notices__notice_id__result_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly notice_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["NoticeResultIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["NoticeResultOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly claim_internal_v1_studio_notices_claim_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["NoticeClaimIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["NoticeClaimOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly store_schema_internal_v1_tenants__tenant__apps__app_id__store_schema_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly tenant: string;
                readonly app_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": {
                        readonly [key: string]: unknown;
                    };
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly builder_clients_internal_v1_tenants__tenant__builder_clients_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly tenant: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["BuilderClientsDocument"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly report_file_safety_internal_v1_tenants__tenant__file_safety_put: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly tenant: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["FileSafetyIn"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 204: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly report_flow_observations_internal_v1_tenants__tenant__flow_observations_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly tenant: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["FlowObservationBatch"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["AcceptedOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly inventory_internal_v1_tenants__tenant__inventory_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly tenant: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": {
                        readonly [key: string]: unknown;
                    };
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly preview_document_internal_v1_tenants__tenant__previews__preview_id__get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly tenant: string;
                readonly preview_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["PreviewDocument"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly principal_status_internal_v1_tenants__tenant__principals__sub__get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly tenant: string;
                readonly sub: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["PrincipalStatus"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly report_logout_internal_v1_tenants__tenant__revocations_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly tenant: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["LogoutReport"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 202: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly role_mappings_internal_v1_tenants__tenant__role_mappings_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly tenant: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["RoleMappingsDocument"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly report_security_events_internal_v1_tenants__tenant__security_events_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly tenant: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["SecurityEventBatch"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["AcceptedOut"];
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly report_storage_usage_internal_v1_tenants__tenant__storage_usage_put: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly tenant: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["StorageUseReport"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": {
                        readonly [key: string]: number;
                    };
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly report_usage_internal_v1_tenants__tenant__usage_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly tenant: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody: {
            readonly content: {
                readonly "application/json": components["schemas"]["UsageReport"];
            };
        };
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": {
                        readonly [key: string]: number;
                    };
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly readyz_readyz_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": unknown;
                };
            };
        };
    };
    readonly list_groups_scim_v2_Groups_get: {
        readonly parameters: {
            readonly query?: {
                readonly filter?: string | null;
                readonly startIndex?: number;
                readonly count?: number;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": unknown;
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly create_group_scim_v2_Groups_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": unknown;
                };
            };
        };
    };
    readonly get_group_scim_v2_Groups__group_id__get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly group_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": unknown;
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly replace_group_scim_v2_Groups__group_id__put: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly group_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": unknown;
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly delete_group_scim_v2_Groups__group_id__delete: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly group_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 204: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly patch_group_scim_v2_Groups__group_id__patch: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly group_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": unknown;
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly service_provider_config_scim_v2_ServiceProviderConfig_get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": unknown;
                };
            };
        };
    };
    readonly list_users_scim_v2_Users_get: {
        readonly parameters: {
            readonly query?: {
                readonly filter?: string | null;
                readonly startIndex?: number;
                readonly count?: number;
            };
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": unknown;
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly create_user_scim_v2_Users_post: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path?: never;
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": unknown;
                };
            };
        };
    };
    readonly get_user_scim_v2_Users__user_id__get: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly user_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": unknown;
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly replace_user_scim_v2_Users__user_id__put: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly user_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": unknown;
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly delete_user_scim_v2_Users__user_id__delete: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly user_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 204: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readonly patch_user_scim_v2_Users__user_id__patch: {
        readonly parameters: {
            readonly query?: never;
            readonly header?: never;
            readonly path: {
                readonly user_id: string;
            };
            readonly cookie?: never;
        };
        readonly requestBody?: never;
        readonly responses: {
            /** @description Successful Response */
            readonly 200: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": unknown;
                };
            };
            /** @description Validation Error */
            readonly 422: {
                headers: {
                    readonly [name: string]: unknown;
                };
                content: {
                    readonly "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
}
