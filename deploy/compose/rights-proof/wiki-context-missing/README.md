# Placeholder build context

The wiki MCP image is not publicly pullable. Set `PAPAIA_STUDIO_RP_WIKI_MCP_CONTEXT`
to a checkout of the wiki MCP server to build it; this directory has no
Dockerfile on purpose, so a build without the variable fails loudly instead of
producing a fake server.
