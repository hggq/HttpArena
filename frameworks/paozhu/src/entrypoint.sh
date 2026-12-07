#!/usr/bin/env bash
# One paozhu process owns all four listeners from comma-separated httpport and
# httpsport values: :8080 HTTP/1.1, :8443 TLS, :8081 TLS for json-tls and :8082
# cleartext h2c for baseline-h2c and json-h2c. See README.md.
set -euo pipefail

cd /app

# serverconfig resolves TLS file names relative to server.conf, so stage the
# harness pair into the single conf directory.
if [ -f /certs/server.crt ] && [ -f /certs/server.key ]; then
    cp /certs/server.crt /app/conf/server.crt
    cp /certs/server.key /app/conf/server.key
    chmod 600 /app/conf/server.key
fi

http_ioc_count() {
    local key value item first last quota period quota_cpus
    local allowed=""
    local count=0
    local -a ranges

    if [ -r /proc/self/status ]; then
        while IFS=: read -r key value; do
            if [ "$key" = "Cpus_allowed_list" ]; then
                allowed="$value"
                break
            fi
        done < /proc/self/status
    fi
    if [ -z "$allowed" ] && [ -r /sys/devices/system/cpu/online ]; then
        read -r allowed < /sys/devices/system/cpu/online || true
    fi
    if [ -z "$allowed" ]; then
        allowed=$(getconf _NPROCESSORS_ONLN 2>/dev/null || printf '1')
        if [[ "$allowed" =~ ^[0-9]+$ ]] && [ "$allowed" -gt 0 ]; then
            allowed="0-$((allowed - 1))"
        fi
    fi

    IFS=, read -r -a ranges <<< "$allowed"
    for item in "${ranges[@]}"; do
        item="${item//[[:space:]]/}"
        if [[ "$item" == *-* ]]; then
            first="${item%-*}"
            last="${item#*-}"
        else
            first="$item"
            last="$item"
        fi
        if [[ "$first" =~ ^[0-9]+$ && "$last" =~ ^[0-9]+$ ]]; then
            count=$((count + last - first + 1))
        fi
    done
    if [ "$count" -lt 1 ]; then count=1; fi

    quota_cpus=0
    if [ -r /sys/fs/cgroup/cpu.max ]; then
        if read -r quota period < /sys/fs/cgroup/cpu.max; then
            if [[ "$quota" =~ ^[0-9]+$ && "$period" =~ ^[0-9]+$ ]] &&
               [ "$quota" -gt 0 ] && [ "$period" -gt 0 ]; then
                quota_cpus=$(((quota + period - 1) / period))
            fi
        fi
    elif [ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us ] &&
         [ -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]; then
        quota=""
        period=""
        read -r quota < /sys/fs/cgroup/cpu/cpu.cfs_quota_us || true
        read -r period < /sys/fs/cgroup/cpu/cpu.cfs_period_us || true
        if [[ "$quota" =~ ^[0-9]+$ && "$period" =~ ^[0-9]+$ ]] &&
           [ "$quota" -gt 0 ] && [ "$period" -gt 0 ]; then
            quota_cpus=$(((quota + period - 1) / period))
        fi
    fi
    if [ "$quota_cpus" -gt 0 ] && [ "$quota_cpus" -lt "$count" ]; then
        count=$quota_cpus
    fi
    printf '%s\n' "$count"
}

# HttpArena injects DATABASE_URL / DATABASE_MAX_CONN only for the DB profiles.
# startup_orm_init() unconditionally reads <conf dir>/orm.conf, so render
# src/conf/orm.conf beside server.conf from the environment instead of shipping
# hardcoded credentials.
if [ -n "${DATABASE_URL:-}" ]; then
    db_url="${DATABASE_URL#*://}"
    db_credentials="${db_url%%@*}"
    db_endpoint="${db_url#*@}"
    db_user="${db_credentials%%:*}"
    db_password="${db_credentials#*:}"
    db_host="${db_endpoint%%:*}"
    db_path="${db_endpoint#*:}"
    db_port="${db_path%%/*}"
    db_name="${db_path#*/}"
    db_name="${db_name%%\?*}"
    db_max="${DATABASE_MAX_CONN:-256}"
    case "$db_max" in ''|*[!0-9]*) db_max=256 ;; esac
    if [ "$db_max" -lt 8 ]; then db_max=8; fi
    if [ "$db_max" -gt 256 ]; then db_max=256; fi
    # The DB profiles only SELECT and the edit pool has maxpool=0/minpool=0,
    # so the full budget belongs to the select pool.
    db_select_max=$db_max
    http_iocs=$(http_ioc_count)
    co_cap=0
    ioc_cap=4
    if [ -r /app/conf/server.conf ]; then
        while IFS='=' read -r key value; do
            key="${key//[[:space:]]/}"
            value="${value%%;*}"
            value="${value//[[:space:]]/}"
            if [ "$key" = "cothreadnum" ] && [[ "$value" =~ ^[0-9]+$ ]]; then
                co_cap=$value
            elif [ "$key" = "ioc_thread_num" ] && [[ "$value" =~ ^[0-9]+$ ]]; then
                ioc_cap=$value
                if [ "$ioc_cap" -lt 1 ]; then ioc_cap=1; fi
            fi
        done < /app/conf/server.conf
    fi
    if [ "$co_cap" -gt 0 ] && [ "$co_cap" -lt "$http_iocs" ]; then
        http_iocs=$co_cap
    fi
    if [ "$http_iocs" -lt 4 ]; then http_iocs=4; fi
    if [ "$http_iocs" -gt "$ioc_cap" ]; then http_iocs=$ioc_cap; fi
    db_select_min=$((db_select_max / http_iocs))
    if [ "$db_select_min" -lt 1 ]; then db_select_min=1; fi

    # Bash parameter substitution, not sed: passwords may contain '&', '\'
    # or '/', all of which are special in a sed replacement.
    while IFS= read -r line; do
        line="${line//__DB_HOST__/$db_host}"
        line="${line//__DB_PORT__/$db_port}"
        line="${line//__DB_NAME__/$db_name}"
        line="${line//__DB_USER__/$db_user}"
        line="${line//__DB_PASSWORD__/$db_password}"
        line="${line//__DB_SELECT_MAX__/$db_select_max}"
        line="${line//__DB_SELECT_MIN__/$db_select_min}"
        printf '%s\n' "$line"
    done < /app/conf/orm.conf.tpl > /app/conf/orm.conf
