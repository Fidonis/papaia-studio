/** English texts of the suite integration (origin and data owner of sources). */
export const suiteAdminEn = {
  admin: {
    connectors: {
      origin: "Origin",
      originManual: "Registered by hand",
      originPlatform: "Platform: {addon} / {id}",
      originPlatformVersion: "Platform: {addon} / {id} (version {version})",
      dataOwner: "Data owner",
      dataOwnerMissing: "Not set",
      dataOwnerGroup: "Group {name}",
      dataOwnerPerson: "Person {name}",
    },
  },
  kill: {
    levels: { source: "Platform source" },
  },
  adminArea: {
    sources: {
      title: "Integrations",
      intro: "Everything the papaia platform offers appears here without manual work as soon as an add-on is installed. An offer allows nothing yet: \"Enable\" creates a proposal. The integration becomes usable only after a second administrator and the data owner agreed. Its functions are then pinned like for every integration.",
      caption: "Integrations from the platform catalog",
      connection: "Integration",
      provider: "Provider",
      kind: "Kind",
      kinds: { mcp: "MCP server", rest: "REST API", ui: "User interface", me: "My area" },
      functions: "Functions",
      functionsHint: "As declared in the platform catalog. You set functions and data classes after the approval.",
      noFunctions: "No functions declared",
      effects: { read: "reads", write: "writes", delete: "deletes", send: "sends", check: "checks" },
      maxClass: "Highest data class",
      state: "State",
      offered: "Offered",
      missing: "No longer present",
      notConnectable: "Cannot be enabled",
      connectedAs: "Enabled as {names}",
      connect: "Enable",
      connectLabel: "Enable {title}",
      connectTitle: "Enable {title}",
      connectIntro: "Creates a proposal. An administrator and the data owner must agree; while the four-eyes principle is on, neither may be you.",
      name: "Integration name",
      nameHint: "Letters, digits, dot, dash and underscore; at most 64 characters.",
      owner: "Data owner",
      ownerHint: "Write group: and the group name, or person: and the identifier of the person. They must agree and later decide about weakenings.",
      propose: "Create proposal",
      proposed: "Proposal created. It waits for an administrator and the data owner.",
      errors: {
        name: "Please enter a valid name.",
        owner: "Please enter group: and the group name, or person: and the identifier of the person.",
      },
    },
    kill: {
      levelHint: { source: "Every integration from one platform source, for example everything Paperless provides" },
      targetHint: { source: "platform: and the add-on, optionally followed by a slash and the source, for example platform:paperless" },
    },
  },
  audit: {
    events: {
      config: { approval_recorded: "First of two approvals given" },
      platform: { sources_changed: "Offered platform sources changed" },
    },
  },
};
