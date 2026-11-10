#!/usr/bin/env bash
# ==============================================================================
# Multi-Writer Automated One-Line Installer (macOS & Linux)
# Usage:
#   curl -sSL https://yonatan-ariel-wolberg.github.io/Multi-Writer/install.sh | bash
# ==============================================================================
set -e

RED='\033[0;31m'
GREEN='\033[0;32m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color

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

echo -e "Detected OS: ${GREEN}${OS}${NC} (${ARCH})"

if [ "$OS" = "Darwin" ]; then
    echo -e "Preparing installation for ${CYAN}macOS${NC}..."
    DEST_DIR="$HOME/Applications/Multi-Writer"
    mkdir -p "$DEST_DIR"

    RELEASE_URL="https://github.com/${REPO}/releases/latest/download/Multi-Writer-macOS.zip"
    TMP_ZIP="/tmp/Multi-Writer-macOS.zip"

    echo "Downloading Multi-Writer for macOS..."
    if curl -fL --progress-bar "$RELEASE_URL" -o "$TMP_ZIP"; then
        echo "Extracting Multi-Writer.app..."
        unzip -q -o "$TMP_ZIP" -d "$HOME/Applications"
        rm -f "$TMP_ZIP"
        echo -e "${GREEN}✓ Successfully installed Multi-Writer to ~/Applications/Multi-Writer.app${NC}"
    else
        echo -e "${RED}Online release asset not yet available or network unreachable.${NC}"
        echo "Cloning repository and configuring isolated virtual environment..."
        if [ ! -d "$DEST_DIR/.git" ]; then
            git clone "https://github.com/${REPO}.git" "$DEST_DIR"
        else
            (cd "$DEST_DIR" && git pull)
        fi
        python3 -m venv "$DEST_DIR/.venv"
        "$DEST_DIR/.venv/bin/pip" install --upgrade pip
        "$DEST_DIR/.venv/bin/pip" install -r "$DEST_DIR/requirements.txt"
        
        # Create launcher script in ~/Applications or ~/bin
        cat << 'EOF' > "$DEST_DIR/launch.sh"
#!/usr/bin/env bash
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

    RELEASE_URL="https://github.com/${REPO}/releases/latest/download/Multi-Writer-Linux.tar.gz"
    TMP_TAR="/tmp/Multi-Writer-Linux.tar.gz"

    echo "Downloading Multi-Writer for Linux..."
    if curl -fL --progress-bar "$RELEASE_URL" -o "$TMP_TAR"; then
        echo "Extracting application files..."
        tar -xzf "$TMP_TAR" -C "$INSTALL_DIR" --strip-components=1 2>/dev/null || tar -xzf "$TMP_TAR" -C "$INSTALL_DIR"
        rm -f "$TMP_TAR"
        ln -sf "$INSTALL_DIR/Multi-Writer" "$BIN_DIR/multi-writer" || true
        chmod +x "$INSTALL_DIR/Multi-Writer" 2>/dev/null || true
    else
        echo -e "${RED}Online binary package not yet available or network unreachable.${NC}"
        echo "Configuring source workspace in isolated virtual environment..."
        if [ ! -d "$INSTALL_DIR/.git" ]; then
            git clone "https://github.com/${REPO}.git" "$INSTALL_DIR"
        else
            (cd "$INSTALL_DIR" && git pull)
        fi
        python3 -m venv "$INSTALL_DIR/.venv"
        "$INSTALL_DIR/.venv/bin/pip" install --upgrade pip
        "$INSTALL_DIR/.venv/bin/pip" install -r "$INSTALL_DIR/requirements.txt"
    fi

    # Create robust wrapper in BIN_DIR
    cat << 'EOF' > "$BIN_DIR/multi-writer"
#!/usr/bin/env bash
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

    # Also place on ~/Desktop if directory exists
    if [ -d "$HOME/Desktop" ]; then
        cp "$DESKTOP_DIR/multi-writer.desktop" "$HOME/Desktop/"
        chmod +x "$HOME/Desktop/multi-writer.desktop"
    fi

    echo -e "${GREEN}✓ Multi-Writer has been successfully installed on your system!${NC}"
    echo -e "You can launch it from your Applications menu or run: ${CYAN}$BIN_DIR/multi-writer${NC}\n"

else
    echo -e "${RED}Unsupported OS: $OS. Please visit https://yonatan-ariel-wolberg.github.io/Multi-Writer/ to download for Windows.${NC}"
    exit 1
fi

echo -e "${GREEN}Multi-Writer is 100% offline and ready to use!${NC}"
