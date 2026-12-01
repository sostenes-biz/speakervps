#!/usr/bin/env bash
# speakervps installer
#
#   git clone https://github.com/sostenes-biz/speakervps.git
#   cd speakervps && ./install.sh
#
# Asks for the domain, the install directory and the admin user name, picks the
# reverse proxy (bundled Caddy, or an existing Traefik on the host), starts the
# service and prints the first-login credentials.
#
# Non-interactive: ./install.sh --domain stt.example.com --dir /opt/speakervps \
#                    --admin admin --proxy caddy --yes

set -euo pipefail

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DOMAIN="" INSTALL_DIR="" ADMIN_USER="" PROXY="" TRAEFIK_NETWORK="" TRAEFIK_CERTRESOLVER="" ASSUME_YES=0

bold() { printf '\033[1m%s\033[0m\n' "$*"; }
info() { printf '  %s\n' "$*"; }
warn() { printf '\033[33m! %s\033[0m\n' "$*" >&2; }
die() { printf '\033[31mx %s\033[0m\n' "$*" >&2; exit 1; }

usage() {
  sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//'
  cat <<'EOF'

Options:
  --domain NAME          public domain (DNS must point to this server)
  --dir PATH             install directory (default: this directory)
  --admin NAME           console admin user name (default: admin)
  --proxy caddy|traefik  reverse proxy (default: auto-detect)
  --traefik-network NAME Docker network shared with Traefik (traefik mode)
  --certresolver NAME    Traefik certificate resolver (traefik mode)
  -y, --yes              do not ask for confirmation
  -h, --help             show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --domain) DOMAIN="${2:-}"; shift 2 ;;
    --dir) INSTALL_DIR="${2:-}"; shift 2 ;;
    --admin) ADMIN_USER="${2:-}"; shift 2 ;;
    --proxy) PROXY="${2:-}"; shift 2 ;;
    --traefik-network) TRAEFIK_NETWORK="${2:-}"; shift 2 ;;
    --certresolver) TRAEFIK_CERTRESOLVER="${2:-}"; shift 2 ;;
    -y|--yes) ASSUME_YES=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown option: $1 (see --help)" ;;
  esac
done

INTERACTIVE=0
[[ -t 0 && $ASSUME_YES -eq 0 ]] && INTERACTIVE=1

ask() {  # ask VAR "question" "default"
  local __var=$1 __q=$2 __def=${3:-} __ans
  if [[ -n "${!__var}" ]]; then return; fi
  if [[ $INTERACTIVE -eq 0 ]]; then
    [[ -n "$__def" ]] || die "missing value for ${__var} (use the matching --option)"
    printf -v "$__var" '%s' "$__def"; return
  fi
  read -r -p "$__q${__def:+ [$__def]}: " __ans
  printf -v "$__var" '%s' "${__ans:-$__def}"
}

confirm() {
  [[ $INTERACTIVE -eq 0 ]] && return 0
  local ans; read -r -p "$1 [S/n]: " ans
  [[ -z "$ans" || "$ans" =~ ^[sSyY] ]]
}

set_env() {  # set_env KEY VALUE  (values written by this script never contain newlines)
  local key=$1 value=$2 file="$INSTALL_DIR/.env"
  if grep -q "^${key}=" "$file"; then
    local escaped; escaped=$(printf '%s' "$value" | sed 's/[&|\\]/\\&/g')
    sed -i "s|^${key}=.*|${key}=${escaped}|" "$file"
  else
    printf '%s=%s\n' "$key" "$value" >> "$file"
  fi
}

random_password() { openssl rand -base64 48 | LC_ALL=C tr -dc 'A-Za-z0-9' | cut -c1-20; }  # cut reads all input: no SIGPIPE under pipefail

# --- 1. prerequisites --------------------------------------------------------------
bold "speakervps · instalação"
command -v docker >/dev/null || die "Docker não encontrado. Instale: https://docs.docker.com/engine/install/"
docker compose version >/dev/null 2>&1 || die "Docker Compose v2 não encontrado (comando 'docker compose')."
docker info >/dev/null 2>&1 || die "Sem acesso ao Docker. Rode como root ou adicione seu usuário ao grupo 'docker'."
command -v openssl >/dev/null || die "openssl não encontrado."

