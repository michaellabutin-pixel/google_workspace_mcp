# FORK.md - Chat completeness patch (KAN-45)

Fork of [taylorwilsdon/google_workspace_mcp](https://github.com/taylorwilsdon/google_workspace_mcp)
(extension/PyPI name `workspace-mcp`).

- **Base:** tag `v2.10.0` (commit `519111dd`, 2026-12-08 = upstream `main` at fork time).
  The PO's installed extension is "v1.23.1-2"; upstream has no `v1.23.1-2` tag (nearest: `v1.23.1`).
  An earlier port on `v1.23.1` exists on branch `feature/KAN-45-chat-completeness` (kept for
  reference; superseded by this branch `feature/KAN-45-chat-completeness-v2`).
- **License:** MIT, (c) 2025 Taylor Wilsdon. Forking, modifying and redistributing (including a
  rebuilt `.mcpb`) is allowed if the copyright and license notice is kept. `LICENSE` is unchanged,
  README has a fork notice. No CLA, no copyleft.

## What upstream v2.10.0 already had (taken as is)

- `list_spaces` / `get_messages`: `spaceType = "SPACE"` quoted; per-page `page_token` and a
  `Next page token:` line (the caller passes it back). Default behaviour is unchanged in this fork.
- `list_spaces(space_id=...)` member listing, DM/group naming after members, `search_messages`.

## What this fork adds (all read-only)

Code lives in `gchat/fork_helpers.py` (new) plus small edits in `gchat/chat_tools.py`.

| Tool | Addition |
|---|---|
| `list_spaces` | `active_since` (RFC 3339; no offset = UTC): reads ALL pages, keeps spaces with `lastActiveTime` >= it (client-side; Chat API cannot filter on it), newest first; spaces without `lastActiveTime` dropped. `max_spaces` (default 0): opt-in auto-walk of pages, soft cap (see below); result sorted by `lastActiveTime`. With `active_since` the output says `Scanned X spaces, matched Y, skipped Z without lastActiveTime`; use `page_size=1000` to minimise requests. Invalid `active_since` gives an input error. Output lines now end with `lastActiveTime: ...` when present. |
| `get_messages` | `max_messages` (default 0): opt-in auto-walk (soft cap, see below) with an exact `Next page token`. Output adds `[sender: users/{id} (HUMAN\|BOT)]`, `[thread: ...]` for every threaded message (upstream: replies only), `[mentions: users/{id} (Name), users/all (@all)]` from USER_MENTION annotations. Message resource name is the existing `(Message ID: spaces/S/messages/M)` line. |
| `get_my_chat_user` (new) | Your own `users/{id}` (+ name, email) from People API `people/me` (same numeric id as Chat `users/{id}`). Scope `contacts.readonly` - already part of `--permissions chat:readonly`. In the `extended` tier. |

**`pageSize` and caps (review m-2):** the Chat API expects the same parameters on every page of a
pagination, so `pageSize` is constant. A client-side trim of the last page would make the
continuation token skip the trimmed items, so `max_spaces` / `max_messages` are SOFT caps: paging
stops after the page that reaches the cap, which may return up to `page_size - 1` extra items, and
the `Next page token` stays exact. **Loop guard (m-3):** if the API returns a `nextPageToken`
already seen in this call (or equal to the incoming `page_token`), paging stops and the output
contains a `WARNING: ... same nextPageToken ...` line; the looping token is not offered.

**Pagination choice:** upstream is page-by-page (the model passes `page_token`). Defaults stay
identical, so upstream callers are unaffected. Auto-walk is opt-in (`max_spaces`, `max_messages`,
and implicitly `active_since`), because the use case (>= 1000 spaces) needs a full client-side
filter that cannot be done page by page.

Caveats: with `active_since`/`max_spaces` over unnamed DMs/groups, upstream naming performs
member lookups per unnamed space, but only for spaces that survive the `active_since` filter.
Not verified on a real account (PO): `people/me` id == `[sender: users/{id}]` of your own
message; >1000 spaces; deep link format (spike section 7, not attempted).

## Known limitations

- A mention added by EDITING an older message inside the window is not found by a
  `createTime` filter (the message's `createTime` is older than the window). Also, `lastActiveTime`
  filtering assumes it moves on new messages (including thread replies); to be confirmed on the
  real account in KAN-46.
- Spaces without `lastActiveTime` (normally spaces with no messages) are dropped by
  `active_since`; their number is reported in the `Scanned ... skipped ...` line.
- Deep link format for a message was not investigated.

## Tests

```
cd /Users/mike/Documents/workspace-mcp-fork
uv venv --python 3.12 .venv                     # v2 needs Python >= 3.11
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/python -m pytest tests/gchat tests/test_skill_sync.py -q
```

New tests: `tests/gchat/test_chat_fork.py` (stubbed Chat/People API, no network). Upstream's
`tests/test_skill_sync.py` forces skill docs to list every tool/parameter, so
`skills/managing-google-workspace/` was updated too.
Full suite on untouched `v2.10.0`: 29 failures, all in `tests/gcontacts/test_contacts_integration.py`
(order-dependent, they pass in isolation). With this fork: the same 29, no others.

## Building the `.mcpb`

KAN-46 (branch `feature/KAN-46-mcpb-build`): `manifest.json` is the fork manifest
(`name` `workspace-mcp-chat-ro-fork`, version `2.10.0-fork.1`, env `WORKSPACE_MCP_TOOLS=chat` +
`WORKSPACE_MCP_READ_ONLY=true`; no `--permissions` arg, the two ways are not combined;
`USER_GOOGLE_EMAIL` is `required`; `WORKSPACE_MCP_DISABLED_TOOLS=download_chat_attachment`; `uv run --frozen`;
no `GOOGLE_PSE_*`). Build from a clean, committed tree:

```
scripts/build-fork-mcpb.sh /some/output/dir     # default ./dist-mcpb (git-ignored)
```

The script packs a `git archive HEAD` export with `@anthropic-ai/mcpb` (pinned, `MCPB_VERSION`),
honours `.mcpbignore`, and fails if the archive contains `.venv`, `.git`, `tests`, `.env*`,
`client_secret*.json`, keys or token files. It contains no secrets: v2.10.0 has no
`client_secret.json` in the repo; the OAuth client id/secret come from the extension settings.
`.mcpb` bundles source only; `uv` resolves dependencies on the user's machine at first start.
Reproducibility is by archive CONTENT, not by zip hash: a rebuild from the same commit has a different
SHA-256 (timestamps in the zip) but identical files; compare by unzipping and `diff -r`. The SHA-256 only
identifies the exact file handed to the PO.
Install and rollback steps for the PO: `INSTALL-PO.md`.

## Breaking changes v1.23.1 -> v2.10.0 for the PO's installation

- Python >= 3.11 (was 3.10): `manifest.json` `runtimes.python` and `pyproject.toml`.
- Major dependency bumps: `fastmcp` >= 4.1.2 (was 3.4.4), `mcp` >= 2.2.0 (was 1.28.1),
  `google-api-python-client` >= 2.201, `fastapi` >= 0.133. uv resolves them at start; first run
  needs network and takes longer.
- `manifest.json` `user_config` fields (OAuth client id/secret, `USER_GOOGLE_EMAIL`, ports, ...)
  are unchanged, so existing config values carry over.
- New Chat scope `chat.memberships.readonly` (names DMs after members; in default Chat scopes).
  Upstream says earlier tokens keep working without re-consent, but re-consent is likely needed
  after changing the scope set; the People API must be enabled in the Cloud project.
- Chat in 2.x: `list_spaces(space_id=...)` lists members (needs memberships scope);
  unnamed DM/group labels are resolved by member lookups.
- Tool changes outside Chat (breaking `!` commits): Slides `get_page_thumbnail` replaced by
  `render_page_to_image`; Slides `get_presentation` now reads by action
  (deck/layouts/page/markup). Calendar `manage_calendar_sharing` added. Irrelevant if only Chat
  is enabled.
- Server filtering: `--tools`, `--tool-tier`, `--read-only`, `--permissions` and the `WORKSPACE_MCP_*`
  env equivalents exist in both v1.23.1 and v2.10.0 (checked in `main.py`), so the read-only Chat
  setup does not depend on the upgrade.
- This list was compiled from `git diff`/`git log` of manifest, pyproject, scopes and commit
  subjects, not by running the extension.

## Pulling changes from upstream

```
# Right after cloning, `origin` is still upstream. After creating the GitHub fork:
git remote rename origin upstream   # only if origin is still upstream
git remote add origin <your-fork-url>
git fetch upstream --tags
git checkout -b sync/<tag> feature/KAN-45-chat-completeness-v2
git rebase <new-tag>                # or merge
.venv/bin/python -m pytest tests/gchat tests/test_skill_sync.py -q
```

Our changes touch only: `gchat/fork_helpers.py`, `gchat/chat_tools.py` (imports + small hunks),
`core/tool_tiers.yaml`, `skills/managing-google-workspace/{SKILL.md,references/chat.md}`,
`tests/gchat/test_chat_fork.py`, `README.md` (notice), `FORK.md`. If upstream later adds
`lastActiveTime` or mention output, drop our duplicate. Consider sending `active_since`,
mentions output and `get_my_chat_user` upstream as PRs.
