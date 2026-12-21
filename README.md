# CDUTETC ACM · DOMjudge 外榜与赛务工具箱

成都理工大学工程技术学院 ACM 集训队的 XCPC 风格公开榜。同步机用 Python 3.9+ 标准库匿名读取 DOMjudge API v4，浏览器只向本站请求 HTML、CSS、JavaScript、本地图标和公开榜单 JSON。无需安装前端工具链、第三方 Python 包或外部字体。

![CDUTETC ACM 普通组模拟榜单](docs/scoreboard.webp)

[本地演示](#先看演示) · [配置比赛](#接入比赛) · [赛前检查](#赛前自检清单) · [云端部署](#部署) · [Pages 演示](#github-pages-与开源检查)

## 启动赛务台

Windows 在项目根目录双击 **start.bat**。Linux 和 macOS 执行 `sh start.sh`。默认启动模拟赛，赛务台、预览页和教师机接收服务均只监听本机。第一次使用可直接打开「机房主控」演练，再到「滚榜与颁奖」试用模拟赛。结束时先关闭官方工具，在终端按 Ctrl+C。

| 使用者 | 入口 | 可以看到什么 |
| --- | --- | --- |
| 观众 | 外榜服务器首页或 `/?contest=reg` | 匿名榜、公开动态和公开公告 |
| 选手 | 本机房教师机投影 | 主控指定的榜单、提交、倒计时、海报或公告 |
| 机房老师 | 专属链接或该机房的 .bat | 仅本机房播放页及公开榜单数据 |
| 工作人员 | 启动器自动打开的本机页面 | 接入、投屏、气球和赛后操作 |
| 颁奖操作员 | 滚榜与颁奖 | 本机调用 ICPC Tools，需 JDK 17+ 和 Resolver 套件 |

**不要分发终端中的赛务台链接**。云端只部署外榜。机房投屏要求教师机能直连主控的局域网端口，主控电脑保持开机。不要将仓库根目录交给通用静态服务器。详见[赛务操作手册](docs/operations.md)。

### 一场比赛的最短流程

1. 打开「接入与部署」，填 DOMjudge 地址，点「测试连接并发现场次」。裸 IP 按 HTTP 连接，HTTPS 请写完整协议。可带端口和子目录。核对排除项和打星组 ID，确认逐笔队列允许公开后才勾选。下载 config.json 留给外榜服务器和下次启动。
2. 点「启动本机同步」。首次完整抓取成功后自动进入实况，按配置间隔重新发现比赛。默认每轮结束等待 15 秒。首次接入会使演示链接和滚榜批次失效，机房先黑屏。当前会话的配置和榜单在独立临时目录，关闭后清理。可在「比赛方案」保存当前设置，或将下载的配置放到项目根目录复用。
3. 打开「机房主控」，在「设置」选择主控的局域网 IPv4 与空闲端口，按教室分别发送启动文件或链接。选场次和教室，点「立即投放」，核对各机房已确认的画面版本。先用「榜单与队列」即可同时显示比赛时钟。
4. 观众外榜按[部署](#部署)独立启动。主控关闭不影响外榜。两边直接匿名读取 DOMjudge，采用相同的配置文件，各自保留一份公开榜单。
5. 在「比赛方案」填入观众外榜根地址，保存版本。返回「现场总览」点「赛前一键体检」，处理异常，核对每间机房的回执与投影。重启后可恢复方案，需重新分发教师机链接。
6. 赛后由主裁导出完整事件流，拖入「滚榜与颁奖」。自动校验通过后，核对场次、参评队伍、名次和奖项，勾选确认并输入比赛 ID。可直接启动正式滚榜或下载最终版 Excel 和 CSV，两项互相独立，彩排可选。缺少最终确认或有名次差异时只能内部复核和彩排，详见[赛后操作](docs/operations.md#赛后滚榜与颁奖)。选手端和观众端均不接收事件流及导出文件。

**私有数据**　方案和素材保存在主控的 `.staff/plans/`，成绩文件由浏览器下载。仅限授权工作人员访问，禁止放到公开目录或提交 Git。

## 项目目录

项目名为 `cdutetc-acm-toolkit`。各项工具集中在 `apps/`，从仓库根目录启动。更换比赛时先改本机 `config.json`，再核对组别、打星规则和奖牌名额。

| 要做的事 | 目录或文件 | 入口 |
| --- | --- | --- |
| 运行观众外榜 | [apps/scoreboard/](apps/scoreboard/) | `sync.py` 同步公开榜，`preview.py` 本机预览。页面在 `web/` 子目录，逐笔队列在 `submissions.py` |
| 调整大屏与轮播 | [apps/display/](apps/display/) | `screen.html`、`screen.js` 和 `screen.css`，通过机房专属链接进入 |
| 管理赛场、气球和公告 | [apps/desk/](apps/desk/) | `start.bat` 或 `sh start.sh`。本机服务在 `server.py`，教室调度在 `presentation.py`，本地同步在 `source.py` |
| 检查事件流与颁奖 | [apps/resolver/](apps/resolver/) | 从赛务台进入“滚榜与颁奖”。`events.py` 重算奖项，`results.py` 生成 Excel 和 CSV，`launcher.py` 启动官方工具，`Verify.java` 校验结果，`sample.py` 提供模拟赛 |
| 维护通用规则 | [apps/rules.py](apps/rules.py) | 外榜和滚榜共用比赛匹配、分组、打星、排名及奖牌计算 |
| 生成配置、制作静态演示 | [tools/](tools/) | `config.html` 和 `pages.py` |
| 部署公开站点 | [deploy/](deploy/) | Nginx、systemd、HTTPS 示例与启动脚本。Compose 文件在根目录 |
| 查看手册、运行测试 | [docs/](docs/) 和 [tests/](tests/) | [赛务操作手册](docs/operations.md) 与 Python 单元测试 |

根目录的 `console.py`、`sync.py`、`preview.py` 保留原命令入口。复制项目时请带上 `apps/`，只复制根目录脚本无法运行。校徽和队徽保存在 `assets/`。原图 `raw/`、运行数据 `data/`、派送记录 `.staff/` 和真实配置 `config.json` 留在本机，均不进发布包。

观众榜单和 Pages 的 `web/` 路径保持不变。云端 Nginx 不再发布 `/screen.html` 和 `/data/screens.json`。原投影设备请从机房主控重新领取链接。旧部署更新时同时替换 Compose 和 Nginx 配置，并重建容器。若已有以旧目录名启动的 Compose 项目，请沿用原项目名或先停旧服务，避免重复写榜。

## 先看演示

在仓库根目录运行。Windows 上如果 Python 3 的命令名是 `python`，将下文的 `python3` 换成 `python`。

```sh
python3 sync.py --mock --out data
python3 preview.py
```

打开 [本机榜单](http://127.0.0.1:8000/) 或 [普通组深色大屏](http://127.0.0.1:8000/?contest=reg&theme=dark&kiosk=1)。Ctrl+C 停止预览。直接双击 HTML 会受到浏览器本地文件读取限制。

演示使用示例配置和虚构队名，比赛时钟停在生成快照的时刻。测试赛已结束，普通组正在封榜，专业组尚未公开题目。普通组有 24 队，含 3 支打星队，两个并列第 2 名之后是第 4 名。专业组用 12 队名单演示赛前回退。要试自己的配置，可额外传入 `--config config.json`，保留示例的 test、reg、pro 覆盖键。演示命令会拒绝覆盖已有的正式索引。

## 接入比赛

常规接入可在赛务台完成。若要调整品牌、组别映射、分场奖牌或固定一场，先用「高级配置」生成带这些规则的配置，放入项目根目录后重启赛务台。以下为手动接入步骤。

1. 启动 preview.py 后打开 [本地配置工具](http://127.0.0.1:8000/tools/config.html)，自动载入示例。也可双击 tools/config.html 并手动导入 config.example.json 或旧配置。支持增删组别、比赛和页脚链接。下载 config.json 后放到仓库根目录。表单仅导出模板支持的字段，列表以逗号分隔，包含逗号的名称请直接编辑 JSON。队名正则由 Python 在启动时检查。把 `base_url` 改为同步机可访问的 DOMjudge 根地址。若部署在子路径，保留该路径，去掉结尾的 `/api/v4`。不要填写登录信息、Cookie 或 Token。
2. 先执行自检，对照真实的公开比赛 ID、组 ID 和队伍数量设置映射。修改后再自检一次。只有在确认匿名榜可公开时才提供外部访问。
3. 使用专用的 `data/live/` 目录上线，先单次抓取，再启动常驻服务。演示数据保存在 data，正式数据保存在 data/live。不要在 contests 目录存放其他 JSON。配置在进程启动时加载，修改后重启同步器。

```sh
python3 sync.py --config config.json --check
python3 sync.py --config config.json --out data/live --once
python3 sync.py --config config.json --out data/live
```

以上是手动运行方式，Compose 用户直接使用部署脚本即可。preview.py 只展示默认 data 目录，正式访问由 Nginx 映射 data/live。常驻默认每轮结束等 15 秒。cron 可使用 `--once`，同一输出目录只运行一个写入器。自检不会写快照。单次抓取或自检在必要接口失败时返回非零，其他场次继续处理。配置文件和输出目录相对于工作目录解析。

同步器默认只请求 `/api/v4/contests` 和选中比赛下的 `scoreboard`、`problems`、`teams`、`groups`、`organizations`、`state`。拒绝带凭证的地址和重定向，不使用系统代理或登录会话。支持 gzip。手动启用逐笔队列后，每场还会匿名请求 submissions 和 judgements。组和学校接口返回 401、403、404、405 时降级为 ID 或空学校。独立状态接口失败回退至 scoreboard.state。其他抓取失败、超时、异常清空时保留该场上次快照，日志输出到标准错误。若同步器整体离线，页面会根据时间提示陈旧数据。

`data/index.json` 包含展示配置、刷新间隔、场次列表和更新时间。每个 `data/contests/<slug>.json` 包含 teams、problems、tabs、各自排名和奖牌线。时间戳 updated 以 Unix 秒计，duration 和 freeze_duration 以秒计。各文件单独在同目录写临时文件再原子替换。成功获取比赛列表后，未列出的场次会移至输出目录的 .retired，原直链随即失效。有效的空列表或锁定比赛未找到时也会撤榜，列表请求失败则保留旧数据。若 API 公开名单不完整，应先检查上游。不要将 .retired 映射到 Web，按赛事保留要求定期处理归档。

## 配置速查

保持示例的完整结构，使用 UTF-8 JSON，不写注释。

| 字段 | 含义 |
| --- | --- |
| base_url、interval、timeout | 站点根地址、轮询间隔（1–86400 秒）、单次请求超时（0 到 120 秒，须大于 0） |
| timezone | 浏览器支持的 IANA 时区，默认 Asia/Shanghai。同步机、DOMjudge 和大屏均应校时 |
| contest | null 自动发现，或填一个公开 id、shortname、cid 锁定单场。单场自动隐藏切换栏 |
| exclude_contests | 按上述任意标识精确排除，优先于锁定 |
| exclude_teams | 按 id、name、label 或 shortname 忽略大小写精确匹配。同时检查 display_name、hidden、test 和隐藏组 |
| contest_overrides | 按 id、shortname、cid 的顺序取第一个匹配项。kind 可填 test、reg、pro、custom。label 控制卡片名，expected_groups 用于跨组检查，medals 完整替换全局奖牌规则 |
| groups | 键名为自定义 Tab 标识，保留 all、official、star。每组配置 label、ids、names。ID 或组名精确匹配即可，label 同时参与名称匹配 |
| star | 先匹配 group_ids，再按 keywords 忽略大小写查找组名子串，最后以 team_regex 匹配去除两端空白的队名。in_test 默认 false |
| queue | 默认关闭。核准匿名接口后把 enabled 改为 true，limit 为 20 至 200 的整数，默认 60。投影显示最近 12 条 |
| announcement | 公开纯文本。显示在外榜和没有独立文案的公告屏 |
| activity | 默认 true。设为 false 可关闭动态、排名变化提示和过题高亮 |
| show_group_rank | 默认 false。开启后过题正式队的学校旁附加组名和 #名次 |
| medals | mode 为 ratio 或 count，base 为 solved 或 all，gold、silver、bronze 分别填三类奖牌的比例或枚数 |
| brand | title、subtitle、footer 可用空字符串隐藏。school_logo、acm_logo 为布尔值。links 为公开链接数组，如 [{"label":"比赛公告","url":"https://example.org/notice"}]。不要在链接放私有地址、密钥或访问票据 |

**分场比赛**使用示例的三条覆盖规则，将键换成实际比赛标识。测试赛统一排名，普通组和打星队共用一场，专业组独立。题目、开赛时间、时长、计划封榜时长均取自当场公开接口。expected_groups 填映射键，仅告警，不擅自移除队伍。

**同场多组**将比赛设为 custom，并把 A1、A2、A3 的 ids 改为实际组 ID，例如 ["11"]、["12"]、["13"]。同步把 star.group_ids 改成 ["13"]。总榜可混排，正式组各自排名，打星组由统一的 star 页签展示。多重归组的正式队可出现在多个组榜，总榜只计一次。没有打星队时总榜即正式榜。单独分场时默认合并与正式榜重复的组页签。

**计分规则**按公开的过题数降序、罚时升序排序，完全相同则并列且跳号。打星队排名显示 *，不占名次与奖牌。比例模式按过题正式队数（solved）或全部正式队数（all）计算，每种奖牌独立向上取整后累加。固定枚数模式直接累加。19 支过题正式队按 10%、20%、30% 得到金、银、铜截止名次 2、6、12。并列跨线时同名次同奖，实际枚数可能增加。零解队不授牌，测试赛和打星页无奖牌。最终获奖名单以主办方为准。

## 现场使用

- 可组合 `?contest=reg&tab=official&theme=dark&kiosk=1`。contest 使用索引中实际 id。tab 支持 all、official、star 和存在的组键。theme 支持 light、dark。紧凑模式为 compact=1。大屏可以加 scroll=1 和 speed=16、32、60（像素/秒），例如 [自动滚动大屏](http://127.0.0.1:8000/?contest=reg&theme=dark&kiosk=1&scroll=1&speed=32)。参数优先于浏览器保存的滚动设置。
- 进入大屏会清空搜索并保留当前组。点击“全屏”进入浏览器全屏，Esc 退出。静置约 4 秒自动隐藏操作按钮和鼠标，移动鼠标或按键唤醒。刷新可恢复滚动，浏览器全屏需要手动再次点击。
- 手机先看概览，点队名查看本队所有题目或切换“题目表”横向查榜。奖牌截止名次显示在表格上方。金银铜分界跟随实际同奖队伍，搜索时隐藏分界线。
- “动态”记录本页打开后同场连续公开快照间新出现的通过与首杀，最多 12 条，时间是同步时刻。箭头比较当前组排名。首次加载、刷新浏览器或切换比赛不会回放旧成绩。重判和解封可能同时带来多条变化。
- 搜索队名、学校、编号时保留原排名和奖牌，表头与表脚按可见队伍统计。题号悬停可看题名。题头为通过队数 / 提交次数，提交次数包含待判，表脚 (+N?) 单列其中的待判数。
- 深绿旗帜代表公开首杀，浅绿 +N 为通过前失败 N 次，下方是通过分钟数。红色 −N 为未通过，蓝色 ?N 为待判，不能据此推断隐藏结果。进度条斜纹标记计划封榜区间，实际封榜以 frozen 为真且 thawed 为空为准。结束时不自动解除封榜。
- 赛前若题目或榜单行为空，使用公开 teams 名单补零。若 DOMjudge 也未开放名单，页面只能提示暂无公开队伍。可选接口缺失时应人工核对分组和组织信息。

## 赛前自检清单

在同步机上运行 `--check`。打印发现的比赛、选中场次的 6 个基本子接口 HTTP 状态（启用队列另加 2 个）、过滤后队数、分组构成和告警。日志应仅供赛事人员查看。

- [ ] 检查 Enabled、Public、Activate time 和比赛起止时间。未激活、未公开或匿名不可选的比赛可能无法发现。
- [ ] 检查题目、队伍和类别的 Visible，确认 hidden、测试队和未分组队伍的处理。开赛前空题目可能正常，开赛后重新核对。
- [ ] 对照报名表核对每组人数。A3 或打星组 sortorder 为 0 时原生 /public 可能混排。匿名接口缺少 sortorder 时在后台人工查验。
- [ ] 分场比赛核对 Open to all teams 是否误开，检查 expected_groups 跨组提示以及未映射类别。
- [ ] 检查 Freeze time、Unfreeze time 和手动解封安排。使用无痕窗口对照原生匿名榜，确认封榜后公开 API 没有返回隐藏成绩。在隔离演练场验证封榜、结束未解封、解封三个状态。
- [ ] 验证大屏三种筛选、奖牌边界、网络中断和恢复。若上游代理对同步机自动授予评委权限，停止发布并修复代理。同步器无法替代上游的访问控制。

## 部署

### 直接访问 · 两种部署方式

外榜服务器需安装 Docker 和 Compose v2，能直连匿名 API。在服务器项目根目录放置 config.json，选择以下一条命令。「接入与部署」会按表单生成对应命令。机房操作台不会替你登录服务器或开放防火墙。

| 用途 | 示例命令 | 访问方式 |
| --- | --- | --- |
| 与 DOMjudge 共用服务器 | `sh deploy/start.sh port 18080` | 监听全部 IPv4 网卡的 18080 端口，观众用服务器地址加端口访问 |
| 独立服务器或独立网卡 | `sh deploy/start.sh ip 192.0.2.20 80` | 只监听指定网卡，示例地址换成服务器实际持有的 IPv4 |

避开 DOMjudge 已占用的端口。云主机使用公网映射时填网卡内网地址，观众使用映射后的地址。参数只覆盖本次启动，重新创建容器时沿用相同命令或写入 .env。只允许预定受众访问外榜端口。公网使用 HTTPS 时建议按下节保留回环绑定，在反代上配置证书。不要向公网开放机房端口。

### 云服务器已有反向代理

使用带 Compose v2 且支持 `up --wait` 的 Linux 主机。确保同步容器可访问配置中的 DOMjudge 地址。容器的 localhost 指向容器自身，不能直接用它访问宿主机的评测系统。离线使用前需导入 python:3.12-alpine 和 nginx:stable-alpine 镜像。

将源码与私有 config.json 放在同一个目录，首次安装可以复制 .env.example 为 .env 自定义端口和专用目录。默认只监听 127.0.0.1:18080，避免占用主站端口。已有 .env 时保留原配置。

```sh
sh deploy/start.sh
docker compose ps
docker compose logs --tail=30 sync
curl -fsS http://127.0.0.1:18080/data/index.json
```

脚本检查 Docker、配置和匿名接口，再重建同步器与 Nginx，并等待服务健康。自检失败时不会重建旧服务，旧榜可能仍可访问。需要立即撤榜时先执行下方下线步骤。重新配置后再运行同一脚本。同步器读取 config.json，前端容器只读挂载 apps/scoreboard/web、assets、Nginx 配置和指定数据目录。两个容器均不挂载赛务台和滚榜模块。

| .env 变量 | 默认值 | 用法 |
| --- | --- | --- |
| BOARD_BIND | 127.0.0.1 | 同机 Nginx 反代保留默认值。需要局域网直连时绑定相应网卡并限制访问来源 |
| BOARD_PORT | 18080 | 改为宿主机空闲端口，同步改反代上游 |
| BOARD_DATA_DIR | ./data/live | 宿主机上的独立输出目录。换届或换 DOMjudge 使用新目录，如 ./data/spring。容器内路径固定为 /app/data/live |

将域名解析到云主机。准备好域名证书，将 deploy/https.conf.example 中的 rank.example.org 和证书路径替换为实际值，作为**宿主机**的独立站点配置。按需修改 proxy_pass 端口。执行 `sudo nginx -t && sudo systemctl reload nginx`。模板按独立域名根路径部署。已由其他网关终止 HTTPS 时只配置对应的上游转发即可。

同步器探针检查所有场次是否齐全、可读且未过期，最大允许延迟为 60 秒和三倍间隔中的较大者。模拟数据、空榜单索引或带 stale 的场次会导致检查失败。Nginx 探针检查首页和公开索引。健康状态用于排障，单次接口失败不会清空整榜。正式切换前验证首页、/data/index.json、场次 JSON 可读，/config.json、/sync.py、/raw/、/tools/config.html、归档和临时文件返回 404。

### 手动下线与恢复

先停止写入器，避免下一轮自动重新发布。以下操作保留归档，Nginx 继续提供空榜提示。若需彻底关闭访问，另停 Nginx 或关闭入口。已被下载或他人缓存的内容无法借此收回。

```sh
docker compose stop sync
docker compose run --rm --no-deps sync python3 sync.py --out data/live --offline
```

重新发布时先核对比赛选择和组别观察范围，再使用原启动参数执行 `sh deploy/start.sh`。宿主机直装请先停止 systemd 服务，使用同一输出目录执行 `sudo -u board python3 sync.py --out data/live --offline`。手动检查使用 `python3 sync.py --out data/live --health`，退出码 0 表示健康。


### 宿主机 Nginx 与 systemd

以 Debian 系路径为例，预先安装 Python 3、Nginx，代码放在 /srv/board，使用独立系统用户 board。首次执行创建用户的命令即可。若已有站点，请先选择独立虚拟主机，避免两个 default_server 冲突。

```sh
cd /srv/board
sudo useradd --system --user-group --home-dir /srv/board --shell /usr/sbin/nologin board
sudo install -d -o board -g board -m 0755 /srv/board/data/live
sudo chown root:board config.json
sudo chmod 0640 config.json
sudo -u board python3 sync.py --config config.json --check
sudo -u board python3 sync.py --config config.json --out data/live --once
sudo install -m 0644 deploy/domjudge-board-sync.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now domjudge-board-sync
sudo install -m 0644 deploy/nginx.conf /etc/nginx/conf.d/domjudge-board.conf
sudo nginx -t && sudo systemctl reload nginx
sudo journalctl -u domjudge-board-sync -n 30
```

Nginx 用户需能遍历 /srv/board 并读取 apps/scoreboard/web、assets 和 data/live。仅允许指定静态文件和榜单 JSON。配置修改后执行 `sudo systemctl restart domjudge-board-sync`。外网部署应在受控入口终止 HTTPS，并按比赛要求限定访问范围。

## GitHub Pages 与开源检查

仓库提供手动工作流 `.github/workflows/pages.yml`。上传到 GitHub 后，在 Settings → Pages 选择 GitHub Actions，进入 Actions → Publish synthetic scoreboard → Run workflow。每次手动运行先执行单元测试，再用 tools/pages.py 从白名单文件和默认模拟数据生成 _site。入口会保留查询参数并跳到 web/。无推送自动发布步骤。

本机从仓库根目录检验。脚本拒绝覆盖已有 _site，可在新的临时目录中执行脚本的绝对路径。演示构造不读取正式配置或真实 data。

```sh
python3 -m unittest discover -s tests
python3 tools/pages.py
git check-ignore config.json .env data/live/index.json raw/original.png
git status --short
```

.gitignore 排除 config.json、data、raw、.staff、事件流、工具包和 _site。提交前查看 `git diff --cached` 和 `git ls-files`，检查历史跟踪文件、真实服务器地址、学号、姓名、快照及日志。不要强制添加忽略项。公开代码前由维护者确定许可证并核实校徽和队徽的使用授权。

工作流参考 [GitHub Pages 文档](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages)，环境变量参考 [Docker Compose 文档](https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/)。

参考 [DOMjudge 配置手册](https://www.domjudge.org/docs/manual/main/config-basic.html) 与 [XCPCIO 榜单项目](https://github.com/xcpcio/xcpcio)。本模板独立实现，无运行时依赖。
