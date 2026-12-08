# 龙虾脑 (Lobster Brain)

> 基于自然语言指令的桌面自动化 Agent 演示项目

## 项目简介

龙虾脑是一个轻量级的 Web 应用，用户通过前端输入自然语言指令，后端 Agent 自动识别指令类型并执行对应的桌面自动化操作。当前支持 **B站视频搜索播放** 和 **腾讯会议管理** 两类指令。

## 演示视频

<video controls src="https://raw.githubusercontent.com/Audrey7v2/clawmind/master/docs/clawmind-demo.mp4"></video>

[打开演示视频](https://raw.githubusercontent.com/Audrey7v2/clawmind/master/docs/clawmind-demo.mp4)

## 技术栈

| 类别 | 技术 |
|------|------|
| 后端 | Python 3.8+ / Flask |
| 前端 | HTML / Bootstrap 5 |
| 桌面自动化 | PyAutoGUI / Pyperclip |
| 视频搜索 | B站 WBI 签名 API |
| 会议管理 | 腾讯会议协议 + Win32 API |

## 项目结构

```
lobster_brain_demo/
├── backend/
│   ├── app.py              # Flask 主应用（路由、Agent 逻辑、自动化操作）
│   └── requirements.txt    # Python 依赖
├── frontend/
│   ├── index.html           # 首页（指令输入 + 状态展示 + 统计卡片）
│   └── dashboard.html       # 独立 Dashboard 页面
├── data/
│   ├── app.log              # 应用运行日志
│   └── task_log.json        # 任务执行日志（JSON 格式）
└── .trae/documents/
    ├── prd.md               # 产品需求文档
    └── tech-architecture.md  # 技术架构文档
```

## 启动说明

### 环境要求

- Python 3.8+
- Windows 操作系统（腾讯会议自动化依赖 Win32 API）
- 已安装腾讯会议客户端（可选，仅会议功能需要）

### 安装依赖

```bash
cd backend
pip install -r requirements.txt
```

### 启动服务

```bash
cd backend
python app.py
```

服务启动后访问：

| 地址 | 说明 |
|------|------|
| http://localhost:5000 | 首页（指令输入 + 统计面板） |
| http://localhost:5000/dashboard | 独立 Dashboard 页面 |

## 支持的指令

### 1. B站视频搜索播放

| 指令格式 | 示例 |
|----------|------|
| 搜索《电影名》 | 搜索《哪吒2》 |
| 搜索电影名并播放相关视频 | 搜索哪吒2并播放相关视频 |

**执行流程**：调用 B站搜索 API → 获取第一个视频 BV 号 → 浏览器直接打开视频播放页

### 2. 腾讯会议 - 加入会议

| 指令格式 | 示例 |
|----------|------|
| 加入腾讯会议，会议码xxx | 加入腾讯会议，会议码123456789 |

**执行流程**：调用 wemeet:// 协议 → 腾讯会议客户端自动加入

### 3. 腾讯会议 - 创建会议

| 指令格式 | 示例 |
|----------|------|
| 创建一个腾讯会议 | 创建一个腾讯会议 |

**执行流程**：启动腾讯会议客户端 → 自动点击"快速会议" → 提取会议号和链接

## API 接口

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/` | 首页 |
| POST | `/task` | 创建任务（Body: `{"command": "xxx"}`） |
| GET | `/task/<task_id>` | 查询任务状态 |
| GET | `/dashboard/api` | Dashboard 统计数据 |
| GET | `/dashboard` | Dashboard 页面 |
| GET | `/logs/api` | 任务日志（最近 50 条） |

## 任务状态流转

```
待处理 → 理解中 → 规划中 → 执行中 → 完成/失败
```

## 异常处理

| 场景 | 错误信息 |
|------|----------|
| 无法识别的指令 | 无法识别指令: xxx |
| 腾讯会议未安装 | 腾讯会议未安装 |
| 浏览器打开失败 | 浏览器打开失败: xxx |
| 启动腾讯会议失败 | 启动腾讯会议失败: xxx |
| B站搜索 API 失败 | 回退到搜索页 |

## 日志

- **应用日志**：`data/app.log`，记录所有运行时日志
- **任务日志**：`data/task_log.json`，记录每个任务的完整执行记录（任务内容、开始/结束时间、耗时、状态、错误原因）

## MVP 后续规划

详见 [产品方案文档](docs/product-plan.docx)，主要方向：

1. **指令扩展**：支持更多平台和操作（如打开应用、发送消息、文件管理等）
2. **语音输入**：集成语音识别，支持语音指令
3. **持久化存储**：任务记录和日志写入数据库（SQLite/PostgreSQL）
4. **用户认证**：添加登录和权限管理
5. **多端支持**：移动端适配、桌面客户端
6. **插件系统**：可插拔的指令模块，支持第三方扩展
7. **AI 增强**：接入大语言模型，提升指令理解和执行能力
