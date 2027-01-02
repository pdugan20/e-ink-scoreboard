# Shared by service setup, verification, and uninstall.
CRON_JOB="0 4 * * * /sbin/shutdown -r now"
CRON_COMMENT="# E-Ink Scoreboard: Daily reboot at 4 AM for memory management"

has_scoreboard_reboot() {
    crontab -l 2>/dev/null | awk -v tag="$CRON_COMMENT" -v job="$CRON_JOB" '
        tagged && $0 == job { found = 1 }
        { tagged = ($0 == tag) }
        END { exit !found }
    '
}

remove_scoreboard_reboot() (
    # Only remove a matching pair. A similar command may belong to another job.
    local work
    work=$(mktemp -d "${TMPDIR:-/tmp}/scoreboard-reboot-cron.XXXXXXXX")
    trap 'rm -rf "$work"' EXIT
    crontab -l > "$work/before"
    awk -v tag="$CRON_COMMENT" -v job="$CRON_JOB" '
        tagged {
            tagged = 0
            if ($0 == job) next
            print tag
        }
        $0 == tag { tagged = 1; next }
        { print }
        END { if (tagged) print tag }
    ' "$work/before" > "$work/after"
    crontab - < "$work/after"
)
