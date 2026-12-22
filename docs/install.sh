#!/usr/bin/env bash
# ==============================================================================
# Multi-Writer Automated One-Line Installer (macOS & Linux)
# Usage:
#   curl -fsSL https://yonatan-ariel-wolberg.github.io/Multi-Writer/install.sh | bash
# ==============================================================================
set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
YELLOW='\033[0;33m'
NC='\033[0m' # No Color

TMP_DIR="$(mktemp -d)"
cleanup() {
    rm -rf "$TMP_DIR"
}
trap cleanup EXIT

verify_checksum() {
    local file_path="$1"
    local artifact_name="$2"
    local sums_url="$3"
    local sums_file="$TMP_DIR/SHA256SUMS.txt"

    if curl -fsSL "$sums_url" -o "$sums_file" 2>/dev/null; then
        local expected
        expected="$(grep -E "[[:space:]]${artifact_name}$" "$sums_file" | awk '{print $1}' | head -n 1 || true)"
        if [ -n "$expected" ]; then
            local actual=""
            if command -v sha256sum >/dev/null 2>&1; then
                actual="$(sha256sum "$file_path" | awk '{print $1}')"
            elif command -v shasum >/dev/null 2>&1; then
                actual="$(shasum -a 256 "$file_path" | awk '{print $1}')"
            fi
            if [ -n "$actual" ]; then
                if [ "$actual" != "$expected" ]; then
                    echo -e "${RED}ERROR: SHA-256 mismatch for ${artifact_name}!${NC}" >&2
                    echo "Expected: $expected" >&2
                    echo "Actual:   $actual" >&2
                    exit 1
                fi
                echo -e "${GREEN}✓ SHA-256 verified (${artifact_name})${NC}"
            fi
        fi
    else
        echo -e "${YELLOW}Notice: SHA256SUMS.txt not yet published for this release; skipping checksum verification.${NC}"
    fi
}

echo -e "${CYAN}"
echo "  __  __       _ _   _      __          __    _ _             "
echo " |  \/  |     | | | (_)     \ \        / /   (_) |            "
echo " | \  / |_   _| | |_ _ ____  \ \  /\  / / __  _| |_ ___ _ __  "
echo " | |\/| | | | | | __| |____|  \ \/  \/ / '__| | | __/ _ \ '__| "
echo " | |  | | |_| | | |_| |        \  /\  /| |    | | ||  __/ |    "
echo " |_|  |_|\__,_|_|\__|_|         \/  \/ |_|    |_|\__\___|_|    "
echo -e "${NC}"
echo -e "${BLUE}=== Multi-Writer Automated Installer ===${NC}\n"

OS="$(uname -s)"
ARCH="$(uname -m)"
REPO="Yonatan-Ariel-Wolberg/Multi-Writer"
SUMS_URL="https://github.com/${REPO}/releases/latest/download/SHA256SUMS.txt"

echo -e "Detected OS: ${GREEN}${OS}${NC} (${ARCH})"

if [ "$OS" = "Darwin" ]; then
    echo -e "Preparing installation for ${CYAN}macOS${NC}..."
    DEST_DIR="$HOME/Applications/Multi-Writer"
    mkdir -p "$HOME/Applications" "$DEST_DIR"

    ARTIFACT="Multi-Writer-macOS.zip"
    RELEASE_URL="https://github.com/${REPO}/releases/latest/download/${ARTIFACT}"
    TMP_ZIP="$TMP_DIR/${ARTIFACT}"

    echo "Downloading Multi-Writer for macOS..."
    if curl -fsSL --progress-bar "$RELEASE_URL" -o "$TMP_ZIP"; then
        verify_checksum "$TMP_ZIP" "$ARTIFACT" "$SUMS_URL"
        echo "Extracting Multi-Writer.app..."
        unzip -q -o "$TMP_ZIP" -d "$HOME/Applications"
        echo -e "${GREEN}✓ Successfully installed Multi-Writer to ~/Applications/Multi-Writer.app${NC}"
    else
        echo -e "${YELLOW}Online release asset not yet available or network unreachable.${NC}"
        echo "Cloning repository and configuring PEP 668 isolated virtual environment..."
        if [ ! -d "$DEST_DIR/.git" ]; then
            git clone "https://github.com/${REPO}.git" "$DEST_DIR"
        else
            (cd "$DEST_DIR" && git pull --ff-only)
        fi
        python3 -m venv "$DEST_DIR/.venv"
        "$DEST_DIR/.venv/bin/pip" install --upgrade pip
        "$DEST_DIR/.venv/bin/pip" install -r "$DEST_DIR/requirements.txt"
        "$DEST_DIR/.venv/bin/pip" install -e "$DEST_DIR"

        cat << 'EOF' > "$DEST_DIR/launch.sh"
