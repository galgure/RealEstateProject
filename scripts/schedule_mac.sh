#!/bin/bash
# Run the pipeline automatically on this Mac, three times a day (9:00, 15:00, 21:00).
#
#   bash scripts/schedule_mac.sh install     # turn the schedule on
#   bash scripts/schedule_mac.sh run-now     # run it once right away, to test
#   bash scripts/schedule_mac.sh status      # is it on? when did it last run?
#   bash scripts/schedule_mac.sh uninstall   # turn the schedule off
#
# It uses launchd, the scheduler built into macOS. If the Mac is asleep at a
# run time, the run happens when it wakes up. If the Mac is off, that run is skipped.
# While a run is going, caffeinate keeps the Mac from falling asleep, so it can
# finish even if you walk away (closing the lid still stops it).
# Output goes to logs/pipeline.log in the project folder.

set -e

LABEL="com.realestate.pipeline"
PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
PYTHON="$PROJECT_DIR/.venv/bin/python"
LOG="$PROJECT_DIR/logs/pipeline.log"
RUN_HOURS=(9 15 21)

install() {
    if [ ! -x "$PYTHON" ]; then
        echo "Could not find $PYTHON. Create the virtual environment first (see README)."
        exit 1
    fi
    mkdir -p "$PROJECT_DIR/logs" "$HOME/Library/LaunchAgents"

    intervals=""
    for hour in "${RUN_HOURS[@]}"; do
        intervals+="        <dict><key>Hour</key><integer>$hour</integer><key>Minute</key><integer>0</integer></dict>
"
    done

    cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>$LABEL</string>
    <key>ProgramArguments</key>
    <array>
        <string>/usr/bin/caffeinate</string>
        <string>-i</string>
        <string>$PYTHON</string>
        <string>$PROJECT_DIR/main.py</string>
    </array>
    <key>WorkingDirectory</key><string>$PROJECT_DIR</string>
    <key>StartCalendarInterval</key>
    <array>
$intervals    </array>
    <key>StandardOutPath</key><string>$LOG</string>
    <key>StandardErrorPath</key><string>$LOG</string>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PYTHONUNBUFFERED</key><string>1</string>
        <key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
    </dict>
</dict>
</plist>
PLIST

    launchctl unload "$PLIST" 2>/dev/null || true
    launchctl load "$PLIST"
    echo "Scheduled: the pipeline will run every day at ${RUN_HOURS[*]} o'clock."
    echo "Log file: $LOG"
}

case "$1" in
    install) install ;;
    run-now)
        launchctl start "$LABEL"
        echo "Started. Follow it with: tail -f logs/pipeline.log"
        ;;
    status)
        if launchctl list | grep -q "$LABEL"; then echo "Schedule is ON."; else echo "Schedule is OFF."; fi
        [ -f "$LOG" ] && { echo "Last lines of $LOG:"; tail -n 5 "$LOG"; }
        ;;
    uninstall)
        launchctl unload "$PLIST" 2>/dev/null || true
        rm -f "$PLIST"
        echo "Schedule removed."
        ;;
    *)
        echo "Usage: bash scripts/schedule_mac.sh install | run-now | status | uninstall"
        exit 1
        ;;
esac
