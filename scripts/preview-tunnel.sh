#!/bin/sh
# Source a trusted private connection file in your shell before invoking this.
set -eu
: "${DEPLOY_HOST:?Set the private static server IP}"
: "${DEPLOY_USER:?Set the SSH account}"
: "${DEPLOY_KEY:?Set the existing private SSH key path}"
: "${DEPLOY_KNOWN_HOSTS:?Set the verified known-hosts file path}"
exec ssh -F /dev/null -N -T -i "$DEPLOY_KEY" \
  -o IdentitiesOnly=yes -o ForwardAgent=no -o BatchMode=yes \
  -o StrictHostKeyChecking=yes -o UserKnownHostsFile="$DEPLOY_KNOWN_HOSTS" \
  -o ExitOnForwardFailure=yes -o ConnectTimeout=15 \
  -L "127.0.0.1:${LOCAL_PORT:-8091}:127.0.0.1:8091" \
  "$DEPLOY_USER@$DEPLOY_HOST"