# --- 2. questions ---------------------------------------------------------------------
ask DOMAIN "Domínio (ex.: stt.suaempresa.com)" ""
DOMAIN=$(printf '%s' "$DOMAIN" | tr 'A-Z' 'a-z' | sed 's#^https\?://##; s#/.*$##')
[[ "$DOMAIN" =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$ || "$DOMAIN" == "localhost" ]] \
  || die "domínio inválido: $DOMAIN"

ask INSTALL_DIR "Diretório de instalação" "$SRC_DIR"
INSTALL_DIR=$(realpath -m "$INSTALL_DIR")

ask ADMIN_USER "Usuário administrador do console" "admin"
ADMIN_USER=$(printf '%s' "$ADMIN_USER" | tr 'A-Z' 'a-z')
[[ "$ADMIN_USER" =~ ^[a-z0-9._-]{3,32}$ ]] || die "usuário inválido: use 3 a 32 caracteres (a-z, 0-9, . _ -)"

# --- 3. reverse proxy -----------------------------------------------------------------
traefik_container=$(docker ps --format '{{.Names}} {{.Image}}' | awk 'tolower($2) ~ /traefik/ {print $1; exit}')
port_busy() { ss -Hltn "sport = :$1" 2>/dev/null | grep -q . ; }

if [[ -z "$PROXY" ]]; then
  if [[ -n "$traefik_container" ]]; then
    PROXY=traefik
  elif port_busy 80 || port_busy 443; then
    die "As portas 80/443 já estão em uso por outro serviço (não Traefik). Libere-as ou use --proxy traefik."
  else
    PROXY=caddy
  fi
fi
[[ "$PROXY" == caddy || "$PROXY" == traefik ]] || die "--proxy deve ser caddy ou traefik"

if [[ "$PROXY" == traefik ]]; then
  [[ -n "$traefik_container" ]] || warn "Nenhum container Traefik em execução foi encontrado."
  if [[ -z "$TRAEFIK_NETWORK" && -n "$traefik_container" ]]; then
    TRAEFIK_NETWORK=$(docker inspect "$traefik_container" --format '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}' | awk '{print $1}')
  fi
  if [[ -z "$TRAEFIK_CERTRESOLVER" && -n "$traefik_container" ]]; then
    TRAEFIK_CERTRESOLVER=$(docker inspect "$traefik_container" --format '{{join .Args " "}} {{join .Config.Cmd " "}}' \
      | grep -o 'certificatesresolvers\.[A-Za-z0-9_-]*' | head -1 | cut -d. -f2 || true)
  fi
  ask TRAEFIK_NETWORK "Rede Docker compartilhada com o Traefik" "proxy"
  ask TRAEFIK_CERTRESOLVER "Certresolver do Traefik" "letsencrypt"
  docker network inspect "$TRAEFIK_NETWORK" >/dev/null 2>&1 || die "rede Docker '$TRAEFIK_NETWORK' não existe"
  FORWARDED_ALLOW_IPS=$(docker network inspect "$TRAEFIK_NETWORK" --format '{{range .IPAM.Config}}{{.Subnet}},{{end}}' | sed 's/,$//')
  COMPOSE_FILE="compose.yml:compose.traefik.yml"
else
  FORWARDED_ALLOW_IPS="*"   # private network shared only with the bundled Caddy
  COMPOSE_FILE="compose.yml:compose.caddy.yml"
fi

# --- 4. DNS check ------------------------------------------------------------------------
if [[ "$DOMAIN" != "localhost" ]]; then
  resolved=$(getent ahosts "$DOMAIN" 2>/dev/null | awk '{print $1}' | sort -u | tr '\n' ' ')
  local_ips=" $(hostname -I 2>/dev/null) "
  match=0
  for ip in $resolved; do [[ "$local_ips" == *" $ip "* ]] && match=1; done
  if [[ -z "$resolved" ]]; then
    warn "O domínio $DOMAIN ainda não resolve. Crie um registro DNS A/AAAA para este servidor antes de usar."
  elif [[ $match -eq 0 ]]; then
    warn "$DOMAIN aponta para: $resolved— que não parece ser este servidor (ou passa por um proxy como o Cloudflare)."
    warn "O certificado HTTPS só é emitido quando o DNS aponta diretamente para cá."
  fi
fi

