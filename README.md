# 会员空间平台 · 播客托管模式开关（S6-POD-037）

站点级 `podcast_hosting_mode`（`self_hosted` / `external_hosted`）的后端开关：配置表与迁移、
模式解析、切换接口与审计、以及播放链接 / 稳定音频外链 / Feed / 节目详情四个接口的模式分支。

- 技术栈：Python 3.11、FastAPI、SQLAlchemy 2、Alembic、PostgreSQL 16、Redis（可选）
- 本仓库是一个可独立运行的最小服务模块，不包含客户系统其余部分

## 1. 目录

```
app/
  config.py            环境变量读取（唯一配置入口）
  db.py                engine / session 装配，支持非 public schema
  models.py            podcast_settings / episodes / distributions / audio_assets / audit_logs
  iam.py               S2-IAM 对接点（当前为接口桩）
  audit.py             审计写入
  cache.py             模式缓存（Redis 或进程内 TTL）
  security.py          播放链接 HMAC 签名与校验
  services/hosting.py  模式解析、播放许可、外链选择、小程序白名单
  services/switching.py 切换用例（校验、强制、审计、缓存失效）
  api/public.py        播放链接 / 稳定外链 / 详情 / Feed
  api/admin.py         读设置 / 切换托管模式
alembic/versions/0001_podcast_hosting.py
tests/                 4 条 AC 的用例 + 解析/缓存/隔离用例
docs/checks/           AC 证据脚本与机器可读日志
```

## 2. 运行环境

- Python 3.11+（本机实测 3.11.9）
- PostgreSQL 16（实测 16.16）。`gen_random_uuid()` 为内置函数，无需额外扩展。
- Redis 可选。设置 `REDIS_URL` 时站点模式缓存走 Redis，未设置时使用进程内 TTL 缓存。

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements-dev.txt
```

## 3. 环境变量

全部配置与密钥只从环境变量读取，仓库内不含任何凭据。参考 `.env.example`。

| 变量 | 必填 | 说明 |
| --- | --- | --- |
| `DATABASE_URL` | 是 | SQLAlchemy URL，形如 `postgresql+psycopg://USER:PASSWORD@HOST:PORT/DB` |
| `PODCAST_DB_SCHEMA` | 否 | 业务表所在 schema，默认 `public`；非 public 时迁移会先建 schema |
| `PODCAST_PLAY_SIGNING_KEY` | 是 | 播放链接签名密钥 |
| `PODCAST_PLAY_LINK_TTL_SECONDS` | 否 | 播放链接有效期，默认 900 |
| `PODCAST_AUDIO_CDN_BASE` | 否 | 音频基址，仅拼接返回 URL，不发起外呼 |
| `PODCAST_MODE_CACHE_TTL_SECONDS` | 否 | 站点模式缓存 TTL，默认 30 |
| `REDIS_URL` | 否 | 配置后模式缓存走 Redis |

## 4. 迁移

```bash
# 独立 schema 请先建库再 upgrade；env.py 也会在 upgrade 时补建 schema
.venv/Scripts/alembic upgrade head
```

迁移创建 5 张表：`podcast_settings`、`podcast_episodes`、`podcast_distributions`、
`podcast_audio_assets`、`audit_logs`。业务表统一含 `id(UUID)`、`org_id`、`site_id`、
`created_at`、`created_by`、`updated_at`、`deleted_at`。`podcast_settings` 上有
`(site_id) WHERE deleted_at IS NULL` 的部分唯一索引，保证每个站点只有一行生效配置。

## 5. 测试

```bash
# DATABASE_URL 指向可用的 PostgreSQL 16 实例；测试会自行创建并清理临时 schema
.venv/Scripts/python -m pytest -q
```

实测结果（见 `docs/checks/pytest.log`）：`31 passed`，退出码 0。

AC 与用例对应：

| AC | 用例 |
| --- | --- |
| AC1 409 / 404 | `tests/test_ac1_external_hosting_blocks_playback.py` |
| AC2 422 + 列表 / force | `tests/test_ac2_switch_requires_live_links.py` |
| AC3 节目级覆盖 | `tests/test_ac3_episode_override_self_hosted.py` |
| AC4 审计 | `tests/test_ac4_switch_audit_log.py` |

