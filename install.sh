#!/bin/sh
# Copyist installer for macOS and Linux.
#
#   curl -fsSL https://raw.githubusercontent.com/azurebao/copyist/main/install.sh | sh
#
# Installs Tesseract (with language packs), a private Python environment for
# Copyist in ~/.copyist, and a `copyist` command. Run it again to update.
set -eu

REPO="${COPYIST_REPO:-https://github.com/azurebao/copyist}"
REF="${COPYIST_REF:-main}"
HOME_DIR="${COPYIST_HOME:-$HOME/.copyist}"
PACKAGE="${COPYIST_PACKAGE:-$REPO/archive/refs/heads/$REF.zip}"

say()  { printf '\033[1m%s\033[0m\n' "$*"; }
note() { printf '  %s\n' "$*"; }
fail() { printf '\033[31m%s\033[0m\n' "$*" >&2; exit 1; }

# Ask a yes/no question on the terminal even when this script arrives through a pipe.
ask() {
  default="$2"
  if (exec </dev/tty >/dev/tty) 2>/dev/null; then
    printf '%s ' "$1" > /dev/tty
    read -r answer < /dev/tty || answer=""
  else
    answer=""
  fi
  [ -z "$answer" ] && answer="$default"
  case "$answer" in [Yy]*) return 0 ;; *) return 1 ;; esac
}

OS="$(uname -s)"
say "Installing Copyist"

# 1. Tesseract ------------------------------------------------------------------
if [ "$OS" = "Darwin" ]; then
  if ! command -v brew >/dev/null 2>&1; then
    for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do [ -x "$b" ] && eval "$("$b" shellenv)"; done
  fi
  if ! command -v brew >/dev/null 2>&1; then
    fail "Copyist uses Homebrew to install Tesseract. Install Homebrew first (https://brew.sh), then run this installer again."
  fi
  if ! command -v tesseract >/dev/null 2>&1; then
    say "Installing Tesseract…"
    brew install tesseract
  else
    note "Tesseract is already installed."
  fi
  if ! brew list tesseract-lang >/dev/null 2>&1 && [ "${COPYIST_ALL_LANGUAGES:-ask}" != "no" ]; then
    if [ "${COPYIST_ALL_LANGUAGES:-ask}" = "yes" ] || ask "Install all ~160 OCR languages (about 690 MB)? Otherwise English only; you can add single languages later in Settings. [Y/n]" y; then
      brew install tesseract-lang
    fi
  fi
  if ! command -v python3 >/dev/null 2>&1 || ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
    say "Installing Python…"
    brew install python
  fi
elif [ "$OS" = "Linux" ]; then
  LANGS="${COPYIST_TESSERACT_LANGS:-eng chi-sim chi-tra jpn kor fra deu spa ita por rus lat nld}"
  SUDO=""; [ "$(id -u)" -ne 0 ] && SUDO="sudo"
  if command -v apt-get >/dev/null 2>&1; then
    say "Installing Tesseract and Python (you may be asked for your password)…"
    pkgs="tesseract-ocr python3 python3-venv python3-pip"
    for l in $LANGS; do pkgs="$pkgs tesseract-ocr-$l"; done
    $SUDO apt-get update -qq
    # shellcheck disable=SC2086
    $SUDO apt-get install -y -qq $pkgs || $SUDO apt-get install -y -qq tesseract-ocr tesseract-ocr-eng python3 python3-venv python3-pip
  elif command -v dnf >/dev/null 2>&1; then
    say "Installing Tesseract and Python (you may be asked for your password)…"
    pkgs="tesseract python3"
    for l in $LANGS; do pkgs="$pkgs tesseract-langpack-$(echo "$l" | tr - _)"; done
    # shellcheck disable=SC2086
    $SUDO dnf install -y $pkgs || $SUDO dnf install -y tesseract python3
  elif command -v pacman >/dev/null 2>&1; then
    say "Installing Tesseract and Python (you may be asked for your password)…"
    pkgs="tesseract python"
    for l in $LANGS; do pkgs="$pkgs tesseract-data-$(echo "$l" | tr - _)"; done
    # shellcheck disable=SC2086
    $SUDO pacman -S --needed --noconfirm $pkgs || $SUDO pacman -S --needed --noconfirm tesseract tesseract-data-eng python
  elif ! command -v tesseract >/dev/null 2>&1; then
    note "Could not find apt, dnf or pacman. Install Tesseract with your package manager, then run this again."
  fi
else
  fail "This installer is for macOS and Linux. On Windows, use install.ps1 (see the README)."
fi

# 2. Python environment ---------------------------------------------------------
PY="$(command -v python3 || true)"
[ -n "$PY" ] || fail "Python 3.10 or newer is needed. Install it, then run this installer again."
"$PY" -c 'import sys; sys.exit(sys.version_info < (3, 10))' || fail "Python 3.10 or newer is needed (found $("$PY" --version))."

say "Installing Copyist into ${HOME_DIR}…"
mkdir -p "$HOME_DIR"
if [ ! -x "$HOME_DIR/venv/bin/python" ]; then
  "$PY" -m venv "$HOME_DIR/venv"
fi
"$HOME_DIR/venv/bin/python" -m pip install --quiet --upgrade pip
"$HOME_DIR/venv/bin/python" -m pip install --quiet --upgrade "$PACKAGE"

# 3. The `copyist` command ------------------------------------------------------
TARGET="$HOME_DIR/venv/bin/copyist"
LINKED=""
for dir in ${COPYIST_BIN_DIR:-"$(brew --prefix 2>/dev/null || true)/bin" "$HOME/.local/bin"}; do
  case "$dir" in /bin) continue ;; esac
  if [ -d "$dir" ] && [ -w "$dir" ]; then
    ln -sf "$TARGET" "$dir/copyist" && LINKED="$dir/copyist" && break
  fi
done
if [ -z "$LINKED" ] && [ -z "${COPYIST_BIN_DIR:-}" ]; then
  mkdir -p "$HOME/.local/bin" && ln -sf "$TARGET" "$HOME/.local/bin/copyist" && LINKED="$HOME/.local/bin/copyist"
fi

if [ "$OS" = "Darwin" ] && [ ! -e "$HOME/Desktop/Copyist.command" ]; then
  if ask "Put a Copyist icon on your Desktop to start it with a double-click? [y/N]" n; then
    printf '#!/bin/sh\n"%s"\n' "$TARGET" > "$HOME/Desktop/Copyist.command"
    chmod +x "$HOME/Desktop/Copyist.command"
    note "Created Copyist.command on your Desktop."
  fi
fi

echo
"$TARGET" doctor || true
echo
say "Done."
case ":$PATH:" in
  *":$(dirname "$LINKED"):"*) note "Start Copyist by typing:  copyist" ;;
  *) note "Start Copyist by typing:  $TARGET"
     note "(or add $(dirname "$LINKED") to your PATH to type just: copyist)" ;;
esac
note "It opens in your web browser. Keep the terminal window open while you work."
