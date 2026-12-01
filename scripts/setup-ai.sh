#!/usr/bin/env bash
set -euo pipefail

# setup-ai.sh — Enable AI deployment configuration in .env
#
# Usage: setup-ai.sh [MODEL]
#
# Ensures the Ollama deployment settings are present and uncommented in
# .env. When MODEL is supplied it becomes the configured model, overriding
# any value already present — this is how `make enable-ai MODEL=...`
# selects a specific model. It does not affect the institutional
# AI_REVIEW_ENABLED setting — that is managed through the admin UI.
#
# Idempotent: safe to run at any time.

MODEL="${1:-}"

if [ ! -f .env ]; then
  echo "Error: .env not found. Run make install first."
  exit 1
fi

_changed=false

# _set_env <key> <value>
#   Set a key only when it is not already configured. Existing
#   administrator configuration is preserved.
_set_env() {
  local key="$1"
  local value="$2"
  if grep -q "^${key}=" .env 2>/dev/null; then
    return
  fi
  if grep -q "^# ${key}=" .env 2>/dev/null; then
    sed -i.bak "s|^# ${key}=.*|${key}=${value}|" .env
  else
    echo "${key}=${value}" >> .env
  fi
  _changed=true
}

# _force_env <key> <value>
#   Set a key unconditionally. Used only for values the caller has
#   explicitly asked for, where they are authoritative.
_force_env() {
  local key="$1"
  local value="$2"
  if grep -qx "${key}=${value}" .env 2>/dev/null; then
    return
  fi
  if grep -q "^${key}=" .env 2>/dev/null; then
    sed -i.bak "s|^${key}=.*|${key}=${value}|" .env
  elif grep -q "^# ${key}=" .env 2>/dev/null; then
    sed -i.bak "s|^# ${key}=.*|${key}=${value}|" .env
  else
    echo "${key}=${value}" >> .env
  fi
  _changed=true
}

if [ -n "$MODEL" ]; then
  _force_env "OLLAMA_MODEL" "$MODEL"
fi

_set_env "OLLAMA_BASE_URL" "http://ollama:11434"
_set_env "OLLAMA_MODEL" "llama3.2"
_set_env "OLLAMA_TIMEOUT_SECONDS" "120"
_set_env "OLLAMA_NUM_THREADS" "4"
_set_env "OLLAMA_KEEP_ALIVE" "5m"

rm -f .env.bak

if [ "$_changed" = true ]; then
  echo "AI deployment configuration enabled in .env"
else
  echo "AI deployment configuration already present in .env"
fi

echo "Model: $(grep '^OLLAMA_MODEL=' .env | cut -d= -f2-)"
