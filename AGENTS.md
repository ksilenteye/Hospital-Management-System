## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

When the user types `/graphify`, use the installed graphify skill or instructions before doing anything else.

Rules:
- When graphify-out/graph.json exists, run `..\.venv\Scripts\graphify.exe query "<question>"` before your first grep, search or source-file read for a codebase question. Read raw files only for lines the graph or an earlier read already located. Use `..\.venv\Scripts\graphify.exe path "<A>" "<B>"` for relationships and `..\.venv\Scripts\graphify.exe explain "<concept>"` for focused concepts. Use `..\.venv\Scripts\graphify.exe section "<heading>"` to retrieve a Markdown section. If the parent virtual environment is unavailable, use the active environment's `graphify` executable.
- Dirty graphify-out/ files are expected after hooks or incremental updates; dirty graph files are not a reason to skip graphify. Only skip graphify if the task is about stale or incorrect graph output, or the user explicitly says not to use it.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `..\.venv\Scripts\graphify.exe update .` to keep the graph current (AST-only, no API cost).
- `graphify-out/graph.json` is generated local navigation data, not application source. Refresh it after code changes and do not edit it by hand.
