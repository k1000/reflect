#!/usr/bin/env bash
set -euo pipefail

PLUGIN_NAME="reflect"
PLUGIN_DIR="$(cd "$(dirname "$0")" && pwd)"
CLAUDE_PLUGINS_DIR="$HOME/.claude/plugins/local"

echo "Installing $PLUGIN_NAME plugin..."
echo ""

# 0. Check dependencies
if ! command -v claude &> /dev/null; then
    echo "⚠️  Comparison 'claude' CLI not found."
    echo "   Please install it first: npm install -g @anthropic-ai/claude-code"
    echo "   (or ensure it is in your PATH)"
    echo ""
    read -p "Continue anyway? (y/N) " -n 1 -r
    echo ""
    if [[ ! $REPLY =~ ^[Yy]$ ]]; then
        exit 1
    fi
fi

# 1. Create local plugins directory
mkdir -p "$CLAUDE_PLUGINS_DIR"

# 2. Symlink plugin to Claude's local plugins
if [ -L "$CLAUDE_PLUGINS_DIR/$PLUGIN_NAME" ]; then
    echo "Updating existing symlink..."
    rm "$CLAUDE_PLUGINS_DIR/$PLUGIN_NAME"
fi
ln -sfn "$PLUGIN_DIR" "$CLAUDE_PLUGINS_DIR/$PLUGIN_NAME"
echo "✓ Plugin linked to $CLAUDE_PLUGINS_DIR/$PLUGIN_NAME"

# 3. Make scripts executable
chmod +x "$PLUGIN_DIR/scripts/reflection.py"
chmod +x "$PLUGIN_DIR/hooks/session-end.sh"
echo "✓ Scripts made executable"

# 4. Initialize database
python3 "$PLUGIN_DIR/scripts/reflection.py" install
echo ""

# 5. Print next steps
echo "════════════════════════════════════════════════════════════════"
echo ""
echo "  Installation complete!"
echo ""
echo "  Next steps:"
echo ""
echo "  1. Add to ~/.claude/settings.json:"
echo ""
echo '     "enabledPlugins": {'
echo '       "reflect@local": true'
echo '     }'
echo ""
echo "  2. Restart Claude Code"
echo ""
echo "  3. (Optional) Start the web UI:"
echo "     python3 $PLUGIN_DIR/scripts/reflection.py serve"
echo ""
echo "  Web UI will be available at: http://localhost:9823"
echo ""
echo "════════════════════════════════════════════════════════════════"
