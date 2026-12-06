#!/usr/bin/env zsh
set -euo pipefail

APP_DIR="${0:A:h}"
APP_NAME="EZ ComfyUI Showcase"
LABEL="${EZ_COMFYUI_SERVICE_LABEL:-com.ez-comfyui-showcase}"
WORKER_LABEL="${EZ_CLOUD_WORKER_SERVICE_LABEL:-$LABEL.cloud-worker}"
PORT="${EZ_COMFYUI_PORT:-18000}"
PYTHON_BIN="${EZ_COMFYUI_PYTHON:-$APP_DIR/.venv/bin/python}"
PLIST_DIR="$HOME/Library/LaunchAgents"
PLIST_PATH="$PLIST_DIR/$LABEL.plist"
WORKER_PLIST_PATH="$PLIST_DIR/$WORKER_LABEL.plist"
LOG_PATH="${EZ_COMFYUI_LOG:-/private/tmp/ez_comfyui_showcase.launchd.log}"
ERR_LOG_PATH="${EZ_COMFYUI_ERR_LOG:-/private/tmp/ez_comfyui_showcase.launchd.err.log}"
WORKER_LOG_PATH="${EZ_CLOUD_WORKER_LOG:-/private/tmp/ez_comfyui_cloud_worker.launchd.log}"
WORKER_ERR_LOG_PATH="${EZ_CLOUD_WORKER_ERR_LOG:-/private/tmp/ez_comfyui_cloud_worker.launchd.err.log}"
PROVIDER_SECRET_FILE="${EZ_PROVIDER_SECRET_FILE:-$HOME/.config/ez-comfyui-showcase/provider-secret}"
# Preserve APNs settings already persisted in the LaunchAgent when a restart is
# invoked from a shell that does not carry the optional EZ_APNS_* variables.
# Without this, a plain `./quick-start.sh restart` silently blanks Key ID/Team
# ID and leaves every notification pending in the durable outbox.
APNS_KEY_FILE="${EZ_APNS_KEY_FILE:-}"
APNS_KEY_ID="${EZ_APNS_KEY_ID:-}"
APNS_TEAM_ID="${EZ_APNS_TEAM_ID:-}"
APNS_BUNDLE_ID="${EZ_APNS_BUNDLE_ID:-}"

read_existing_plist_value() {
  local key="$1"
  [[ -f "$PLIST_PATH" ]] || return 0
  /usr/bin/plutil -extract "EnvironmentVariables.$key" raw -o - "$PLIST_PATH" 2>/dev/null || true
}

if [[ -f "$PLIST_PATH" ]]; then
  [[ -n "$APNS_KEY_FILE" ]] || APNS_KEY_FILE="$(read_existing_plist_value EZ_APNS_KEY_FILE)"
  [[ -n "$APNS_KEY_ID" ]] || APNS_KEY_ID="$(read_existing_plist_value EZ_APNS_KEY_ID)"
  [[ -n "$APNS_TEAM_ID" ]] || APNS_TEAM_ID="$(read_existing_plist_value EZ_APNS_TEAM_ID)"
  [[ -n "$APNS_BUNDLE_ID" ]] || APNS_BUNDLE_ID="$(read_existing_plist_value EZ_APNS_BUNDLE_ID)"
fi

APNS_KEY_FILE="${APNS_KEY_FILE:-$HOME/.config/ez-comfyui-showcase/apns-auth-key.p8}"
APNS_KEY_ID="${APNS_KEY_ID:-}"
APNS_TEAM_ID="${APNS_TEAM_ID:-}"
APNS_BUNDLE_ID="${APNS_BUNDLE_ID:-cn.imdjj.ezcomfyui.companion}"
DOMAIN="gui/$(id -u)"
ACTION="${1:-start}"

validate_apns_config() {
  if [[ -f "$APNS_KEY_FILE" && ( -z "$APNS_KEY_ID" || -z "$APNS_TEAM_ID" ) ]]; then
    echo "APNs private key exists, but EZ_APNS_KEY_ID or EZ_APNS_TEAM_ID is missing." >&2
    echo "Refusing to start with push delivery silently disabled." >&2
    return 1
  fi
}

if [[ ! -x "$PYTHON_BIN" ]]; then
  PYTHON_BIN="$(command -v python3 || true)"
fi

if [[ -z "${PYTHON_BIN:-}" || ! -x "$PYTHON_BIN" ]]; then
  echo "No Python runtime found. Expected .venv/bin/python or python3 in PATH." >&2
  exit 1
fi

write_plist() {
  mkdir -p "$PLIST_DIR"
  /usr/bin/python3 - "$PLIST_PATH" "$LABEL" "$APP_DIR" "$PYTHON_BIN" "$PORT" "$LOG_PATH" "$ERR_LOG_PATH" "$PROVIDER_SECRET_FILE" "$APNS_KEY_FILE" "$APNS_KEY_ID" "$APNS_TEAM_ID" "$APNS_BUNDLE_ID" <<'PY'
import plistlib
import sys

plist_path, label, app_dir, python_bin, port, log_path, err_log_path, provider_secret_file, apns_key_file, apns_key_id, apns_team_id, apns_bundle_id = sys.argv[1:]
payload = {
    "Label": label,
    "WorkingDirectory": app_dir,
    "ProgramArguments": [python_bin, f"{app_dir}/app.py"],
    # Keep the master key out of the plist. The app reads this local file only
    # when it needs to encrypt/decrypt provider credentials.
    "EnvironmentVariables": {
        "EZ_COMFYUI_PORT": str(port),
        "EZ_PROVIDER_SECRET_FILE": provider_secret_file,
        "EZ_APNS_KEY_FILE": apns_key_file,
        "EZ_APNS_KEY_ID": apns_key_id,
        "EZ_APNS_TEAM_ID": apns_team_id,
        "EZ_APNS_BUNDLE_ID": apns_bundle_id,
    },
    "RunAtLoad": True,
    "KeepAlive": True,
    "StandardOutPath": log_path,
    "StandardErrorPath": err_log_path,
}
with open(plist_path, "wb") as fh:
    plistlib.dump(payload, fh)
PY
}