fi

/server /app/conf/server.conf &
SERVER_PID=$!

shutdown() {
    trap - TERM INT EXIT
    kill -TERM "$SERVER_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
}
trap shutdown TERM INT EXIT

wait_listeners() {
    local i index port url status
    local -a ports=(8080 8081 8082 8443)
    local -a urls=(
        http://localhost:8080/pipeline
        https://localhost:8081/pipeline
        http://localhost:8082/pipeline
        https://localhost:8443/pipeline
    )
    local -a ready=(0 0 0 0)
    local -a pending=()
    local -a curl_args=()

    printf 'Checking paozhu listeners: 8080, 8081, 8082, 8443\n'
    for ((i = 1; i <= 120; i++)); do
        if ! kill -0 "$SERVER_PID" 2>/dev/null; then
            status=0
            wait "$SERVER_PID" || status=$?
            printf '[error] paozhu exited before all listeners were ready (status %s)\n' "$status" >&2
            return 1
        fi

        pending=()
        for index in "${!ports[@]}"; do
            [ "${ready[$index]}" -eq 1 ] && continue
            port="${ports[$index]}"
            url="${urls[$index]}"
            curl_args=()
            case "$port" in
                8081) curl_args=(-k) ;;
                8082) curl_args=(--http2-prior-knowledge) ;;
                8443) curl_args=(-k --http2) ;;
            esac
            if ! curl -sf --connect-timeout 1 --max-time 2 \
                 "${curl_args[@]}" -o /dev/null "$url" 2>/dev/null; then
                pending+=("$port")
                continue
            fi
            ready[$index]=1
            printf '[ready] port %s\n' "$port"
        done

        if [ "${#pending[@]}" -eq 0 ]; then
            printf 'paozhu ready: all 4 listeners are up\n'
            return 0
        fi
        sleep 0.25
    done

    printf '[error] listeners not ready after 30s: %s\n' "${pending[*]}" >&2
    return 1
}

# ── Static cache warmup ──────────────────────────────────────────────────
# /static/* 走框架原生三层缓存：L1 线程私有 raw+br+gzip（≤512KB），
# L2 temp/statichtml 磁盘压缩缓存（按源文件 size+mtime 键，跨线程共享），
# L3 未命中时读源文件流式压缩。预热让监听线程首轮就把 L1 与共享的 L2
# 填好；未预热线程首次请求仍会懒加载。
# Accept-Encoding 与 h2load 一致（br;q=1, gzip;q=0.8），让预热 curl 本身
# 也走 br 命中路径。
warm_static() {
    local base="$1" f n
    for f in /data/static/*; do
        case "$f" in *.br|*.gz) continue ;; esac
        [ -f "$f" ] || continue
        n="${f##*/}"
        curl -sf --max-time 5 \
             -H 'Accept-Encoding: br;q=1, gzip;q=0.8' \
             "$base/static/$n" -o /dev/null 2>/dev/null || true
    done
}
# 起服 0.5s 后即打批量预热路由（监听若未就绪按 0.25s 间隔补打，实测本机
# 首连成功约 0.73s）；预热成功后隔 1s 再打逐文件请求；监听探测挪到预热
# 之后兜底（探测本身最长 30s，放在最前会把热身边缘推迟到就绪探测完成）。
sleep 0.5

if [ -d /data/static ]; then
    # 一发请求服务端批量预热路由：/hotcachestaticfile 把 sitepath/static 下
    # 所有 ≤512KB 源文件（含 .br/.gz 兄弟槽）整体装进框架全局 L1，首个文件
    # 请求即免锁命中，不会再出现冷启动压缩/读盘惊群。h2c 口优先，HTTP/1 兜底。
    hot_ok=0
    for ((i = 1; i <= 60; i++)); do
        if ! kill -0 "$SERVER_PID" 2>/dev/null; then
            break
        fi
        if curl -sf --max-time 2 --http2-prior-knowledge \
             -H 'Accept-Encoding: br;q=1, gzip;q=0.8' \
             http://localhost:8082/hotcachestaticfile -o /dev/null 2>/dev/null ||
           curl -sf --max-time 2 \
             -H 'Accept-Encoding: br;q=1, gzip;q=0.8' \
             http://localhost:8080/hotcachestaticfile -o /dev/null 2>/dev/null; then
            hot_ok=1
            printf '[warm] hotcachestaticfile ok (attempt %s)\n' "$i"
            break
        fi
        sleep 0.25
    done
    [ "$hot_ok" -eq 1 ] || printf '[warn] hotcachestaticfile warmup failed\n' >&2
    # 让全局 L1 的发布与监听线程各自的热点表回填空转一轮，再打逐文件请求。
    sleep 1
    # 逐文件请求仍保留：覆盖 >512KB 大文件、L2 懒加载与 h1/h2 两条发送路径。
    warm_static http://localhost:8080
    warm_static http://localhost:8082
fi
wait_listeners

wait "$SERVER_PID" || true
shutdown
