# Share the account switching logic with bash/zsh.
function codex-switch --description 'Switch Codex account and restart the app-server'
    bash --norc -c 'source "$HOME/.shell/common/10_codex.sh"; codex-switch "$@"' codex-switch $argv
end

function cx --description 'Toggle Codex accounts, or choose with --select'
    codex-switch $argv
end
