#!/usr/bin/env bash
# 天道沙盒 V1.0：前后端统一 / 独立启停。
#
# 默认端口：后端 9000、前端 9001；可通过环境变量覆盖：
#   BACKEND_PORT=9002 FRONTEND_PORT=9000 ./start.sh start all
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RUN_DIR="$ROOT_DIR/.run"
BACKEND_HOST="${BACKEND_HOST:-127.0.0.1}"
BACKEND_PORT="${BACKEND_PORT:-9000}"
FRONTEND_PORT="${FRONTEND_PORT:-9001}"
HEALTH_URL="http://${BACKEND_HOST}:${BACKEND_PORT}/api/health"

BACKEND_PID_FILE="$RUN_DIR/backend.pid"
FRONTEND_PID_FILE="$RUN_DIR/frontend.pid"
BACKEND_LOG="$RUN_DIR/backend.log"
FRONTEND_LOG="$RUN_DIR/frontend.log"

info() { printf '==> %s\n' "$*"; }
warn() { printf '警告：%s\n' "$*" >&2; }
fail() { printf '错误：%s\n' "$*" >&2; exit 1; }

usage() {
  cat <<'EOF'
用法：
  ./start.sh [all|backend|frontend]           前台启动（Ctrl+C 停止）
  ./start.sh start [all|backend|frontend]     后台启动
  ./start.sh stop [all|backend|frontend]      停止
  ./start.sh restart [all|backend|frontend]   后台重启
  ./start.sh status                           查看状态
  ./start.sh --help

默认目标：all
默认端口：后端 9000、前端 9001
覆盖示例：BACKEND_PORT=9002 FRONTEND_PORT=9000 ./start.sh start all

示例：
  ./start.sh                     # 前台一起启动，Ctrl+C 一起停
  ./start.sh start all           # 后台一起启动
  ./start.sh stop all            # 一起停止
  ./start.sh start backend       # 只启后端
  ./start.sh stop backend        # 只停后端
  ./start.sh start frontend      # 只启前端
  ./start.sh stop frontend       # 只停前端
EOF
}

validate_port() {
  local name="$1" port="$2"
  case "$port" in
    9000|9001|9002) ;;
    *) fail "${name}=${port} 超出 CORS 放行范围（9000~9002）；请改用 9000~9002，或同步修改 backend/app/main.py 的 ALLOWED_ORIGINS" ;;
  esac
}

validate_ports() {
  validate_port "BACKEND_PORT" "$BACKEND_PORT"
  validate_port "FRONTEND_PORT" "$FRONTEND_PORT"
}

ensure_backend_deps() {
  [[ -x "$ROOT_DIR/backend/.venv/bin/uvicorn" ]] || fail \
    "缺少 backend/.venv，请先执行：cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt"
}

ensure_frontend_deps() {
  [[ -x "$ROOT_DIR/frontend/node_modules/.bin/vite" ]] || fail \
    "缺少 frontend/node_modules，请先执行：cd frontend && npm ci"
}

ensure_backend_env() {
  if [[ ! -f "$ROOT_DIR/backend/.env" ]]; then
    warn "backend/.env 不存在，LLM 调用会失败。"
    warn "请复制 backend/.env.example 为 backend/.env 并填写模型配置。"
  fi
}

port_busy() {
  lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1
}

# 读取存活的 PID；文件不存在 / 进程已退出时清理并返回 1。
get_pid() {
  local file="$1" pid
  [[ -f "$file" ]] || return 1
  pid="$(cat "$file" 2>/dev/null || true)"
  if [[ -z "$pid" ]] || ! kill -0 "$pid" 2>/dev/null; then
    rm -f "$file"
    return 1
  fi
  printf '%s\n' "$pid"
}

stop_service() {
  local label="$1" pidfile="$2" pid i
  if ! pid="$(get_pid "$pidfile")"; then
    info "${label}未运行"
    return 0
  fi
  info "停止${label}（PID ${pid}）"
  pkill -P "$pid" 2>/dev/null || true
  kill "$pid" 2>/dev/null || true
  for i in $(seq 1 20); do
    if ! kill -0 "$pid" 2>/dev/null; then
      rm -f "$pidfile"
      info "${label}已停止"
      return 0
    fi
    sleep 0.25
  done
  kill -9 "$pid" 2>/dev/null || true
  rm -f "$pidfile"
  info "${label}已强制停止"
}

