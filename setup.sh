#!/bin/sh
# Start the context management setup on Linux: find Python 3.12 or newer, then run scripts/install/setup.py with it.
# Usage: sh setup.sh [--detect | --answers <file> [--apply]]
# Without Python 3.12 or newer it names the package command that installs Python and, in a console, offers to run it.
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd) || exit 1
setup="$here/scripts/install/setup.py"

find_python() {
    for candidate in python3.14 python3.13 python3.12 python3; do
        if command -v "$candidate" >/dev/null 2>&1 &&
            "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' 2>/dev/null; then
            command -v "$candidate"
            return 0
        fi
    done
    return 1
}

python=$(find_python)
if [ -z "$python" ]; then
    for argument in "$@"; do
        case "$argument" in --detect|--maintain) echo "Inspection needs an existing Python 3.12 or newer." >&2; exit 2 ;; esac
    done
    install=""
    if command -v apt-get >/dev/null 2>&1; then install="apt-get install -y python3"
    elif command -v dnf >/dev/null 2>&1; then install="dnf install -y python3"
    elif command -v zypper >/dev/null 2>&1; then install="zypper --non-interactive install python3"
    elif command -v apk >/dev/null 2>&1; then install="apk add python3"
    elif command -v pacman >/dev/null 2>&1; then install="pacman -S --noconfirm python"
    fi
    echo "Setup needs Python 3.12 or newer, and none was found."
    if [ -n "$install" ] && [ "$(id -u)" -ne 0 ]; then
        # The package manager needs root: sudo must exist and accept this account; a password prompt is fine in a console.
        if ! command -v sudo >/dev/null 2>&1; then
            echo "Installing it needs root, and sudo is missing: as root, run $install, then run this again."
            install=""
        elif ! why=$(sudo -n true 2>&1); then
            case "$why" in
                *assword*) install="sudo $install" ;;
                *) echo "sudo refuses this account ($why): ask an administrator to run $install, then run this again."
                   install="" ;;
            esac
        else
            install="sudo $install"
        fi
    fi
    if [ -n "$install" ] && [ -t 0 ] && [ -t 1 ]; then
        printf 'Install it now with: %s ? [Y/n] > ' "$install"
        read -r reply
        case "$reply" in
            "" | y | Y | yes | Yes) $install || exit 1 ;;
            *) echo "Nothing was changed."; exit 2 ;;
        esac
        python=$(find_python)
        [ -z "$python" ] && echo "The package manager's Python is older than 3.12; install a newer one, then run this again."
    elif [ -n "$install" ]; then
        echo "Install it with: $install, then run this again."
    fi
    [ -z "$python" ] && exit 2
fi
exec "$python" -X utf8 -I -B "$setup" "$@"