#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$DIR/.venv/bin/python" "$DIR/run.py" "$@"
EOF
        chmod +x "$DEST_DIR/launch.sh"
        echo -e "${GREEN}✓ Ready! Launch using: $DEST_DIR/launch.sh${NC}"
    fi

elif [ "$OS" = "Linux" ]; then
    echo -e "Preparing installation for ${CYAN}Linux / Unix${NC}..."
    INSTALL_DIR="$HOME/.local/share/multi-writer"
    BIN_DIR="$HOME/.local/bin"
    mkdir -p "$INSTALL_DIR" "$BIN_DIR"

    ARTIFACT="Multi-Writer-Linux.tar.gz"
    RELEASE_URL="https://github.com/${REPO}/releases/latest/download/${ARTIFACT}"
    TMP_TAR="$TMP_DIR/${ARTIFACT}"

    echo "Downloading Multi-Writer for Linux..."
    if curl -fsSL --progress-bar "$RELEASE_URL" -o "$TMP_TAR"; then
        verify_checksum "$TMP_TAR" "$ARTIFACT" "$SUMS_URL"
        echo "Extracting application files..."
        tar -xzf "$TMP_TAR" -C "$INSTALL_DIR" --strip-components=1 2>/dev/null || tar -xzf "$TMP_TAR" -C "$INSTALL_DIR"
        chmod +x "$INSTALL_DIR/Multi-Writer" 2>/dev/null || true
    else
        echo -e "${YELLOW}Online binary package not yet available or network unreachable.${NC}"
        echo "Configuring source workspace in PEP 668 isolated virtual environment..."
        if [ ! -d "$INSTALL_DIR/.git" ]; then
            git clone "https://github.com/${REPO}.git" "$INSTALL_DIR"
        else
            (cd "$INSTALL_DIR" && git pull --ff-only)
        fi
        python3 -m venv "$INSTALL_DIR/.venv"
        "$INSTALL_DIR/.venv/bin/pip" install --upgrade pip
        "$INSTALL_DIR/.venv/bin/pip" install -r "$INSTALL_DIR/requirements.txt"
        "$INSTALL_DIR/.venv/bin/pip" install -e "$INSTALL_DIR"
    fi

    # Ensure icon.png exists at expected top-level path
    if [ ! -f "$INSTALL_DIR/icon.png" ]; then
        for candidate in \
            "$INSTALL_DIR/multi_writer/ui/assets/icon.png" \
            "$INSTALL_DIR/_internal/icon.png" \
            "$INSTALL_DIR/_internal/multi_writer/ui/assets/icon.png"; do
            if [ -f "$candidate" ]; then
                cp "$candidate" "$INSTALL_DIR/icon.png"
                break
            fi
        done
    fi

    # Create robust launcher wrapper in BIN_DIR
    cat << 'EOF' > "$BIN_DIR/multi-writer"
#!/usr/bin/env bash
set -euo pipefail
APP_DIR="$HOME/.local/share/multi-writer"
if [ -f "$APP_DIR/Multi-Writer" ] && [ -x "$APP_DIR/Multi-Writer" ]; then
    exec "$APP_DIR/Multi-Writer" "$@"
elif [ -f "$APP_DIR/.venv/bin/python" ]; then
    exec "$APP_DIR/.venv/bin/python" "$APP_DIR/run.py" "$@"
else
    exec python3 "$APP_DIR/run.py" "$@"
fi
EOF
    chmod +x "$BIN_DIR/multi-writer"

    # Create Desktop Entry
    DESKTOP_DIR="$HOME/.local/share/applications"
    mkdir -p "$DESKTOP_DIR"
    ICON_PATH="$INSTALL_DIR/icon.png"

    cat <<EOF > "$DESKTOP_DIR/multi-writer.desktop"
[Desktop Entry]
Version=1.0
Type=Application
Name=Multi-Writer
GenericName=Writing Studio
Comment=Offline Academic & Creative Writing Studio
Exec=$BIN_DIR/multi-writer %F
Icon=$ICON_PATH
Terminal=false
Categories=Office;WordProcessor;TextEditor;
StartupWMClass=Multi-Writer
EOF
    chmod +x "$DESKTOP_DIR/multi-writer.desktop"

    if [ -d "$HOME/Desktop" ]; then
        cp "$DESKTOP_DIR/multi-writer.desktop" "$HOME/Desktop/"
        chmod +x "$HOME/Desktop/multi-writer.desktop"
    fi

    echo -e "${GREEN}✓ Multi-Writer has been successfully installed on your system!${NC}"
    echo -e "You can launch it from your Applications menu or run: ${CYAN}$BIN_DIR/multi-writer${NC}\n"

else
    echo -e "${RED}Unsupported OS: $OS. Please visit https://yonatan-ariel-wolberg.github.io/Multi-Writer/ for supported platforms.${NC}" >&2
    exit 1
fi

echo -e "${GREEN}Multi-Writer is 100% offline and ready to use!${NC}"
