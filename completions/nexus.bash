# Bash completion for the NEXUS CLI.
# Install to: /etc/bash_completion.d/nexus or ~/.local/share/bash-completion/completions/nexus

_nexus_completions() {
    local cur="${COMP_WORDS[COMP_CWORD]}"
    local commands="status doctor diagnose automate top watch serve services packages service history incident report"
    local subcmds=""

    case "${COMP_WORDS[1]}" in
        service)
            subcmds="start stop restart"
            ;;
        incident)
            subcmds="ack resolve open list"
            ;;
        packages)
            subcmds="update"
            ;;
    esac

    if [ "$COMP_CWORD" -eq 1 ]; then
        COMPREPLY=( $(compgen -W "$commands" -- "$cur") )
    elif [ "$COMP_CWORD" -eq 2 ] && [ -n "$subcmds" ]; then
        COMPREPLY=( $(compgen -W "$subcmds" -- "$cur") )
    else
        COMPREPLY=( $(compgen -f -- "$cur") )
    fi
}

complete -F _nexus_completions nexus