机器可读状态日志可用 `docs/checks/collect_ac_evidence.py` 重新生成。

## 6. 接口

公开接口（无需鉴权）：

| 方法 | 路径 | self_hosted | external_hosted |
| --- | --- | --- | --- |
| GET | `/api/public/podcast/episodes/{id}/play` | 200 返回签名播放链接 | 409 `HOSTING_EXTERNAL` |
| GET | `/api/public/podcast/episodes/{id}/audio` | 302 重定向到音频 | 404 `EXTERNAL_AUDIO_HIDDEN` |
| GET | `/api/public/podcast/episodes/{id}` | `play.type=self` | `play.type=external` + 平台名 + 外链 |
| GET | `/api/public/podcast/feed.xml?site_id=` | 404 | 301 到托管平台 Feed；未配置 404 |

管理接口（仅 `podcast_admin`）：

```json
PUT /api/admin/podcast/settings/hosting?site_id=<uuid>
{
  "hosting_mode": "external_hosted",
  "force": false,
  "external_feed_url": "https://feeds.example.test/site-01.xml",
  "platform_priority": ["platform_b", "platform_a"],
  "miniprogram_app_ids": ["wx0000000000000001"],
  "miniprogram_paths": ["pages/episode/index"]
}
```

- 缺少 `podcast_admin` 角色：403 `FORBIDDEN`；未带身份：401 `UNAUTHENTICATED`。
- `self_hosted -> external_hosted` 前逐期检查已发布节目，缺 live 外链时返回 422
  `HOSTING_SWITCH_BLOCKED`，`details.missing_episodes` 列出节目 id / 标题 / 发布时间。
- `force=true` 时跳过该检查，响应 `forced=true` 并回传被跳过的节目 id；
  这些节目详情返回 `play=null` 与 `note="暂不可收听"`。
- 每次被接受的切换请求写入一条 `audit_logs` 记录（`action=podcast.hosting_mode.switch`），
  含 `before_state` / `after_state` / `detail`（是否强制、被跳过的节目、覆盖节目数）。
  被 422 拒绝的请求不写审计。

## 7. 切换步骤（运维视角）

1. 确认每期已发布节目在 `podcast_distributions` 都有 `status=live` 且 `external_url` 非空的记录。
2. 在托管平台创建 Feed，把地址填入 `external_feed_url`，并把平台名按优先级写入 `platform_priority`。
3. 如需小程序直达，将目标 appId 与页面 path 同时加入白名单字段。
4. 调 `PUT /api/admin/podcast/settings/hosting`，`hosting_mode=external_hosted`。
5. 若返回 422，按 `details.missing_episodes` 补分发后重试；确认业务上可接受部分节目暂不可收听时传 `force=true`。
6. 切回 `self_hosted` 只需把 `hosting_mode` 改回，音频文件始终保留归档，不受模式影响。

## 8. 依赖与对接点

- **S2-IAM（身份、角色与数据范围）**：本仓库用接口桩代替。`app/iam.py` 的 `current_actor()`
  从 `X-Actor-Id` / `X-Actor-Roles` / `X-Org-Id` 请求头构造 `Actor`；接入真实 S2-IAM 时只需把
  这一个函数换成 token 校验并填充 `Actor(actor_id, roles, org_id)`，所有接口都只依赖 `Actor`，
  不需要改动业务代码。
- **外部托管平台**：`podcast_distributions` 由外部平台回写，本模块只读取 `status=live` 的记录，
  不调用任何第三方接口，也没有引入向境外发送数据的 SDK。
- **Redis**：可选依赖，仅用于站点模式缓存；切换成功即失效该站点缓存键。

## 9. 边界

- 不包含播客上传、转码、分发拉取等上下游工单的逻辑。
- 托管平台 Feed 只做 301 跳转，不在本服务内抓取或代理内容。
- 音频对象存储在 external 模式下仍保留，`podcast_audio_assets.archived` 保持为真，仅对外不提供。
- 仓库内所有数据均为虚构测试数据。