write_worker_plist() {
  mkdir -p "$PLIST_DIR"
  /usr/bin/python3 - "$WORKER_PLIST_PATH" "$WORKER_LABEL" "$APP_DIR" "$PYTHON_BIN" "$WORKER_LOG_PATH" "$WORKER_ERR_LOG_PATH" "$PROVIDER_SECRET_FILE" <<'PY'
import plistlib
import sys

plist_path, label, app_dir, python_bin, log_path, err_log_path, provider_secret_file = sys.argv[1:]
payload = {
    "Label": label,
    "WorkingDirectory": app_dir,
    "ProgramArguments": [python_bin, f"{app_dir}/scripts/cloud_worker.py"],
    "EnvironmentVariables": {"EZ_PROVIDER_SECRET_FILE": provider_secret_file},
    "RunAtLoad": True,
    "KeepAlive": True,
    "StandardOutPath": log_path,
    "StandardErrorPath": err_log_path,
}
with open(plist_path, "wb") as fh:
    plistlib.dump(payload, fh)
PY
}

is_loaded() {
  launchctl print "$DOMAIN/$LABEL" >/dev/null 2>&1
}

is_worker_loaded() {
  launchctl print "$DOMAIN/$WORKER_LABEL" >/dev/null 2>&1
}

register_service() {
  if is_loaded; then
    launchctl bootout "$DOMAIN/$LABEL"
    for _attempt in {1..50}; do
      if ! is_loaded; then
        break
      fi
      sleep 0.1
    done
    if is_loaded; then
      echo "Timed out waiting for $LABEL to unload." >&2
      return 1
    fi
  fi
  launchctl bootstrap "$DOMAIN" "$PLIST_PATH"
}

register_worker() {
  if is_worker_loaded; then
    launchctl bootout "$DOMAIN/$WORKER_LABEL"
    for _attempt in {1..50}; do
      if ! is_worker_loaded; then break; fi
      sleep 0.1
    done
    if is_worker_loaded; then
      echo "Timed out waiting for $WORKER_LABEL to unload." >&2
      return 1
    fi
  fi
  launchctl bootstrap "$DOMAIN" "$WORKER_PLIST_PATH"
}

start_service() {
  validate_apns_config
  write_plist
  write_worker_plist
  register_service
  register_worker
  echo "$APP_NAME is running at http://127.0.0.1:$PORT/"
  echo "Service: $LABEL"
}

stop_service() {
  if is_worker_loaded; then
    launchctl bootout "$DOMAIN/$WORKER_LABEL" || return 1
  fi
  if is_loaded; then
    if launchctl bootout "$DOMAIN/$LABEL"; then
      echo "$APP_NAME stopped."
    else
      echo "Failed to stop $APP_NAME." >&2
      return 1
    fi
  else
    echo "$APP_NAME is not loaded."
  fi
}

restart_service() {
  validate_apns_config
  write_plist
  write_worker_plist
  register_service
  register_worker
  echo "$APP_NAME restarted at http://127.0.0.1:$PORT/"
  echo "Service: $LABEL"
}

status_service() {
  if is_loaded; then
    launchctl print "$DOMAIN/$LABEL" | /usr/bin/awk '
      /state =|pid =|path =|EZ_COMFYUI_PORT/ { print }
    '
    echo "URL: http://127.0.0.1:$PORT/"
    if is_worker_loaded; then
      echo "Cloud worker: $WORKER_LABEL"
      launchctl print "$DOMAIN/$WORKER_LABEL" | /usr/bin/awk '/state =|pid =|path =/ { print }'
    else
      echo "Cloud worker is not loaded."
    fi
  else
    echo "$APP_NAME is not loaded."
    exit 1
  fi
}

logs_service() {
  echo "== stdout: $LOG_PATH =="
  [[ -f "$LOG_PATH" ]] && tail -n 80 "$LOG_PATH" || echo "No stdout log yet."
  echo
  echo "== stderr: $ERR_LOG_PATH =="
  [[ -f "$ERR_LOG_PATH" ]] && tail -n 80 "$ERR_LOG_PATH" || echo "No stderr log yet."
  echo
  echo "== cloud worker stdout: $WORKER_LOG_PATH =="
  [[ -f "$WORKER_LOG_PATH" ]] && tail -n 80 "$WORKER_LOG_PATH" || echo "No worker stdout log yet."
  echo
  echo "== cloud worker stderr: $WORKER_ERR_LOG_PATH =="
  [[ -f "$WORKER_ERR_LOG_PATH" ]] && tail -n 80 "$WORKER_ERR_LOG_PATH" || echo "No worker stderr log yet."
}

case "$ACTION" in
  start)
    start_service
    ;;
  stop)
    stop_service
    ;;
  restart)
    restart_service
    ;;
  status)
    status_service
    ;;
  logs)
    logs_service
    ;;
  *)
    echo "Usage: ./quick-start.sh [start|stop|restart|status|logs]" >&2
    exit 2
    ;;
esac
