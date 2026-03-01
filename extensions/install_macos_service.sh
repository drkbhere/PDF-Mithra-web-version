#!/bin/bash
# Pdf-Mithra — macOS Quick Action (right-click Finder service) installer
#
# This script creates a macOS Finder Quick Action that lets you
# right-click any PDF and extract its annotations to the clipboard.
#
# Usage:  bash install_macos_service.sh
# Remove: bash install_macos_service.sh --uninstall

set -euo pipefail

SERVICE_NAME="Extract PDF Annotations with Pdf-Mithra"
SERVICES_DIR="$HOME/Library/Services"
WORKFLOW_DIR="$SERVICES_DIR/${SERVICE_NAME}.workflow"
CONTENTS_DIR="$WORKFLOW_DIR/Contents"

# ── Locate the extract script ─────────────────────────────────────────────────
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
EXTRACT_SCRIPT="$SCRIPT_DIR/pdf_mithra_extract.py"

if [ ! -f "$EXTRACT_SCRIPT" ]; then
    echo "ERROR: pdf_mithra_extract.py not found next to this installer."
    exit 1
fi

# ── Uninstall ─────────────────────────────────────────────────────────────────
if [ "${1:-}" = "--uninstall" ]; then
    if [ -d "$WORKFLOW_DIR" ]; then
        rm -rf "$WORKFLOW_DIR"
        echo "Removed: $WORKFLOW_DIR"
        echo "Quick Action uninstalled."
    else
        echo "Quick Action not found (nothing to remove)."
    fi
    exit 0
fi

# ── Find Python 3 ─────────────────────────────────────────────────────────────
PYTHON3=""
for candidate in \
    "$(which python3 2>/dev/null)" \
    /opt/homebrew/bin/python3 \
    /usr/local/bin/python3 \
    /usr/bin/python3; do
    if [ -x "$candidate" ] 2>/dev/null; then
        # Verify PyMuPDF is available
        if "$candidate" -c "import fitz" 2>/dev/null; then
            PYTHON3="$candidate"
            break
        fi
    fi
done

if [ -z "$PYTHON3" ]; then
    echo "WARNING: Could not find Python 3 with PyMuPDF installed."
    echo "  Install it with:  pip3 install PyMuPDF"
    echo "  The Quick Action will be installed, but it will fail until PyMuPDF is available."
    PYTHON3="$(which python3 2>/dev/null || echo /usr/bin/python3)"
fi

echo "Using Python: $PYTHON3"
echo "Extract script: $EXTRACT_SCRIPT"

# ── Create workflow bundle ────────────────────────────────────────────────────
mkdir -p "$CONTENTS_DIR"

# The shell script that runs inside the Quick Action.
# $@ receives the selected PDF file paths (one per argument).
read -r -d '' SHELL_SCRIPT << 'SHELLEOF' || true
for f in "$@"; do
    case "$f" in
        *.pdf|*.PDF) ;;
        *) continue ;;
    esac

    RESULT=$("PYTHON_PLACEHOLDER" "SCRIPT_PLACEHOLDER" "$f" 2>&1)
    STATUS=$?

    if [ $STATUS -eq 0 ]; then
        printf '%s' "$RESULT" | /usr/bin/pbcopy
        /usr/bin/osascript -e 'display notification "Annotations copied to clipboard" with title "Pdf-Mithra"' 2>/dev/null || true
    else
        MSG=$(echo "$RESULT" | head -1)
        /usr/bin/osascript -e "display alert \"Pdf-Mithra — Extraction Failed\" message \"$MSG\"" 2>/dev/null || true
    fi
done
SHELLEOF

# Substitute the real paths
SHELL_SCRIPT="${SHELL_SCRIPT/PYTHON_PLACEHOLDER/$PYTHON3}"
SHELL_SCRIPT="${SHELL_SCRIPT/SCRIPT_PLACEHOLDER/$EXTRACT_SCRIPT}"

# Generate stable-ish UUIDs using md5 of the script path (no uuidgen on all systems)
UUID1=$(echo "${EXTRACT_SCRIPT}1" | md5 | tr '[:lower:]' '[:upper:]' | sed 's/\(........\)\(....\)\(....\)\(....\)\(............\)/\1-\2-\3-\4-\5/')
UUID2=$(echo "${EXTRACT_SCRIPT}2" | md5 | tr '[:lower:]' '[:upper:]' | sed 's/\(........\)\(....\)\(....\)\(....\)\(............\)/\1-\2-\3-\4-\5/')
UUID3=$(echo "${EXTRACT_SCRIPT}3" | md5 | tr '[:lower:]' '[:upper:]' | sed 's/\(........\)\(....\)\(....\)\(....\)\(............\)/\1-\2-\3-\4-\5/')