stop_backend() { stop_service "后端" "$BACKEND_PID_FILE"; }
stop_frontend() { stop_service "前端" "$FRONTEND_PID_FILE"; }

wait_backend_health() {
  local i
  info "等待后端健康检查……"
  for i in $(seq 1 60); do
    if curl -fsS "$HEALTH_URL" >/dev/null 2>&1; then
      info "后端已就绪"
      return 0
    fi
    if ! get_pid "$BACKEND_PID_FILE" >/dev/null 2>&1; then
      warn "后端进程已退出，日志：${BACKEND_LOG}"
      tail -n 20 "$BACKEND_LOG" >&2 || true
      fail "后端启动失败"
    fi
    sleep 0.5
  done
  warn "后端健康检查超时，日志：${BACKEND_LOG}"
  tail -n 20 "$BACKEND_LOG" >&2 || true
  stop_backend
  fail "后端健康检查超时：${HEALTH_URL}"
}

wait_frontend_ready() {
  local i
  info "等待前端就绪……"
  for i in $(seq 1 80); do
    if lsof -nP -iTCP:"$FRONTEND_PORT" -sTCP:LISTEN >/dev/null 2>&1; then
      info "前端已就绪"
      return 0
    fi
    if ! get_pid "$FRONTEND_PID_FILE" >/dev/null 2>&1; then
      warn "前端进程已退出，日志：${FRONTEND_LOG}"
      tail -n 20 "$FRONTEND_LOG" >&2 || true
      fail "前端启动失败"
    fi
    sleep 0.25
  done
  warn "前端启动超时，日志：${FRONTEND_LOG}"
  tail -n 20 "$FRONTEND_LOG" >&2 || true
  stop_frontend
  fail "前端启动超时：http://localhost:${FRONTEND_PORT}"
}

launch_backend() {
  ensure_backend_deps
  ensure_backend_env
  if port_busy "$BACKEND_PORT"; then
    fail "后端端口 ${BACKEND_PORT} 已被其他进程占用"
  fi
  mkdir -p "$RUN_DIR"
  info "启动后端（后台）：http://${BACKEND_HOST}:${BACKEND_PORT}"
  (
    cd "$ROOT_DIR/backend"
    nohup .venv/bin/uvicorn app.main:app --reload \
      --host "$BACKEND_HOST" --port "$BACKEND_PORT" \
      >"$BACKEND_LOG" 2>&1 &
    echo $! >"$BACKEND_PID_FILE"
  )
  wait_backend_health
}

launch_frontend() {
  ensure_frontend_deps
  if port_busy "$FRONTEND_PORT"; then
    fail "前端端口 ${FRONTEND_PORT} 已被其他进程占用"
  fi
  if ! curl -fsS "$HEALTH_URL" >/dev/null 2>&1; then
    warn "后端未运行，前端可能显示连接失败；可先执行 ./start.sh start backend"
  fi
  mkdir -p "$RUN_DIR"
  info "启动前端（后台）：http://localhost:${FRONTEND_PORT}"
  (
    cd "$ROOT_DIR/frontend"
    VITE_API_BASE_URL="${VITE_API_BASE_URL:-http://localhost:${BACKEND_PORT}}" \
      nohup ./node_modules/.bin/vite dev --port "$FRONTEND_PORT" \
      >"$FRONTEND_LOG" 2>&1 &
    echo $! >"$FRONTEND_PID_FILE"
  )
  wait_frontend_ready
}

ensure_none_running() {
  if get_pid "$BACKEND_PID_FILE" >/dev/null 2>&1 \
    || get_pid "$FRONTEND_PID_FILE" >/dev/null 2>&1; then
    fail "已有服务在运行。请先执行 ./start.sh stop all，或使用 ./start.sh start backend / frontend 单独管理"
  fi
}

start_all() {
  ensure_none_running
  local completed=0
  # 前端启动失败时回滚后端，避免留下半套服务。
  trap 'if [[ "$completed" -eq 0 ]]; then stop_backend; fi' EXIT
  launch_backend
  launch_frontend
  completed=1
  trap - EXIT
}

start_one() {
  local target="$1" pid
  case "$target" in
    backend)
      if pid="$(get_pid "$BACKEND_PID_FILE")"; then
        info "后端已在运行（PID ${pid}）"
        return 0
      fi
      launch_backend
      ;;
    frontend)
      if pid="$(get_pid "$FRONTEND_PID_FILE")"; then
        info "前端已在运行（PID ${pid}）"
        return 0
      fi
      launch_frontend
      ;;
  esac
}

