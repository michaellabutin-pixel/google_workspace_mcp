# INSTALL-PO.md - installing the Chat read-only fork (KAN-46)

Extension: `workspace-mcp-chat-ro-fork` v`2.10.0-fork.1` (display name
"Google Workspace MCP - Chat read-only (fork KAN-46)"). Base: upstream v2.10.0 + KAN-45.
Mode: Google Chat only, read-only. This is pinned in `manifest.json`
(`WORKSPACE_MCP_TOOLS=chat`, `WORKSPACE_MCP_READ_ONLY=true`); you do not set it yourself.
The extension has a different name from the old one, so both can be installed side by side;
this makes rollback a toggle. Keep only ONE of them enabled.

File: `<scratch>/mcpb/workspace-mcp-chat-ro-fork-2.10.0-fork.1.mcpb` (path and SHA-256 are in the
KAN-46 report). Rebuild: `scripts/build-fork-mcpb.sh <out-dir>` from a clean checkout.

## OAuth client: where the credentials come from

v2.10.0 has no `client_secret.json` in the repo and the `.mcpb` contains none. The Google OAuth
client (Client ID + Client secret) is entered in the extension settings
(`GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`) and stored by Claude Desktop. Take the
SAME values as in the old extension (Cloud Console > APIs & Services > Credentials > your
OAuth client of type Desktop app / "installed"; you can download its JSON there). Never commit it.
Redirect URI default `http://localhost:8000/oauth2callback` (keep it as it was in the old setup).

## Steps

1. **Disable the old extension.** Claude Desktop > Settings > Extensions > "Google Workspace MCP"
   (v1.23.1-2) > turn the toggle off (do NOT uninstall yet: it is your rollback). Write down its
   current settings (Client ID, redirect URI, email) before you do.
2. **Install the new one.** Double-click the `.mcpb` (or drag it into Settings > Extensions) >
   Install. First start is slow: `uv` downloads Python >= 3.11 and dependencies (needs network).
3. **Fill in the settings.** `User Google Email` = your address (required in this build),
   `Google OAuth Client ID` / `Client Secret` = the values from the old extension, leave the rest
   at defaults. Enable the extension.
4. **Enable the People API** in the same Google Cloud project as the OAuth client: Cloud Console >
   APIs & Services > Library > "Google People API" > Enable (`get_my_chat_user` uses `people/me`).
   Google Chat API must be enabled too (it already was for v1.23.1).
5. **Give consent again.** Scopes changed (new: `chat.memberships.readonly`, `contacts.readonly`).
   The old token is stored at `~/.google_workspace_mcp/credentials/<your-email>.json` and is shared
   with the old extension. If the new extension answers with a scope error, or does not ask for
   consent, move that file aside (`mv` it to a backup, do not delete it), then in a chat ask
   Claude to run `start_google_auth` for your email, open the link and approve ONLY read-only
   Chat / contacts scopes. If the consent screen shows any write scope (send, edit, delete),
   stop and report it.
6. **Check there are no write tools.** Start a new conversation, open the tools list of the
   extension (the "+" / connectors menu > the extension). Expected: `list_spaces`,
   `get_messages`, `search_messages`, `get_my_chat_user`, `download_chat_attachment` (saves an
   attachment to local disk, does not write to Chat) and `start_google_auth` - 6 tools in total
   (verified by a stdio `tools/list`). NOT expected: `send_message`, `create_reaction`,
   or anything from Gmail/Drive/Docs/Calendar/Sheets/Slides/Forms/Tasks. Any such tool = stop, report.
7. **Manual checks** (from the QA report KAN-45, "Left for PO"), see below.
8. **Rollback.** Settings > Extensions: disable/uninstall `...chat-ro-fork`, enable the old
   "Google Workspace MCP" v1.23.1-2. If you moved the credentials file aside in step 5, put the
   backup back. Nothing else is touched by the fork (it only reads/writes the credentials dir).

## Manual checks (Left for PO, KAN-45 QA report)

1. 1000+ spaces: `list_spaces(page_size=1000, active_since=<now-48h>)`. Expect
   `Scanned N spaces` with N > 1000 (if you really have that many), a small `skipped ... without
   lastActiveTime`, results sorted newest first, DMs present.
2. `get_my_chat_user` returns `users/X`. In a DM / space where you wrote, `get_messages` shows
   `[sender: users/X (HUMAN)]` on your own message with the same X. A message where someone
   @-mentioned you shows `[mentions: users/X (...)]`; @all shows `users/all`.
3. Continuation tokens: in a busy space with a window >= 48 h,
   `get_messages(message_filter="createTime > \"...\"", max_messages=...)` returns more than 50
   messages; pass the printed `Next page token` back and check there is no gap or duplicate at the
   boundary.
4. `lastActiveTime`: reply in a thread of an old space and send/receive a new DM; they must appear
   in `list_spaces(active_since=...)`. For 2-3 spaces dropped by the filter,
   `get_messages` with `createTime > <since>` must return nothing. (Known gap: a mention added
   by EDITING an old message is not found.)
5. Deep link format (AC9) remains unverified.

Report results in KAN-46.