# ── Info.plist ────────────────────────────────────────────────────────────────
cat > "$CONTENTS_DIR/Info.plist" << 'INFOPLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
    "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDevelopmentRegion</key>    <string>English</string>
    <key>CFBundleIdentifier</key>           <string>com.pdfmithra.extract-service</string>
    <key>CFBundleName</key>                 <string>Extract PDF Annotations with Pdf-Mithra</string>
    <key>CFBundleVersion</key>              <string>1</string>
    <key>NSServices</key>
    <array>
        <dict>
            <key>NSMenuItem</key>
            <dict>
                <key>default</key>
                <string>Extract PDF Annotations with Pdf-Mithra</string>
            </dict>
            <key>NSMessage</key>     <string>runWorkflowAsService</string>
            <key>NSRequiredContext</key>
            <dict>
                <key>NSApplicationIdentifier</key>
                <string>com.apple.finder</string>
            </dict>
            <key>NSSendFileTypes</key>
            <array>
                <string>com.adobe.pdf</string>
            </array>
        </dict>
    </array>
</dict>
</plist>
INFOPLIST

# ── document.wflow ────────────────────────────────────────────────────────────
# Escape the shell script for embedding in XML (& < > -> entities)
ESCAPED_SCRIPT="${SHELL_SCRIPT//&/&amp;}"
ESCAPED_SCRIPT="${ESCAPED_SCRIPT//</&lt;}"
ESCAPED_SCRIPT="${ESCAPED_SCRIPT//>/&gt;}"
ESCAPED_SCRIPT="${ESCAPED_SCRIPT//\"/&quot;}"

cat > "$CONTENTS_DIR/document.wflow" << WFLOW
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
    "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>AMApplicationBuild</key>   <string>521.1</string>
    <key>AMApplicationVersion</key> <string>2.10</string>
    <key>AMDocumentVersion</key>    <string>2</string>
    <key>actions</key>
    <array>
        <dict>
            <key>action</key>
            <dict>
                <key>AMAccepts</key>
                <dict>
                    <key>Container</key> <string>List</string>
                    <key>Optional</key>  <true/>
                    <key>Types</key>
                    <array><string>com.adobe.pdf</string></array>
                </dict>
                <key>AMProvides</key>
                <dict>
                    <key>Container</key> <string>List</string>
                    <key>Types</key>
                    <array><string>com.apple.cocoa.pasteboard.item</string></array>
                </dict>
                <key>ActionBundlePath</key>
                <string>/System/Library/Automator/Run Shell Script.action</string>
                <key>ActionName</key>        <string>Run Shell Script</string>
                <key>BundleIdentifier</key>  <string>com.apple.RunShellScript</string>
                <key>CFBundleVersion</key>   <string>2.0.3</string>
                <key>InputUUID</key>         <string>${UUID1}</string>
                <key>OutputUUID</key>        <string>${UUID2}</string>
                <key>UUID</key>              <string>${UUID3}</string>
                <key>ActionParameters</key>
                <dict>
                    <key>COMMAND_STRING</key> <string>${ESCAPED_SCRIPT}</string>
                    <key>CheckedForUserDefaultShell</key> <true/>
                    <key>inputMethod</key>    <integer>1</integer>
                    <key>shell</key>          <string>/bin/bash</string>
                    <key>source</key>         <string></string>
                </dict>
                <key>isViewVisible</key> <integer>1</integer>
            </dict>
            <key>isViewVisible</key> <integer>1</integer>
        </dict>
    </array>
    <key>connectors</key>
    <dict/>
    <key>workflowMetaData</key>
    <dict>
        <key>inputTypeIdentifier</key>
        <string>com.apple.Automator.fileSystemObject.pdf</string>
        <key>outputTypeIdentifier</key>
        <string>com.apple.Automator.nothing</string>
        <key>presentationMode</key>      <integer>11</integer>
        <key>processesInput</key>        <false/>
        <key>serviceApplicationBundleID</key>
        <string>com.apple.finder</string>
        <key>serviceApplicationPath</key>
        <string>/System/Library/CoreServices/Finder.app</string>
        <key>serviceInputTypeIdentifier</key>
        <string>com.apple.Automator.fileSystemObject.pdf</string>
        <key>serviceOutputTypeIdentifier</key>
        <string>com.apple.Automator.nothing</string>
        <key>serviceProcessesInput</key> <false/>
        <key>systemImageName</key>       <string>NSActionTemplate</string>
        <key>useAutomaticInputType</key> <false/>
        <key>workflowTypeIdentifier</key>
        <string>com.apple.Automator.servicesMenu</string>
    </dict>
</dict>
</plist>
WFLOW

echo ""
echo "Quick Action installed to:"
echo "  $WORKFLOW_DIR"
echo ""
echo "How to use:"
echo "  1. Right-click any PDF in Finder"
echo "  2. Choose Quick Actions → \"Extract PDF Annotations with Pdf-Mithra\""
echo "  3. Annotations are copied to your clipboard as Markdown"
echo "  4. Paste into Obsidian, Notion, Word, etc."
echo ""
echo "To uninstall:  bash $(basename "$0") --uninstall"