echo
bold "Resumo"
info "Domínio:      https://$DOMAIN"
info "Diretório:    $INSTALL_DIR"
info "Admin:        $ADMIN_USER"
if [[ "$PROXY" == traefik ]]; then
  info "Proxy:        Traefik existente (rede $TRAEFIK_NETWORK, certresolver $TRAEFIK_CERTRESOLVER)"
else
  info "Proxy:        Caddy (HTTPS automático, portas 80 e 443)"
fi
echo
confirm "Instalar?" || die "cancelado"

# --- 5. files ----------------------------------------------------------------------------
if [[ "$INSTALL_DIR" != "$SRC_DIR" ]]; then
  [[ -e "$INSTALL_DIR/.env" ]] && die "$INSTALL_DIR já tem uma instalação (.env existe)."
  mkdir -p "$INSTALL_DIR"
  tar -C "$SRC_DIR" --exclude=.env --exclude='secrets/app_secret' --exclude='__pycache__' -cf - . | tar -C "$INSTALL_DIR" -xf -
fi
cd "$INSTALL_DIR"

PROJECT=$(basename "$INSTALL_DIR" | tr 'A-Z' 'a-z' | tr -c 'a-z0-9_\n-' '-' | sed 's/^-*//; s/-*$//')
[[ -n "$PROJECT" ]] || PROJECT=speakervps

if [[ -e .env ]]; then
  die ".env já existe em $INSTALL_DIR: esta instância já está instalada. Para atualizar, use: git pull && docker compose up -d --build"
fi
umask 077
cp .env.example .env
chmod 600 .env
ADMIN_PASSWORD=$(random_password)
set_env DOMAIN "$DOMAIN"
set_env PUBLIC_ORIGIN "https://$DOMAIN"
set_env COMPOSE_PROJECT_NAME "$PROJECT"
set_env COMPOSE_FILE "$COMPOSE_FILE"
set_env FORWARDED_ALLOW_IPS "$FORWARDED_ALLOW_IPS"
[[ "$PROXY" == traefik ]] && { set_env TRAEFIK_NETWORK "$TRAEFIK_NETWORK"; set_env TRAEFIK_CERTRESOLVER "$TRAEFIK_CERTRESOLVER"; }
set_env ADMIN_BOOTSTRAP_USER "$ADMIN_USER"
set_env ADMIN_BOOTSTRAP_PASSWORD "$ADMIN_PASSWORD"
umask 022
./scripts/init-secrets.sh >/dev/null

docker compose config -q || die "configuração do Docker Compose inválida"

# --- 6. start ------------------------------------------------------------------------------
bold "Construindo e iniciando (o primeiro start baixa o modelo, ~500 MB)…"
docker compose up -d --build

container=$(docker compose ps -q speakervps)
printf '  aguardando o serviço ficar pronto'
for _ in $(seq 1 120); do
  status=$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$container" 2>/dev/null || echo unknown)
  [[ "$status" == healthy ]] && break
  [[ "$status" == exited || "$status" == dead ]] && { echo; docker compose logs --tail 40 speakervps; die "o container parou"; }
  printf '.'; sleep 5
done
echo
[[ "$status" == healthy ]] || { docker compose logs --tail 40 speakervps; die "o serviço não ficou pronto em 10 minutos"; }

docker compose logs speakervps 2>&1 | grep -q "created initial admin '$ADMIN_USER'" \
  || die "o administrador inicial não foi criado; veja: docker compose logs speakervps"

# The bootstrap password only matters on the very first start: drop it from .env
# and from the container environment.
set_env ADMIN_BOOTSTRAP_PASSWORD ""
docker compose up -d speakervps >/dev/null 2>&1

# --- 7. done --------------------------------------------------------------------------------
echo
bold "Pronto."
echo
info "Console:  https://$DOMAIN/console"
info "Usuário:  $ADMIN_USER"
info "Senha:    $ADMIN_PASSWORD"
echo
info "No primeiro login o console obriga a trocar a senha (e permite trocar o usuário)"
info "e a ativar a autenticação em dois fatores. Esta senha não é guardada em lugar"
info "nenhum: se perder antes do primeiro acesso, gere outra com:"
info "  cd $INSTALL_DIR && docker compose exec speakervps python -m app.cli reset-admin"
echo
info "Guarde em backup: $INSTALL_DIR/.env, $INSTALL_DIR/secrets/app_secret e o volume ${PROJECT}_data."
