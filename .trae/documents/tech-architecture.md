# 技术架构文档 - lobster_brain_demo

## 1. 架构设计

```mermaid
flowchart TB
    subgraph 项目结构
        A[backend/] --> A1[Flask 应用]
        B[frontend/]
        C[agent/]
    end
    
    A1 --> D[GET / 健康检查接口]
```

## 2. 技术选型

| 类别 | 技术方案 | 版本 |
|------|----------|------|
| 后端框架 | Flask | 最新稳定版 |
| Python 版本 | Python 3.x | 3.8+ |

## 3. 目录结构

```
lobster_brain_demo/
├── backend/
│   ├── app.py          # Flask 主应用入口
│   └── requirements.txt # Python 依赖
├── frontend/           # 前端预留目录
└── agent/              # Agent 模块预留目录
```

## 4. 路由定义

| 路由 | 方法 | 用途 | 返回格式 |
|------|------|------|----------|
| `/` | GET | 服务健康检查 | JSON: `{"status":"running"}` |

## 5. API 定义

### 5.1 GET /

**请求**：无参数

**响应**：
```json
{
  "status": "running"
}
```

**响应头**：Content-Type: application/json

## 6. 依赖清单 (requirements.txt)

- Flask — Web 框架
