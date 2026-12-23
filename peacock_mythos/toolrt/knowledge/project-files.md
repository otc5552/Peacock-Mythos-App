# project_search: his own files, on this laptop

Use it for programming work in his projects: find where something is defined, how a
function is called, what a config looks like. It searches the indexed folders only,
on this machine, with no network at all.

## Inputs

- `query` (required): words or a symbol name. Code and Arabic both work.
- `path` (optional): limit the search to one folder inside an indexed root.
- `limit` (optional, default 8).

## Allowed and refused

- Read-only. It never writes, never leaves the indexed roots, and never follows a
  link out of them.
- It skips what is not code or text: binaries, images, `.git`, virtualenvs,
  `node_modules`, build output.

## Failure modes

- No hits: the file is not indexed. Say which roots are indexed and ask him to add
  the folder, rather than guessing at the code.
- Hits that are all in tests or docs: rephrase with the symbol name alone.

## Examples

1. Find a function.
   `{"query": "def create_llm"}`
2. Find where a setting is read.
   `{"query": "tool_mode", "path": "peacock_mythos"}`
3. Find an Arabic string.
   `{"query": "رن تايم"}`

كلمات عربية: ابحث في ملفات المشروع، الكود بتاعي، وين الدالة، ملفات محلية.
