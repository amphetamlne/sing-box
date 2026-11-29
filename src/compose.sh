# Docker Compose backend for sing-box + caddy

is_compose_file=${is_compose_file:-$is_core_dir/compose.yaml}
is_compose_env=${is_compose_env:-$is_core_dir/.env}
is_compose_flag=${is_compose_flag:-$is_core_dir/.compose}

has_docker_compose() {
    type -P docker &>/dev/null || return 1
    docker compose version &>/dev/null || return 1
    docker info &>/dev/null || return 1
}

compose_cmd() {
    local env_opt=()
    [[ -f $is_compose_env ]] && env_opt=(--env-file "$is_compose_env")
    docker compose "${env_opt[@]}" -f "$is_compose_file" "$@"
}

compose_get_env() {
    local key=$1
    local default_val=${2:-}
    local val=
    if [[ -f $is_compose_env ]]; then
        val=$(grep -E "^${key}=" "$is_compose_env" | tail -n1 | cut -d'=' -f2-)
    fi
    echo "${val:-$default_val}"
}

compose_set_env() {
    local key=$1
    local val=$2
    mkdir -p "$(dirname "$is_compose_env")"
    touch "$is_compose_env"
    if grep -qE "^${key}=" "$is_compose_env"; then
        sed -i "s|^${key}=.*|${key}=${val}|" "$is_compose_env"
    else
        echo "${key}=${val}" >>"$is_compose_env"
    fi
}

compose_service_running() {
    local svc=${1:-sing-box}
    compose_cmd ps --status running --services 2>/dev/null | grep -qx "$svc"
}

compose_exec_core() {
    if compose_service_running sing-box; then
        compose_cmd exec -T sing-box sing-box "$@"
    else
        local img="ghcr.io/sagernet/sing-box:$(compose_get_env SING_BOX_VERSION latest)"
        local mounts=()
        [[ -f $is_core_dir/config.json ]] && mounts+=(-v "$is_core_dir/config.json:/etc/sing-box/config.json:ro")
        [[ -d $is_core_dir/conf ]] && mounts+=(-v "$is_core_dir/conf:/etc/sing-box/conf:ro")
        [[ -d $is_core_dir/data ]] && mounts+=(-v "$is_core_dir/data:/var/lib/sing-box")
        docker run --rm --entrypoint sing-box "${mounts[@]}" "$img" "$@"
    fi
}

# Wrapper compatible with $is_core_bin calls across core.sh
compose_core_bin() {
    if [[ $1 == "check" && $2 == "-c" && -f $3 ]]; then
        local file=$3
        if [[ $file != "$is_core_dir/"* ]]; then
            local content
            content=$(cat "$file")
            if compose_service_running sing-box; then
                printf '%s' "$content" | compose_cmd exec -T sing-box sh -c 'cat >/tmp/sb-check.json && sing-box check -c /tmp/sb-check.json; rc=$?; rm -f /tmp/sb-check.json; exit $rc'
            else
                local img="ghcr.io/sagernet/sing-box:$(compose_get_env SING_BOX_VERSION latest)"
                printf '%s' "$content" | docker run --rm -i --entrypoint sh "$img" -c 'cat >/tmp/sb-check.json && sing-box check -c /tmp/sb-check.json; rc=$?; rm -f /tmp/sb-check.json; exit $rc'
            fi
            return $?
        fi
    fi
    compose_exec_core "$@"
}

compose_exec_caddy() {
    if compose_service_running caddy; then
        compose_cmd exec -T caddy caddy "$@"
    else
        local img="caddy:$(compose_get_env CADDY_VERSION 2-alpine)"
        docker run --rm -v "$is_caddy_dir:/etc/caddy" "$img" caddy "$@"
    fi
}

compose_manage() {
    local action=$1
    local target=${2:-$is_core}
    local svc=$target
    [[ $target != "caddy" ]] && svc=sing-box

    case $action in
    start)
        compose_cmd up -d "$svc"
        ;;
    stop)
        compose_cmd stop "$svc"
        ;;
    restart)
        if compose_service_running "$svc"; then
            compose_cmd restart "$svc"
        else
            compose_cmd up -d "$svc"
        fi
        ;;
    enable | disable)
        # Restart policy is managed via compose.yaml (unless-stopped)
        return 0
        ;;
    *)
        compose_cmd "$action" "$svc"
        ;;
    esac
}

compose_update() {
    local target=$1
    local new_ver=$2
    case $target in
    core)
        [[ $new_ver ]] && compose_set_env SING_BOX_VERSION "$new_ver"
        compose_cmd pull sing-box && compose_cmd up -d sing-box
        ;;
    caddy)
        [[ $new_ver ]] && compose_set_env CADDY_VERSION "$new_ver"
        compose_cmd pull caddy && compose_cmd up -d caddy
        ;;
    esac
}

compose_uninstall() {
    local remove_volumes=$1
    if [[ -f $is_compose_file ]]; then
        if [[ $remove_volumes ]]; then
            compose_cmd down -v --remove-orphans &>/dev/null
        else
            compose_cmd down --remove-orphans &>/dev/null
        fi
    fi
}
