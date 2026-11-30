# Examples for the prompt pack

Two complete, minimal apps that show a chat assistant what the platform expects. Both pass
`papaia-studio check` (they are checked with the templates by `templates/scripts/check_templates.py`).

| Example | Shows |
|---|---|
| [dashboard](dashboard/) | One aggregating data view, values rendered as text in a table, German and English, error and kill-switch handling |
| [form](form/) | A store table without personal columns, labelled fields, client-side validation, status and alert regions |

Paste the files into a conversation as examples, or attach the folder. To run one locally, vendor
the SDK first (`node templates/scripts/vendor-sdk.mjs templates/prompt-pack/examples/form`), then
`papaia-studio dev`.
