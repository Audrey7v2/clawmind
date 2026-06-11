import uuid
import os
import re
import time
import socket
import shutil
import threading
import subprocess
import webbrowser
import logging
import hashlib
import json
import urllib.parse
import urllib.request
from datetime import datetime
from functools import reduce

import comtypes
import uiautomation as auto
from flask import Flask, jsonify, request, send_file

app = Flask(__name__)

# 日志配置
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data', 'app.log'), encoding='utf-8'),
    ]
)

# 内存任务存储 + 线程安全锁
tasks = {}
_tasks_lock = threading.Lock()

# 前端页面路径
FRONTEND_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'frontend')

# 数据目录
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data')

# 任务日志文件
TASK_LOG_FILE = os.path.join(DATA_DIR, 'task_log.json')

# 日志写入锁
_log_lock = threading.Lock()

# ========== Cloudflare Tunnel 内网穿透 ==========
_tunnel_public_url = None
_tunnel_process = None
_local_ip_cache = None
_local_ip_lock = threading.Lock()


def _get_local_ip():
    """获取本机局域网 IP（带缓存）"""
    global _local_ip_cache
    if _local_ip_cache:
        return _local_ip_cache
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(2)
        s.connect(('8.8.8.8', 80))
        ip = s.getsockname()[0]
        s.close()
        _local_ip_cache = ip
        return ip
    except Exception:
        return '127.0.0.1'


