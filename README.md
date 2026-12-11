# QQ Homework MCP

让小智语音设备或支持 MCP 的 AI 助手，按需查询 QQ 班级群中老师发布的原生“班级作业”。家长在网页扫码登录一次，服务在自己的服务器上保存登录态；孩子之后可以直接问设备“今天老师布置了什么作业”，由助手调用工具查询，再用语音回答。

## 为什么做这个项目

通用模型不知道老师当天布置了什么作业，而每天人工复制到知识库又需要持续维护。本项目把 QQ 原生班级作业变成模型可以调用的只读工具，让助手回答时有实际查询结果作为依据。它面向家庭自建部署，当前只支持一个 QQ 账号、一个班级群；登录账号必须已加入该群，并有权限查看作业。

典型场景包括查看最近的作业、查询某天发布的作业，以及根据列表中的作业 ID 读取详细要求。例如：

- “查一下今天老师布置了什么作业。”
- “昨天发布了哪些作业？”
- “把刚才那份作业的详细要求念给我听。”

这些语句交给小智或其它助手理解，再由助手选择工具调用。项目本身不运行语言模型，不需要配置模型 API Key；语音识别、对话理解和播报由接入的助手平台负责，其账号、额度和费用按该平台规则计算。

## 适用环境与选型理由

本项目适合这样的家庭场景：老师使用 QQ 原生“班级作业”，家长账号已加入班级群，家里有可持续运行 Docker 的 Linux 服务器或 NAS，希望孩子直接通过小智语音查询，不想每天手动复制要求，也不想专门留一台电脑运行桌面 QQ。当前配置面向单账号、单班级；Compose 复用已有 Traefik，管理页和外部 MCP 使用 HTTPS。

不要求家长是群主，不需要老师邀请机器人或改变布置作业的习惯；只需当前账号本来就有原生作业查看权限。如果老师主要在普通聊天中布置作业，或家庭需要多班级管理、自动待办和图片识别，应优先评估其他方案，不能仅依靠本项目。

### 相较于其他路线的长处

| 对比路线 | 本项目在上述环境中的长处 | 其他路线更合适的情况 |
|---|---|---|
| 手动复制到知识库 | 询问时直接查询原生记录，省去每天录入、维护副本和手工更新的工作 | 数据来源混杂，且家长愿意审核后统一录入 |
| QQ 官方机器人 | 使用已有家长账号的原生作业查看权限，不依赖群主加机器人或授予全量群消息权限 | 能获群主配合，重点接收后续普通群消息；机器人消息事件不能据此视为原生作业接口 |
| 桌面 QQ＋OneBot/MCP，例如 qq-file-mcp | 无需在服务器维持桌面 QQ、客户端注入或独立个人 QQ 消息会话；适合无桌面的长期部署 | 需要群消息检索、群文件下载、历史答案和老师评语等更广能力 |
| 群消息整理，例如 notice-hub | 原生作业标题、正文、发布日期直接来自接口，无需先从闲聊中判断哪条是作业；本服务不额外调用模型 | 需要通知收件箱、截止日期抽取、待办、日历和摘要 |
| 聊天记录导出，例如 qq-chat-exporter | 提供面向助手的作业查询工具和小智桥接，无需先导出记录再搭建查询入口 | 重点是聊天归档、媒体下载和历史留存 |