status_service() {
  local label="$1" pidfile="$2" url="$3" pid
  if pid="$(get_pid "$pidfile")"; then
    printf '  %s：运行中（PID %s） %s\n' "$label" "$pid" "$url"
  else
    printf '  %s：已停止\n' "$label"
  fi
}

cmd_status() {
  printf '天道沙盒服务状态：\n'
  status_service "后端" "$BACKEND_PID_FILE" "http://localhost:${BACKEND_PORT}"
  status_service "前端" "$FRONTEND_PID_FILE" "http://localhost:${FRONTEND_PORT}"
  printf '  日志：%s\n' "${RUN_DIR}/"
}

print_banner() {
  printf '\n天道沙盒已就绪\n'
  printf '  后端 API : http://localhost:%s\n' "$BACKEND_PORT"
  printf '  API 文档 : http://localhost:%s/docs\n' "$BACKEND_PORT"
  printf '  前端界面 : http://localhost:%s\n' "$FRONTEND_PORT"
  printf '按 Ctrl+C 停止本次启动的服务。\n\n'
}

run_foreground() {
  local target="$1" started_backend=0 started_frontend=0 cleaned=0 alive

  cleanup_foreground() {
    if [[ "$cleaned" -eq 1 ]]; then
      return 0
    fi
    cleaned=1
    if [[ "$started_frontend" -eq 1 ]]; then
      stop_frontend
    fi
    if [[ "$started_backend" -eq 1 ]]; then
      stop_backend
    fi
  }

  # 先挂 trap：前端启动失败时也能回滚已启动的后端。
  trap 'cleanup_foreground; exit 130' INT TERM
  trap 'cleanup_foreground' EXIT

  case "$target" in
    all)
      ensure_none_running
      launch_backend
      started_backend=1
      launch_frontend
      started_frontend=1
      ;;
    backend)
      if get_pid "$BACKEND_PID_FILE" >/dev/null 2>&1; then
        info "后端已在运行；可使用 ./start.sh stop backend 停止"
        return 0
      fi
      launch_backend
      started_backend=1
      ;;
    frontend)
      if get_pid "$FRONTEND_PID_FILE" >/dev/null 2>&1; then
        info "前端已在运行；可使用 ./start.sh stop frontend 停止"
        return 0
      fi
      launch_frontend
      started_frontend=1
      ;;
  esac

  print_banner

  while :; do
    alive=0
    if [[ "$started_backend" -eq 1 ]] \
      && get_pid "$BACKEND_PID_FILE" >/dev/null 2>&1; then
      alive=1
    fi
    if [[ "$started_frontend" -eq 1 ]] \
      && get_pid "$FRONTEND_PID_FILE" >/dev/null 2>&1; then
      alive=1
    fi
    if [[ "$alive" -eq 0 ]]; then
      break
    fi
    sleep 1
  done
}

normalize_target() {
  local target="${1:-all}"
  case "$target" in
    all|backend|frontend) printf '%s\n' "$target" ;;
    *) fail "未知目标：${target}（可选 all / backend / frontend）" ;;
  esac
}

main() {
  local command="${1:-}" target
  case "$command" in
    ""|all|backend|frontend)
      validate_ports
      run_foreground "$(normalize_target "${command:-all}")"
      ;;
    start)
      validate_ports
      target="$(normalize_target "${2:-all}")"
      if [[ "$target" == "all" ]]; then
        start_all
      else
        start_one "$target"
      fi
      cmd_status
      ;;
    stop)
      target="$(normalize_target "${2:-all}")"
      case "$target" in
        all) stop_frontend; stop_backend ;;
        backend) stop_backend ;;
        frontend) stop_frontend ;;
      esac
      cmd_status
      ;;
    restart)
      validate_ports
      target="$(normalize_target "${2:-all}")"
      case "$target" in
        all) stop_frontend; stop_backend; start_all ;;
        backend) stop_backend; start_one backend ;;
        frontend) stop_frontend; start_one frontend ;;
      esac
      cmd_status
      ;;
    status)
      cmd_status
      ;;
    -h|--help)
      usage
      ;;
    *)
      usage
      fail "未知命令：${command}"
      ;;
  esac
}

main "$@"
