# Toggle two saved accounts, otherwise use codex-auth's picker. Restart the
# app-server only after a successful account change.
codex-switch() {
    if [ "$#" -gt 1 ]; then
        printf 'Usage: cx [account | --select]\n' >&2
        return 2
    fi
    case "${1:-}" in
        -h|--help)
            printf '%s\n' \
                'Usage: cx [account | --select]' \
                '  cx            Toggle two accounts; otherwise open the picker.' \
                '  cx 01         Switch by number, alias, email, or query.' \
                '  cx --select   Always open the account picker.' \
                'Restarts the Codex app-server after the active account changes.'
            return 0
            ;;
    esac

    local dependency accounts account_state before after target
    for dependency in codex-auth codex python3; do
        command -v "$dependency" >/dev/null 2>&1 || {
            printf 'Command not found: %s\n' "$dependency" >&2
            return 127
        }
    done

    accounts=$(command codex-auth list --skip-api --json) || return $?
    account_state=$(python3 -c '
import json, sys
data = json.load(sys.stdin)
accounts = data["accounts"]
active = data["active_account_key"]
target = ""
if len(accounts) == 2 and sum(a["account_key"] == active for a in accounts) == 1:
    target = next(a["number"] for a in accounts if a["account_key"] != active)
print(active or "-", target)
' <<< "$accounts") || return $?
    read -r before target <<< "$account_state"

    case "${1:-}" in
        --select|-s) target= ;;
        '') ;;
        *) target=$1 ;;
    esac
    if [ -n "$target" ]; then
        command codex-auth switch "$target" --skip-api || return $?
    else
        command codex-auth switch --skip-api || return $?
    fi

    # A cancelled picker can exit successfully. Check the actual account before
    # restarting so cancellation and selecting the current account are no-ops.
    accounts=$(command codex-auth list --skip-api --json) || return $?
    after=$(python3 -c 'import json, sys; print(json.load(sys.stdin)["active_account_key"] or "-")' <<< "$accounts") || return $?
    [ "$before" != "$after" ] || return 0

    command codex app-server daemon restart || {
        printf '%s\n' 'Account switched, but daemon restart failed. Retry: codex app-server daemon restart' >&2
        return 1
    }
}

cx() {
    codex-switch "$@"
}