对比依据为各项目公开文档及本项目当前实现，不代表对其他项目做过相同环境的性能或稳定性测试。参考：[qq-file-mcp](https://github.com/HJLiyu/qq-file-mcp)、[notice-hub](https://github.com/ExpertKT/notice-hub)、[qq-chat-exporter](https://github.com/shuakami/qq-chat-exporter)、[官方机器人群消息接入说明（AstrBot）](https://github.com/AstrBotDevs/AstrBot/blob/master/docs/zh/platform/qqofficial/websockets.md)。

### 哪些价值难以由单一现成方案直接替代

没有任何一个模块在技术上不可替代。本项目的价值在于把以下能力集中在同一套小型部署里：**原生班级作业读取、无桌面扫码登录与安全重登、标准 HTTP MCP、小智出站桥接、Bark/Webhook 登录状态通知**。家长维护一套服务，即可让孩子按日期语音查询老师要求；设备不需要为此刷固件，作业服务也不需要额外配置模型 API Key。

现有替代路线各有更强的部分，但在上述环境下直接替换，通常意味着重新准备 QQ 客户端运行环境、协调群主权限，或补齐 MCP、小智桥接和重登维护。这是本项目的集成优势与替换成本，不是独占能力或永久稳定保证：读取仍依赖腾讯内部接口，登录可能失效，群聊天中的要求仍会遗漏。

## 实际使用截图

以下为用户提供的实际使用画面，包含示例作业原文与对话日期，不含登录二维码或访问令牌。截图展示可见结果；它们不是完整的工具调用日志，不能单凭对话画面证明每次回答都重新查询了工具。

### 家长端：检查连接与预览原文

管理页显示作业连接可用，并读取最近两份作业供家长与手机 QQ 核对。页面中的“等待操作”是扫码流程当前空闲，不代表已有作业连接失效；已有连接可用时无需重新扫码。

![管理页显示作业连接可用，并预览语文和数学原生作业](docs/images/admin-homework.png)

### 孩子端：通过小智追问不同日期的作业

小智对话记录展示了“昨天的作业”“前天的呢”“周一的作业是什么”的连续查询，以及按科目组织的回答。自然语言理解和回答由小智平台负责，本项目提供作业数据；相对日期应按实际对话当天的北京时间解释，不能把截图日期当作当前日期。

![小智对话记录展示按昨天、前天和周一询问作业的回答](docs/images/xiaozhi-homework-conversation.png)

这些画面补充了实际使用反馈，不代表图片 OCR、普通群消息读取、全部日期覆盖或长期稳定性已经验收。正式使用仍建议抽查老师原文，并要求助手在查询失败或没有记录时明确说明。

## 它如何工作

1. 家长部署服务，设置群号、MCP 访问令牌及独立管理密码。
2. 打开 `/admin`，用已加入班级群的手机 QQ 扫码确认。服务验证能读取班级作业后，将 Cookie 保存在私有持久化卷中；不需要提供 QQ 密码，也不需要在服务器运行 QQ 客户端、桌面或浏览器。
3. 将 `/mcp` 接入支持 Streamable HTTP 的客户端；使用小智时，启用配套桥接容器，由它主动连接小智控制台提供的 WebSocket MCP 接入点。
4. 用户询问作业，助手调用工具，服务实时读取腾讯作业接口，返回老师原文、发布时间、科目和附件信息，再由助手组织回答。
5. 腾讯登录态失效后，家长回到管理页重新扫码。可选 Bark 或通用 Webhook 通知用于提示重新登录，不保证一次登录永久有效。

小智设备无需为此重新刷固件。桥接通过容器内网访问作业服务，再向小智建立出站连接，不依赖作业服务的公网入站端口映射；只有管理页和外部 HTTP MCP 客户端需要使用实际公开的 HTTPS 地址。

## 包含哪些功能

| 功能 | 用途 |
|---|---|
| 只读作业查询 | 分页列出作业、获取单份详情、按北京时间的发布日期查询 |
| 标准远程 MCP | 通过 `/mcp` 暴露三个工具，使用独立 Bearer 令牌认证 |
| 小智桥接 | 将现有 HTTP MCP 接到小智 WebSocket 接入点，可在 Compose 中按需启用 |
| 网页登录管理 | 首次扫码、登录检查、失效后重新扫码；新凭据验证成功前保留原登录态 |
| 作业预览 | 在管理页读取最近两份作业，方便与手机 QQ 对照 |
| 登录状态通知 | 可选自建 Bark 或通用 Webhook，定期检查并通知登录失效和恢复，提供测试推送按钮 |
| Docker Compose 部署 | 非 root 运行、持久化保存登录态，通过已有 Traefik 发布 HTTPS |

`/admin` 供家长管理，使用管理密码；`/mcp` 供助手调用，使用 MCP 令牌。两套认证独立，MCP 客户端不需要也不应得到 QQ Cookie。启用小智后，工具返回的作业内容会交给小智云端处理。

## 当前覆盖范围与限制

- **只读取 QQ 原生“班级作业”。** 老师直接发在普通群聊天里的作业不会被读取；这部分接入暂缓，当前可能漏掉作业。
- **只查询，不提交或修改。** 不代交作业，不向 QQ 群发消息，不追踪孩子实际完成情况。
- **不是图片识题工具。** 附件仅返回元信息和原始链接，不下载图片、不做 OCR，也不保证助手能访问需登录或已过期的链接。
- **按询问查询，不主动播报。** 没有新作业推送、每日定时提醒、自动知识库同步；Bark/Webhook 通知的是登录状态，不是新作业。
- **日期是发布日期。** “今天的作业”指今天发布的记录，不代表今天截止或今天仍需完成的所有任务；查询为空也不能证明老师没有布置作业。
- **依赖腾讯内部接口。** 没有公开稳定性承诺，接口、登录风控或权限变化可能导致服务不可用；失效时可能需要重新扫码。

首次接入请先在管理页预览作业，再确认小智后台连接在线且显示三个工具，最后通过设备语音查询并与手机 QQ 核对。容器运行、WebSocket 建立和端到端查询成功是不同的检查阶段。

## MCP 工具

远程 Streamable HTTP MCP 地址：`/mcp`。所有请求必须携带 `Authorization: Bearer <MCP_TOKEN>`。

| 工具 | 参数 | 返回 |
|---|---|---|
| `list_homework` | `page=1`, `page_size=10`（最大20） | 该账号可见的作业、科目、发布时间、原文、附件链接、下一页 |
| `get_homework` | `homework_id` | 最新详情及 QQ 提交状态 |
| `get_homework_by_date` | `date=YYYY-MM-DD` | 中国时区该发布日期的作业详情及查询完整性 |

日期指发布日期，不是截止日期。按日期查询最多扫描400条；达到上限返回 `complete=false`，更早记录用分页查询。没有匹配记录不代表老师明确说没有作业。QQ 提交状态不代表孩子现实中完成情况。

仅返回附件元信息和原始链接；链接可能过期或另需登录，尚未验证附件下载。不包含 OCR、提交作业、定时同步或知识库写入。可选小智 WebSocket 桥接见下文。

## Docker Compose 部署

在本目录复制 [.env.example](.env.example)，再设置私有权限：

```bash
cp .env.example .env
```

```bash
chmod 600 .env
```

编辑 `.env`，填入实际群号、随机令牌和独立管理密码；示例中的必填项留空，未填写会阻止启动。不要提交或分享真实 `.env`：

```dotenv
QQ_GROUP_ID=填写数字群号
MCP_TOKEN=填写至少32字符的随机令牌
ADMIN_PASSWORD=填写独立的至少16字符管理密码
```

Compose 通过已有 Traefik 发布 HTTPS，不映射宿主机端口。在 `.env` 中另外填写：

```dotenv
APP_DOMAIN=homework.example.com
TRAEFIK_NETWORK=traefik-net
TRAEFIK_ENTRYPOINT=websecure
```

域名填写纯主机名，不带协议、端口或路径，DNS 指向 Traefik。默认加入已有外部网络 `traefik-net`，Traefik 必须启用 Docker provider 并加入相同网络。`TRAEFIK_ENTRYPOINT` 必须与 `traefik.yml` 中监听容器443端口的入口名称一致，`websecure` 只是默认值，不能由端口映射推断。

Compose 保留 `tls: "true"`，不配置证书解析器，沿用 Traefik 已通过 file provider 加载的 acme.sh 证书。仅挂载证书文件不足以加载证书；证书必须已在 Traefik 动态 TLS 配置中声明，并覆盖应用域名。本应用不修改或重启 Traefik，HTTP 到 HTTPS 的跳转沿用已有配置。

现有 Traefik 为宿主机 `444:443` 映射：直接访问服务器时使用 `https://该域名:444/admin`，MCP 地址为 `https://该域名:444/mcp`，`ADMIN_URL` 也应带 `:444`。若路由器已将公网443转发到宿主机444，公网地址则无需端口。管理入口是 `/admin`，不要只打开 `/`。

### 更新已有部署

在应用仓库执行 `git pull` 后，保留原 `.env` 和卷内登录态，不要重新复制示例覆盖凭据。将 `.env` 中 `TRAEFIK_NETWORK` 改为 `traefik-net`，核对入口名称并按实际端口更新 `ADMIN_URL`；旧的 `TRAEFIK_CERTRESOLVER` 可移除。然后执行下面的 `docker compose up -d --build` 重建应用，会短暂中断查询，但保留命名卷中的登录态；需要回退时切回旧提交重建，勿删除卷。

若仍返回404，先核对实际访问地址、域名标签与入口名称，再查看 Traefik 路由加载日志。网络或后端连接问题通常表现为502/504，不能仅凭404认定是证书问题。

构建时若 pip 报 `No matching distribution`，先区分版本/平台不兼容与索引网络故障，不要直接降级。已验证 `pydantic_core==2.50.5` 存在 Python3.13/Linux x86_64 wheel。访问 PyPI 不完整时，可在原 `.env` 增加 `PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple`，然后重新构建；两个服务都使用该构建参数，默认仍为 PyPI，保留 HTTPS 校验。镜像源能看到依赖下载请求，不要填写含凭据的源地址；如镜像缺少锁定版本，可移除此配置恢复 PyPI。pip 单次网络超时60秒、重试5次，故障时构建耗时可能增加。

生成随机令牌：

```bash
python3 -c 'import secrets; print(secrets.token_urlsafe(32))'
```

构建并启动：

```bash
docker compose up -d --build
```

服务使用 UID 10001 运行，凭据保存在命名卷 `qq-state` 的 `/data` 中。首次初始化卷由镜像设置目录属主。保持单实例、单 Uvicorn worker，避免多个进程同时写同一份登录态；不要执行 `docker compose down -v`，该命令会删除登录态。

## 网页首次登录与重新登录

打开 `https://你的域名/admin`，浏览器弹出认证框，用户名为 `admin`，密码为 `ADMIN_PASSWORD`。管理密码与 MCP 令牌独立，MCP 令牌不能访问管理页。必须经 HTTPS 或可信本机/SSH 隧道访问，Basic 认证本身不加密密码。

点击“检查连接”查看当前状态，再点击“生成登录二维码”，用已加入班级群的手机 QQ 扫描并确认。页面自动显示等待扫码、等待手机确认、验证中、成功或过期。过期后点击重新生成。新凭据先验证能否读取配置好的班级群，成功后原子替换正式凭据；失败保留原凭据，成功后无需重启服务。二维码不缓存、不提供匿名访问，成功或过期后停止展示。

管理页的“预览最新作业”会实时读取最新两份详情，展示标题、发布时间、老师原文和附件数量，可与手机QQ核对；不会自动下载附件。“测试推送”向已配置的 Bark/Webhook 发送一条 `notification.test` 测试消息，Bark 标题为“QQ 作业推送测试”，点击打开管理页。它不改变登录通知的去重记录，失败不会排入定时重试；提示成功只代表接收服务确认，不代表手机已收到。两个操作均需管理认证和写入请求防护，不向未登录用户开放。

同一时刻只允许一个登录流程；网页与命令行共用文件锁。刷新页面会继续显示服务端正在进行的扫码，服务重启则需重新生成尚未完成的二维码。页面状态是最近检查结果；配置 Webhook 后还会后台定时检查。非 Compose 运行时若未配置 `ADMIN_PASSWORD`，管理页关闭（404）。管理操作需自定义请求头且不开放跨域访问；浏览器原生密码框用于认证，建议通过反向代理限制管理路径的来源和失败尝试频率。

## 登录状态 Webhook（可选）

Bark 与通用 Webhook 二选一。两者都未配置时不发送通知，也不启动定时检查。

### Bark 自建服务器

在 `.env` 配置服务器根地址（可以含部署前缀，但不要加设备 Key 或 `/push`），应用自动调用其 `/push` 接口：

```dotenv
BARK_SERVER_URL=https://你的Bark服务器
BARK_DEVICE_KEY=你的设备Key
ADMIN_URL=https://你的管理域名/admin
LOGIN_CHECK_INTERVAL=3600
```

同时配置独立的 `ADMIN_PASSWORD`；`WEBHOOK_URL` 留空。标题分别是“QQ 作业需要重新登录”和“QQ 作业已恢复”，通知归入“QQ 作业”分组，点击打开管理页。设备 Key 仅作为 Bark JSON 请求字段发送，不写进事件记录。公网使用HTTPS。

沿用下面的定时检查、状态去重和失败重试规则；Bark 需要 HTTP 2xx 且响应 JSON 的 `code=200` 才确认成功。Bark 未提供本应用事件ID的去重保证：若手机已收到而响应丢失，重试可能重复推送。未添加二维码、铃声或其它额外选项。

接口依据：[Bark 官方 API V2](https://github.com/Finb/bark-server/blob/master/docs/API_V2.md)。已用本地HTTP接收端验证请求字段、业务失败重试和恢复消息，未连接实际 Bark/APNs。

### 通用 Webhook

在 `.env` 增加以下配置：

```dotenv
WEBHOOK_URL=https://你的接收服务/hooks/login
ADMIN_URL=https://你的管理域名/admin
WEBHOOK_TOKEN=可选的接收端Bearer令牌
LOGIN_CHECK_INTERVAL=3600
```

配置 Webhook 时须同时配置 `ADMIN_PASSWORD` 和 `ADMIN_URL`。默认启动后立即检查，之后每小时只读查询一条作业；检查间隔最少60秒。网页重登验证成功会立即唤醒检查，命令行重登在下一次周期发现。MCP 查询本身不直接触发通知，失效检测最长延迟约一个检查周期加请求耗时。网络异常不判为登录失效。

通用 JSON POST，`Content-Type: application/json`；设置 `WEBHOOK_TOKEN` 时附带 `Authorization: Bearer ...`。接收端需返回2xx，不跟随重定向。公网使用 HTTPS；支持 HTTP 以便内网和本地测试。配置中的带令牌 Webhook 地址也应视为秘密。

```json
{
  "id": "稳定的事件UUID",
  "event": "login.required",
  "status": "login_required",
  "occurred_at": "2026-12-10T08:00:00+00:00",
  "admin_url": "https://你的管理域名/admin",
  "message": "QQ 作业服务需要重新登录，请打开管理页扫码。"
}
```

恢复事件为 `login.restored`，状态为 `ready`。首次启动连接正常时不发恢复通知；首次即缺登录态会发失效通知。发送成功后，同一状态不重复通知；状态与待发事件持久化在 `/data/notifications.json`，重启保留。投递失败在下一检查周期重试，同一事件沿用 `id`；接收端按 `id` 去重，应对接收成功但响应丢失的情况。如果投递前状态已经恢复，过时的失效事件会撤销。状态未知时暂不发送，待下次确认。此机制只保留当前状态通知，不是完整历史事件队列。

通知不含二维码、作业内容、QQ凭据或管理密码。将管理页链接交给通知接收端是配置启用后的预期行为。这里是普通 JSON Webhook，企业微信、钉钉、飞书的专用消息结构需由接收端转换，不能直接保证兼容。

已使用本地 HTTP 接收端验证503重试、2xx确认、跨重启去重、恢复事件及Bearer头；未向任何外部通知平台发送测试消息。

### 命令行备用登录

首次登录，在一个终端执行并保持运行：

```bash
docker compose exec homework python admin.py login
```

在另一个终端复制刚生成的二维码：

```bash
docker compose cp homework:/data/login-qr.png ./login-qr.png
```

将原始 PNG 安全地传回自己的设备查看，用已加入班级群的手机 QQ 扫描并确认。二维码有效期短，先准备好文件传输通道。管理命令轮询最长180秒，成功输出 `login_callback_success`；过期后重新运行 `login`，重新复制图片。二维码不通过公网匿名地址暴露。

读取检查：

```bash
docker compose exec homework python admin.py check
```

容器正常重启后从卷中读取凭据，不需要每次重新扫码。腾讯判定凭据失效时，MCP 返回 `LOGIN_REQUIRED`，由管理员重复上述扫码步骤。尚无自动恢复保证。

Compose 通过 Traefik 外部网络转发到容器8000端口，不发布宿主机端口。Traefik 应保留 Authorization 请求头，不对管理页和MCP响应启用缓存，并设置合理请求超时（日期扫描可能较慢）。不要把 QQ Cookie 发给 MCP 客户端。

通用 MCP 客户端配置示例（具体配置格式取决于客户端）：

```json
{
  "mcpServers": {
    "qq-homework": {
      "url": "https://YOUR_DOMAIN/mcp",
      "headers": {"Authorization": "Bearer YOUR_TOKEN"}
    }
  }
}
```

## 小智 MCP 桥接（可选）

现有 HTTP MCP 保持不变。`xiaozhi-bridge` 容器主动连接小智的 WebSocket MCP 接入点，将 JSON-RPC 消息转发到 `http://homework:8000/mcp`，携带现有 `MCP_TOKEN`；不挂载 QQ 登录卷，不需要固件更新或新增公网端口。连接方向参照[小智 MCP 示例](https://github.com/78/mcp-calculator)。本服务固定 JSON 响应、无会话 HTTP 模式，桥接只适配这一模式，不是通用 SSE/有状态 MCP 代理。

1. 在小智控制台对应智能体的 MCP 接入点获取完整 `wss://` 地址。
2. 在原 `.env` 增加下面两项，不覆盖原有凭据或卷配置。`COMPOSE_PROFILES=xiaozhi` 让普通 `docker compose up` 默认包含桥接；只填写端点不会启用桥接：

```dotenv
COMPOSE_PROFILES=xiaozhi
XIAOZHI_MCP_ENDPOINT=wss://填写控制台提供的完整地址
```

地址通常含令牌，视同密码，保持 `.env` 为0600，不提交、不截图分享。启用后，工具返回的作业原文会交给小智云端处理；QQ Cookie 和管理密码不会交给桥接。

3. 在仓库目录构建并启动（会重建应用镜像并可能短暂中断查询，保留原有登录卷；镜像构建安装固定版本 WebSocket 依赖）：

```bash
docker compose up -d --build
```

日常启动无需重新构建：

```bash
docker compose up -d
```

拉取涉及源码、Dockerfile 或依赖的更新后，再使用带 `--build` 的命令。若只需首次补启动桥接，保留正在运行的作业服务，可单独执行：

```bash
docker compose up -d --build --no-deps xiaozhi-bridge
```

`--no-deps` 仅用于上述单独启动场景，不必每次使用。若未配置 `COMPOSE_PROFILES`，可临时使用 `--profile xiaozhi` 启动整套服务。服务器若要求 Docker 管理权限，在这些命令前加 `sudo`；无需因此修改 Docker socket 权限。

4. 查看全部容器（应包含 `homework` 和 `xiaozhi-bridge`）及桥接日志：

```bash
docker compose ps -a
```


```bash
docker compose logs --tail=30 xiaozhi-bridge
```

`Xiaozhi WebSocket connected` 仅代表 WebSocket 建立，不代表工具调用成功；还需在小智控制台看到三个作业工具，并语音询问“今天老师布置了什么作业”，与手机 QQ 对照。断线或 HTTP 查询失败会关闭连接，1～60秒退避重连。日志不输出端点地址、认证头、作业内容或异常正文。未填/无效端点会阻止桥接运行，不影响独立作业服务。

桥接成功创建后使用 `restart: unless-stopped`，通常随 Docker/服务器重启自动恢复；手动停止后不会自行恢复。未配置 `COMPOSE_PROFILES` 时默认只启动作业服务。要停用桥接，先移除或注释 `.env` 中的 `COMPOSE_PROFILES=xiaozhi`，再明确停止现有容器（只移除 profile 不会停止已运行容器）：

```bash
docker compose --profile xiaozhi stop xiaozhi-bridge
```

停止桥接不会删除登录态或中断管理页/HTTP MCP。不要使用 `down -v`。桥接与应用加入同一已有 Docker 网络，通过服务名访问；不要把多套同名 `homework` 服务放在同一共享网络。

建议给小智增加规则：询问作业时先查工具；日期按北京时间的发布日期理解；查询为空不等于没有作业；QQ 提交状态不等于实际完成。当前不覆盖普通群消息中的作业、不做图片 OCR，也不自动定时播报。

本地检查覆盖真实 WebSocket→HTTP 请求/响应、Bearer 头和通知无响应行为；小智真实端点、Docker 镜像及语音端到端接入尚未实测。

## 本地运行

Python 3.13（Docker使用相同版本），本目录执行：

```bash
python3 -m venv .venv
```

```bash
.venv/bin/pip install -r requirements.txt
```

设置 `QQ_GROUP_ID`、`MCP_TOKEN` 和 `QQ_STATE_DIR` 环境变量。`QQ_STATE_DIR` 应指向私有绝对路径；本地已有有效 Cookie 时可以直接指向它。

```bash
.venv/bin/uvicorn app:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log
```

管理命令也使用同一组环境变量：

```bash
.venv/bin/python admin.py login
```

```bash
.venv/bin/python admin.py check
```

测试（本目录执行）：

```bash
.venv/bin/python -m unittest test_app
```

## 验证状态与限制

2026-12-10 本地验证：纯 HTTP 扫码成功；保存 Cookie 后两个独立进程读取成功；真实列表、详情和分页成功；通过 ASGI HTTP MCP 请求完成 initialize、tools/list，以及三个工具的真实 QQ 查询，发布日期查询得到预期两份作业。原有5项自动测试通过，覆盖鉴权、协议工具调用、缺登录态、空分页、日期扫描限制及附件字段保留。新增网页重登后共8项测试通过，补充管理认证隔离、写入请求防护、登录互斥、过期状态、候选凭据验证失败保护及成功替换。网页真实扫码和浏览器交互尚未实测。

本机 Docker daemon 未运行，未做镜像构建、Linux容器、真实网络监听及服务器部署测试；没有启动或修改现有服务器。跨天有效期、跨IP使用、附件下载和失效自动恢复尚未验证。内部接口没有腾讯公开稳定性承诺。依赖固定于 requirements.txt；构建时只复制应用源码，不复制本地凭据和虚拟环境。
