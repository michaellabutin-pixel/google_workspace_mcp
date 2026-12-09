# INSTALL-PO.md - installing the Chat read-only fork (KAN-46)

Extension: `workspace-mcp-chat-ro-fork` v`2.10.0-fork.1` (display name
"Google Workspace MCP - Chat read-only (fork KAN-46)"). Base: upstream v2.10.0 + KAN-45.
Mode: Google Chat only, read-only. This is pinned in `manifest.json`
(`WORKSPACE_MCP_TOOLS=chat`, `WORKSPACE_MCP_READ_ONLY=true`, `WORKSPACE_MCP_DISABLED_TOOLS=download_chat_attachment`);
you do not set it yourself. The extension has a different name from the old one, so both can be
installed side by side; this makes rollback a toggle. Keep only ONE of them enabled.

File: `/Users/mike/Documents/workspace-mcp-fork/dist-mcpb/workspace-mcp-chat-ro-fork-2.10.0-fork.1.mcpb`
(expected SHA-256: see the KAN-46 report / Jira comment). Rebuild: `scripts/build-fork-mcpb.sh <out-dir>`
from a clean checkout.

## OAuth client: where the credentials come from

v2.10.0 has no `client_secret.json` in the repo and the `.mcpb` contains none. The Google OAuth
client (Client ID + Client secret) is entered in the extension settings
(`GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET`) and stored by Claude Desktop. Take the
SAME values as in the old extension (Cloud Console > APIs & Services > Credentials > your
OAuth client of type Desktop app / "installed"; you can download its JSON there). Never commit it.
Redirect URI default `http://localhost:8000/oauth2callback` (keep it as it was in the old setup).

## Steps

1. **Verify the file.** `shasum -a 256 /Users/mike/Documents/workspace-mcp-fork/dist-mcpb/workspace-mcp-chat-ro-fork-2.10.0-fork.1.mcpb`
   must equal the SHA-256 from the report. If not, stop.
2. **Disable the old extension.** Claude Desktop > Settings > Extensions > "Google Workspace MCP"
   (v1.23.1-2) > toggle off (do NOT uninstall: it is your rollback). Write down its Client ID,
   redirect URI and email.
3. **MANDATORY, before installing or enabling the fork: move the old token aside.** Both extensions
   use the same token file. If it stays, the fork silently reuses the old token (which may carry
   WRITE scopes), no consent screen appears, and a later `start_google_auth` can overwrite the old
   token without a backup. Run (replace `<email>`):
   ```
   cd ~/.google_workspace_mcp/credentials
   ls -l <email>.json                                  # must exist; if not, stop and report
   mv <email>.json <email>.json.v1.23.1.bak            # do not delete
   ls -l <email>.json.v1.23.1.bak
   ```
4. **Install the new one.** Double-click the `.mcpb` (or drag into Settings > Extensions) > Install.
   The first start is slow: `uv` downloads Python >= 3.11 and dependencies (needs network).
5. **Fill in the settings.** `User Google Email` = your address (required), `Google OAuth Client ID`
   / `Client Secret` = values from the old extension, rest at defaults. Enable the extension.
6. **Enable the People API** in the same Cloud project as the OAuth client: Cloud Console >
   APIs & Services > Library > "Google People API" > Enable (`get_my_chat_user` uses `people/me`).
   Google Chat API must stay enabled.
7. **Consent.** In a conversation ask Claude to run `start_google_auth` for your email, open the link.
   The consent screen must list ONLY these (Google wording may vary):
   - Chat: view messages (`chat.messages.readonly`)
   - Chat: view spaces (`chat.spaces.readonly`)
   - Chat: view members/memberships (`chat.memberships.readonly`)
   - Contacts: view (`contacts.readonly`)
   - Basic: email address (`userinfo.email`), profile (`userinfo.profile`), `openid`
   If anything else appears (anything that can send, edit, create or delete; Gmail, Drive, Calendar,
   etc.): STOP, do not approve, report. Note: `chat.memberships.readonly` and `contacts.readonly`
   go beyond the literal AC2 list (messages + spaces); they come from KAN-45, are read-only, and
   TL accepted them.
8. **Check there are no write tools.** New conversation, tools list of the extension. Expected exactly
   5: `list_spaces`, `get_messages`, `search_messages`, `get_my_chat_user`, `start_google_auth`
   (verified by stdio `tools/list`). NOT expected: `send_message`, `create_reaction`,
   `download_chat_attachment`, or anything from other Google services. Any such tool = stop, report.
   Also check `list_spaces` answers without you giving an email.
9. **Manual checks** (from the KAN-45 QA report, "Left for PO"), below.
10. **Rollback.** Settings > Extensions: disable/uninstall the fork. Then restore the old token:
    ```
    cd ~/.google_workspace_mcp/credentials
    mv <email>.json.v1.23.1.bak <email>.json      # overwrites the fork's token; losing it is fine
    ```
    Then enable the old "Google Workspace MCP" v1.23.1-2.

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