def start_cloudflared(port=5000):
    """启动 cloudflared Quick Tunnel 并捕获 trycloudflare.com URL"""
    global _tunnel_public_url, _tunnel_process

    cloudflared_path = shutil.which('cloudflared')
    if not cloudflared_path:
        candidates = [
            os.path.join(os.environ.get('ProgramFiles', 'C:\\Program Files'), 'cloudflared', 'cloudflared.exe'),
            os.path.join(os.environ.get('ProgramFiles(x86)', 'C:\\Program Files (x86)'), 'cloudflared', 'cloudflared.exe'),
        ]
        for c in candidates:
            if os.path.exists(c):
                cloudflared_path = c
                break
    if not cloudflared_path:
        logging.warning('cloudflared 未安装，跳过内网穿透。安装: winget install Cloudflare.cloudflared')
        return

    try:
        try:
            subprocess.run(['taskkill', '/F', '/IM', 'cloudflared.exe'],
                           capture_output=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW)
            time.sleep(1)
            logging.info('已清理残留 cloudflared 进程')
        except Exception:
            pass

        _tunnel_process = subprocess.Popen(
            [cloudflared_path, 'tunnel', '--url', f'http://localhost:{port}'],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        logging.info(f'cloudflared 已启动, PID={_tunnel_process.pid}')

        url_pattern = re.compile(r'https://[a-zA-Z0-9-]+\.trycloudflare\.com')
        deadline = time.time() + 30
        for line in iter(_tunnel_process.stdout.readline, ''):
            if time.time() > deadline:
                break
            match = url_pattern.search(line)
            if match:
                _tunnel_public_url = match.group(0)
                logging.info(f'Cloudflare Tunnel 公网地址: {_tunnel_public_url}')
                return
        logging.warning('Cloudflare Tunnel 启动超时，未能获取公网 URL')
    except Exception as e:
        logging.error(f'Cloudflare Tunnel 启动失败: {e}')


def get_tunnel_url():
    """获取当前公网 Tunnel URL（优先使用缓存）"""
    return _tunnel_public_url

# Agent 状态流转顺序
STATUS_FLOW = ['pending', 'understanding', 'planning', 'executing', 'success']

# 腾讯会议可能的安装路径
WEMEET_PATHS = [
    r'C:\Program Files\Tencent\RTXMeeting\wemeetapp.exe',
    r'C:\Program Files (x86)\Tencent\RTXMeeting\wemeetapp.exe',
    os.path.expanduser(r'~\AppData\Local\Tencent\RTXMeeting\wemeetapp.exe'),
    r'D:\software\tencentmeeting\WeMeet\wemeetapp.exe',
]


def load_task_logs():
    """从文件加载任务日志列表"""
    if os.path.exists(TASK_LOG_FILE):
        try:
            with open(TASK_LOG_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            return []
    return []


def save_task_log(record):
    """追加一条任务日志到文件"""
    with _log_lock:
        logs = load_task_logs()
        logs.append(record)
        try:
            with open(TASK_LOG_FILE, 'w', encoding='utf-8') as f:
                json.dump(logs, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logging.error(f'写入任务日志失败: {e}')


def find_wemeet():
    """查找腾讯会议安装路径，找到返回路径，未安装返回 None"""
    for path in WEMEET_PATHS:
        if os.path.exists(path):
            return path
    return None


def click_quick_meeting(task_id):
    """通过 Windows UI Automation 在自绘窗口中按相对坐标点击'快速会议'"""
    time.sleep(8)

    # 子线程使用 COM 必须先初始化
    comtypes.CoInitialize()
    try:
        window = auto.WindowControl(searchDepth=1, Name='腾讯会议')
        if not window.Exists(maxSearchSeconds=8):
            logging.warning('未找到腾讯会议窗口')
            with _tasks_lock:
                if task_id in tasks:
                    tasks[task_id]['error_message'] = '腾讯会议窗口未找到'
            return

        window.SetFocus()
        time.sleep(0.5)

        # 腾讯会议是自绘 UI（Qt/QML），按钮不是独立控件
        # 用窗口内相对坐标点击：宽 28%、高 34% 处（快速会议按钮位置）
        rect = window.BoundingRectangle
        click_x = int(rect.width() * 0.28)
        click_y = int(rect.height() * 0.34)
        logging.info(f'UIA 相对坐标点击: ({click_x}, {click_y}), 窗口={rect.width()}x{rect.height()}')
        window.Click(x=click_x, y=click_y)
        logging.info('已点击快速会议按钮 (UIA 相对坐标)')

    except Exception as e:
        logging.error(f'自动操作失败: {e}', exc_info=True)
        with _tasks_lock:
            if task_id in tasks:
                tasks[task_id]['error_message'] = str(e)
    finally:
        comtypes.CoUninitialize()

def extract_movie_name(command):
    """从指令中提取电影名"""
    match = re.search(r'搜索《(.+?)》', command)
    if match:
        return match.group(1)
    match = re.search(r'^搜索(.+?)并播放相关视频$', command)
    if match:
        return match.group(1)
    return None


def extract_meeting_command(command):
    """识别腾讯会议指令，返回 ('join', 会议码) 或 ('create', None) 或 None"""
    match = re.search(r'加入腾讯会议[，,]\s*会议码(\S+)', command)
    if match:
        return ('join', match.group(1))
    if re.search(r'创建.*腾讯会议', command):
        return ('create', None)
    return None


def _build_error_hint(command):
    """根据指令内容智能推断用户意图，返回对应的错误提示（HTML）"""
    has_search = '搜索' in command or '播放' in command
    has_join = '加入' in command or '会议码' in command
    has_meeting = '腾讯会议' in command

    if has_search and has_meeting:
        return '无法识别指令'
    if has_search:
        return ('你是要搜索某个视频吗？请输入标准指令。<br>标准指令样例：'
                '<b>搜索</b> <span style="color:var(--muted)">流浪地球</span><b>并播放相关视频</b>')
    if has_join:
        return ('请输入标准指令样例：'
                '<b>加入腾讯会议，会议码</b><span style="color:var(--muted)">341423423</span>')
    if has_meeting:
        return ('你是要创建腾讯会议还是加入腾讯会议呢？请输入标准指令，'
                '附带标准指令样例：<br>'
                '<b>加入腾讯会议，会议码</b><span style="color:var(--muted)">324243223</span>；'
                '<b>创建一个腾讯会议</b>')
    return '无法识别指令'


def run_agent(task_id):
    """后台线程：模拟 Agent 状态流转 + 执行任务"""
    logging.info(f'[Agent] 线程启动, task_id={task_id}')
    with _tasks_lock:
        task = tasks.get(task_id)
    if not task:
        logging.warning(f'[Agent] task_id={task_id} 不存在，线程退出')
        return

    command = task['command']
    logging.info(f'[Agent] 开始处理指令: {command}')
    start_time = time.time()
    error_msg = None

    def _set_status(status):
        with _tasks_lock:
            if task_id in tasks:
                tasks[task_id]['status'] = status

    def _set_error(err):
        with _tasks_lock:
            if task_id in tasks:
                tasks[task_id]['error_message'] = err

    def _set_meeting_info(mi):
        with _tasks_lock:
            if task_id in tasks:
                tasks[task_id]['meeting_info'] = mi

    def _set_exec_time(et):
        with _tasks_lock:
            if task_id in tasks:
                tasks[task_id]['execution_time'] = et

    try:
        # pending → understanding
        _set_status('understanding')
        logging.info(f'[Agent] 状态: understanding')
        time.sleep(2)

        # 识别指令类型
        movie_name = extract_movie_name(command)
        meeting_cmd = extract_meeting_command(command)
        logging.info(f'[Agent] 识别结果: movie_name={movie_name}, meeting_cmd={meeting_cmd}')

        # understanding → planning
        _set_status('planning')
        logging.info(f'[Agent] 状态: planning')
        time.sleep(2)

        # planning → executing
        _set_status('executing')
        logging.info(f'[Agent] 状态: executing')

        if movie_name:
            # B站搜索视频并自动打开第一个视频播放页
            keyword_raw = movie_name
            keyword = urllib.parse.quote(keyword_raw)

            # ---------- B站 WBI 签名辅助函数 ----------
            MIXIN_KEY_ENC_TAB = [
                46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35,
                27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13,
                37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4,
                22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36, 20, 34, 44, 52
            ]

            def _get_mixin_key(orig: str) -> str:
                return reduce(lambda s, i: s + orig[i], MIXIN_KEY_ENC_TAB, '')[:32]

            def _get_wbi_keys():
                nav_req = urllib.request.Request(
                    'https://api.bilibili.com/x/web-interface/nav',
                    headers={
                        'User-Agent': (
                            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                            'AppleWebKit/537.36 (KHTML, like Gecko) '
                            'Chrome/115.0.0.0 Safari/537.36'
                        ),
                        'Referer': 'https://www.bilibili.com/',
                    },
                )
                with urllib.request.urlopen(nav_req, timeout=5) as resp:
                    nav_data = json.loads(resp.read().decode('utf-8'))
                img_url = nav_data['data']['wbi_img']['img_url']
                sub_url = nav_data['data']['wbi_img']['sub_url']
                img_key = img_url.rsplit('/', 1)[1].split('.')[0]
                sub_key = sub_url.rsplit('/', 1)[1].split('.')[0]
                return img_key, sub_key

            def _enc_wbi(params: dict, img_key: str, sub_key: str) -> dict:
                mixin_key = _get_mixin_key(img_key + sub_key)
                params['wts'] = round(time.time())
                params = dict(sorted(params.items()))
                params = {
                    k: ''.join(filter(lambda c: c not in "!'()*", str(v)))
                    for k, v in params.items()
                }
                query = urllib.parse.urlencode(params)
                w_rid = hashlib.md5((query + mixin_key).encode()).hexdigest()
                params['w_rid'] = w_rid
                return params

            # ---------- 调用搜索 API ----------
            bvid = None
            try:
                img_key, sub_key = _get_wbi_keys()
                params = _enc_wbi(
                    {'search_type': 'video', 'keyword': keyword_raw},
                    img_key, sub_key,
                )
                search_api = (
                    'https://api.bilibili.com/x/web-interface/wbi/search/type?'
                    + urllib.parse.urlencode(params)
                )
                req = urllib.request.Request(
                    search_api,
                    headers={
                        'User-Agent': (
                            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                            'AppleWebKit/537.36 (KHTML, like Gecko) '
                            'Chrome/115.0.0.0 Safari/537.36'
                        ),
                        'Referer': 'https://search.bilibili.com/',
                    },
                )
                with urllib.request.urlopen(req, timeout=5) as resp:
                    data = json.loads(resp.read().decode('utf-8'))
                    if data.get('data', {}).get('result'):
                        first = data['data']['result'][0]
                        bvid = first.get('bvid')
                        logging.info(f'B站搜索成功，首个视频 bvid={bvid}')
                    else:
                        logging.warning('B站搜索 API 未返回视频结果')
                        error_msg = 'B站搜索未找到相关视频'
            except Exception as e:
                logging.warning(f'B站搜索 API 请求失败: {e}')
                error_msg = f'B站搜索失败: {e}'

            # ---------- 打开视频或回退 ----------
            if bvid:
                video_url = f'https://www.bilibili.com/video/{bvid}'
                try:
                    webbrowser.open(video_url)
                    logging.info(f'已打开视频播放页: {video_url}')
                except Exception as e:
                    error_msg = f'浏览器打开失败: {e}'
                    logging.error(error_msg)
            else:
                search_url = f'https://search.bilibili.com/all?keyword={keyword}'
                try:
                    webbrowser.open(search_url)
                    logging.info(f'回退到搜索页: {search_url}')
                except Exception as e:
                    error_msg = f'浏览器打开失败: {e}'
                    logging.error(error_msg)

        elif meeting_cmd:
            action, param = meeting_cmd
            wemeet_path = find_wemeet()
            logging.info(f'会议指令: action={action}, param={param}, wemeet_path={wemeet_path}')

            if wemeet_path is None:
                error_msg = '腾讯会议未安装'
                logging.warning(error_msg)
            elif action == 'join':
                url = f'wemeet://page/inmeeting?meeting_code={param}'
                logging.info(f'尝试加入会议: {url}')
                try:
                    os.startfile(url)
                    logging.info('加入会议协议调用成功')
                except Exception as e:
                    logging.error(f'os.startfile 失败: {e}, 尝试 webbrowser.open')
                    try:
                        webbrowser.open(url)
                    except Exception as e2:
                        error_msg = f'浏览器打开失败，无法加入会议: {e2}'
                        logging.error(error_msg)
            elif action == 'create':
                logging.info(f'启动腾讯会议 exe: {wemeet_path}')
                try:
                    subprocess.Popen([wemeet_path])
                    logging.info('腾讯会议已启动，准备自动点击快速会议')
                    threading.Thread(target=click_quick_meeting, args=(task_id,), daemon=True).start()
                except Exception as e:
                    error_msg = f'启动腾讯会议失败: {e}'
                    logging.error(error_msg)
        else:
            logging.warning(f'[Agent] 未识别的指令: {command}')
            error_msg = _build_error_hint(command)

    except Exception as e:
        error_msg = str(e)
        logging.error(f'任务执行异常: {error_msg}', exc_info=True)

    time.sleep(2)

    end_time = time.time()
    execution_time = round(end_time - start_time, 2)
    _set_exec_time(execution_time)

    final_status = 'failed' if error_msg else 'success'
    _set_status(final_status)

    if error_msg:
        _set_error(error_msg)
        logging.info(f'[Agent] 任务失败: {error_msg}')
    else:
        logging.info(f'[Agent] 任务完成')

    # 写入任务日志文件
    save_task_log({
        'task_id': task_id,
        'command': command,
        'start_time': datetime.fromtimestamp(start_time).strftime('%Y-%m-%d %H:%M:%S'),
        'end_time': datetime.fromtimestamp(end_time).strftime('%Y-%m-%d %H:%M:%S'),
        'execution_time': execution_time,
        'status': final_status,
        'error_message': error_msg,
    })


@app.route("/", methods=["GET"])
def index():
    html_path = os.path.join(FRONTEND_DIR, 'index.html')
    if os.path.exists(html_path):
        return send_file(html_path)
    return jsonify({"status": "running"})


@app.route("/task", methods=["POST"])
def create_task():
    data = request.get_json()
    task_id = str(uuid.uuid4())
    with _tasks_lock:
        tasks[task_id] = {
            "command": data.get("command"),
            "status": "pending"
        }
    t = threading.Thread(target=run_agent, args=(task_id,), daemon=True)
    t.start()
    return jsonify({"task_id": task_id, "status": "pending"}), 201


@app.route("/task/<task_id>", methods=["GET"])
def get_task(task_id):
    with _tasks_lock:
        if task_id not in tasks:
            return jsonify({"error": "任务不存在"}), 404
        task = tasks[task_id]
        result = {
            "task_id": task_id,
            "command": task["command"],
            "status": task["status"]
        }
        for key in ['execution_time', 'error_message', 'meeting_info']:
            if key in task:
                result[key] = task[key]
    return jsonify(result)


def _dashboard_from_logs():
    """从 task_log.json 读取统计数据，持久化保存"""
    logs = load_task_logs()
    total = len(logs)
    success = sum(1 for l in logs if l.get('status') == 'success')
    failed = sum(1 for l in logs if l.get('status') == 'failed')
    times = [l['execution_time'] for l in logs if l.get('execution_time') is not None]
    avg_time = round(sum(times) / len(times), 2) if times else 0
    recent_logs = logs[-10:]
    recent_logs.reverse()
    recent = []
    for l in recent_logs:
        recent.append({
            'task_id': l.get('task_id', '')[:8],
            'command': l.get('command', ''),
            'status': l.get('status', ''),
            'execution_time': l.get('execution_time'),
            'error_message': l.get('error_message'),
        })
    return {'total': total, 'success': success, 'failed': failed, 'avg_time': avg_time, 'recent': recent}


@app.route("/dashboard/api", methods=["GET"])
def dashboard_api():
    return jsonify(_dashboard_from_logs())


@app.route("/dashboard", methods=["GET"])
def dashboard():
    html_path = os.path.join(FRONTEND_DIR, 'dashboard.html')
    if os.path.exists(html_path):
        return send_file(html_path)
    return jsonify({"error": "dashboard.html not found"}), 404


# 前端静态资源（logo 等）
@app.route("/logo.png")
def frontend_static():
    file_path = os.path.join(FRONTEND_DIR, 'logo.png')
    if os.path.exists(file_path):
        return send_file(file_path)
    return jsonify({"error": "not found"}), 404


@app.route("/logs/api", methods=["GET"])
def logs_api():
    logs = load_task_logs()
    # 返回最近 50 条，倒序
    recent = logs[-50:]
    recent.reverse()
    return jsonify(recent)


@app.route("/sync", methods=["GET"])
def sync_api():
    """合并接口：一次返回任务状态 + 统计 + 隧道地址，减少手机端请求次数"""
    result = {}

    # 1) 当前任务状态
    tid = request.args.get('task_id')
    if tid:
        with _tasks_lock:
            if tid in tasks:
                t = tasks[tid]
                task_data = {
                    'task_id': tid, 'command': t['command'], 'status': t['status']
                }
                for key in ['execution_time', 'error_message', 'meeting_info']:
                    if key in t:
                        task_data[key] = t[key]
                result['task'] = task_data

    # 2) 统计数据（从持久化日志读取）
    result['dashboard'] = _dashboard_from_logs()

    # 3) 隧道地址
    local_ip = _get_local_ip()
    public_url = get_tunnel_url()
    result['tunnel'] = {
        'local_url': f'http://{local_ip}:5000',
        'public_url': public_url,
        'public_enabled': bool(public_url),
    }

    return jsonify(result)


@app.route("/tunnel/api", methods=["GET"])
def tunnel_api():
    local_ip = _get_local_ip()
    local_url = f'http://{local_ip}:5000'
    public_url = get_tunnel_url()
    return jsonify({
        "local_url": local_url,
        "public_url": public_url,
        "public_enabled": bool(public_url),
    })


if __name__ == "__main__":
    # 预缓存本地IP，避免首次 /sync 阻塞2秒
    _get_local_ip()
    logging.info(f'本地IP: {_local_ip_cache}')
    # 启动 Cloudflare Tunnel 内网穿透（后台线程）
    threading.Thread(target=start_cloudflared, args=(5000,), daemon=True).start()
    app.run(host="0.0.0.0", port=5000, debug=True, use_reloader=False, threaded=True)