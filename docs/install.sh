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
        echo "Cloning and configuring Python launcher..."
        git clone "https://github.com/${REPO}.git" "$DEST_DIR"
        pip3 install -r "$DEST_DIR/requirements.txt" || true
        echo -e "${GREEN}✓ Ready! Run using: python3 $DEST_DIR/run.py${NC}"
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
        echo "Configuring source workspace..."
        git clone "https://github.com/${REPO}.git" "$INSTALL_DIR" || (cd "$INSTALL_DIR" && git pull)
        pip3 install -r "$INSTALL_DIR/requirements.txt" || true
    fi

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
Exec=$INSTALL_DIR/Multi-Writer %F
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
    echo -e "You can launch it from your Applications menu or run: ${CYAN}multi-writer${NC}\n"

else
    echo -e "${RED}Unsupported OS: $OS. Please visit https://yonatan-ariel-wolberg.github.io/Multi-Writer/ to download for Windows.${NC}"
    exit 1
fi

echo -e "${GREEN}Multi-Writer is 100% offline and ready to use!${NC}"
