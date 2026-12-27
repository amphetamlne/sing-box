# 原生 H2Mux 与 v2rayN 策略组

适用于 systemd 版 233boy、单用户 VLESS-WS 回环入站和已有 HTTPS 反代。
以下命令中的端口和 IP 需要替换成自己的值。脚本不安装客户端程序，不负责扫描 IP。
不要将凭据、配置文件、订阅内容、真实用户标识或带认证的 URL 放入 Git。

## 现有服务器

1. 先备份管理脚本和 conf。将本分支的 sing-box.sh、src/core.sh、src/init.sh 和
   src/h2mux.py 与当前安装比对，确认版本匹配后部署到 /etc/sing-box/sh。
   需要 Python 3.9+ 和原有的 jq。直接运行上游更新器可能覆盖 Fork 扩展。
2. 选择 Caddy 已经转发到的回环 WS 入站端口。以下是命令格式。

```sh
sb h2mux status "$port"
sb h2mux enable "$port"
sb h2mux status "$port"
```

enable 在副本和最终配置上执行 sing-box check，保留原配置到
/etc/sing-box/h2mux/backup-*。只改变该入站的 multiplex.enabled。
status 检查磁盘配置。生效需要在维护窗口重启主 sing-box，现有连接会短暂中断。
按原配置检查监听、普通 VLESS、复用连接和业务接口。若失败，将备份恢复至原文件名，
重新检查完整配置并重启。保留单独的管理连接和服务端回退手段。
脚本重建同名入站时保留复用开关，变更域名、路径或用户后要重新发布订阅。

## 受保护的订阅

```sh
sb h2mux publish "$port" "$ip1" "$ip2" "$ip3"
```

传入 2 到 12 个不同的公网 IPv4。只使用已确认支持对应域名和证书的地址。
工具检查地址格式和重复，不验证服务所有权或线路性能。按参数顺序生成
LA-H2Mux-01 等名称，TLS 端口固定为 443，保持 WS Host、路径和 SNI。
原子替换 /etc/sing-box/h2mux/nodes.txt。每次更新都要提供完整候选池。
候选池变更无需重启服务器，客户端下次成功更新订阅时获取。

- 在已有、证书可信且不缓存的 HTTPS 站点中引入 src/h2mux.caddy 的私有副本。
  先将 BCRYPT_HASH 替换成独立强随机密码的 bcrypt 哈希。不可用默认占位符上线。
  仅限 Caddy 能读取的私有文件。本例目录 0700、文件 0600，适用于 root 运行的
  Caddy。其他用户运行时应单独安排最小只读授权，勿公开整个目录。
- 必须验证未认证与错误认证返回 401，认证成功返回 200 且 Cache-Control 含 no-store。
  检查无重定向、反代和访问日志不记录认证信息。订阅是可逆编码，含代理凭据。
- v2rayN 7.25.6 的订阅请求头填写 JSON，键为 Authorization，值为 Basic 加空格和
  reader 与独立密码按 HTTP Basic 规则编码的结果。使用专用订阅组，禁止混入普通备用节点。
  检查本机配置和备份的文件权限。设置 1440 分钟自动更新。
- 订阅节点使用 v2rayn 内部格式 v4，CoreType 24、MuxEnabled true。
  全局 sing-box 复用协议需要选 h2mux。本地持久化一个 sing-box 策略组，
  选择 LeastPing，绑定该订阅分组，正则为 ^LA-H2Mux-[0-9]{2}$。
  策略组放在订阅组以外，避免依赖每次更新时会改变的节点 ID。
- v2rayN 可能在订阅更新后重启内核。更新周期按上次更新时间计算，无法保证固定在凌晨。
  关键游戏或远程会话期间不要手动刷新。若刷新失败，先用原普通节点，再检查订阅。
  不能依赖失败时一定保留旧节点，7.25.6 的导入逻辑会先清理旧订阅项。

## 验收与故障排查

2026-12-27 验证环境为 sing-box 服务端 1.14.1、Windows 1.14.11、v2rayN 7.25.6。
升级时重新验证内部格式和策略组行为。运行 python3 tests/test_h2mux.py。
检查完整 TUN 配置而非只看节点测速，单个 IPv4 排除地址需带 /32。
生成配置应为 selector → urltest → 多个启用了 H2Mux 的 VLESS 出站，
节点不带代理链 detour。检查实际内核 PID、TUN、真实 HTTPS 请求和选中节点。
隔离环境依次模拟节点失败，验证新连接切换。勿在生产中封禁真实 IP 来做测试。

对照时固定入口 IP、文件哈希、并发、限速与请求数，交错测试，记录主代理、旧复用服务和
Caddy 的 CPU 时间总和。共享主机的 CPU 包含其他业务。实测出现 CPU 时间下降但下载速度
与时延随时段波动的情况。三项改善没有稳定复现前保留旧服务，并检查有无其他客户端依赖。

## P2 每日发现候选地址

服务器只检查自己运营的 Cloudflare 代理域名。使用官方 https://www.cloudflare.com/ips-v4
校验 DNS 返回的 IPv4 归属，不枚举地址段。保留三个手工验证过的入口，再从至少三个
域名的 A 记录各取一个通过验证的不同 /24 候选。按周轮换同一域名下的地址。
这只是增加多样性，不能证明地址位于不同机房，也不代表用户所在地的速度。

1. 安装本分支的 src/h2mux_pool.py 到 /etc/sing-box/sh/src/，与 h2mux.py 放在一起。
   需要 Python 3.9+、curl、systemd 和运行中的原生 WS 入口。只适用于自有 HTTPS
   订阅站点在服务器回环 443 提供 /profiles/v2rayn 并对匿名访问返回 401 的部署。
2. 在 root 独占的 /etc/sing-box/h2mux/pool.json 写入下列结构。端口、三个固定地址、
   自有域名及回源站名都必须替换为实际值。先按上节发布原始三节点订阅。
   不要在此文件填写订阅密码。

```json
{
  "port": 12345,
  "pins": ["<IP1>", "<IP2>", "<IP3>"],
  "sources": ["edge.example.org", "api.example.net", "www.example.com"],
  "origin": "origin.example.org"
}
```

3. 手动运行 python3 -EB /etc/sing-box/sh/src/h2mux_pool.py 预览。每次最多验证
   15 个地址，短时 sing-box 进程只在服务器回环上创建固定目的监听。验证每个候选
   的 TLS、WS、VLESS 和 H2Mux 链路，再校验隧道内回源证书和匿名认证挑战。
   不做下载带宽测试。每次运行后探测进程退出。
4. 运行 python3 tests/test_pool.py。将 src/h2mux-pool.service 和 .timer 放入
   /etc/systemd/system/，执行 systemctl daemon-reload 和 systemctl start h2mux-pool.service。
   确认 last-success.json、认证回下载的六条节点、前后内容摘要和 previous.txt 后，
   执行 systemctl enable --now h2mux-pool.timer。计划为北京时间每日 02:10 至 02:30。
5. 范围来源、DNS 或候选校验失败时不会发布残缺列表。至少一个固定入口和三个新增候选
   须可用。发布用文件锁和原子替换，相同内容不改写。手动维护前先停止计时器并确认
   oneshot 已结束。如需回退，核实 previous.txt 是目标版本，再在同一目录以 0600
   写入临时文件并原子替换 nodes.txt。保留定时器停用状态直到排除故障。

候选进入服务器订阅后，要等客户端正常刷新并加载策略组，才参与本地 URLTest。
本机选中普通节点时不会自动切入策略组。订阅刷新可能引起客户端内核重载。
2026-12-27 实测服务端 1.14.1、桌面 7.25.6，当时的客户端使用每日更新周期。

## 扩大候选池与避免客户端重载

在 pool.json 的顶层同时设置 `"dynamic_min": 5` 与 `"dynamic_max": 7`，保留三个固定节点，
总量为 8 到 10 条。未设置这两个字段时沿用 P2 六条的规则。扩容模式保留仍在 DNS
候选内且验证通过的动态节点原位置，优先用其他 /24 和不同域名填空，不再按周强制换位。
少于五条合格动态候选则退出并保留上次订阅。候选总数下降时末尾节点可能前移。
发布前用副本预览，发布后核对首三条、总数、重复地址、认证和摘要。

### 哪些操作可能打断长连接

- 服务器每日校验、替换订阅文件，不会推送到本地，也不需要重载 Caddy。
- 桌面版 7.25.6 每分钟从 SQLite 读取分组间隔。只要任一订阅导入成功，
  如果选中节点属于当前视图分组、视图为所有或活动 ID 变化，客户端可能执行 Reload。
  保持订阅不变、调整服务端发布时间或换成另一个域名，都不能阻止这个回调。
- 对中断敏感的设备，先确认各分组用途，再把获准暂停的分组自动更新间隔设为 0。
  在没有游戏和远程会话的时段，仅手动刷新目标订阅一次，验证节点数量、策略组和线路。
  此举推迟了新地址进入客户端的时间。其他订阅若仍能自动刷新，也可能引发重载。
- 已加载的 sing-box 策略组在本机对现有候选做 URLTest。选择新出站时配置为
  interrupt_exist_connections=false，不保证原线路已断开的连接能够恢复。
  使用独立普通节点时不会执行该组的自动选线。
- 若后续改用动态 DNS，需要先用独立测试验证客户端保留主机名、Host/SNI 不变、
  解析不会走代理形成循环、更新后新连接能重新解析。缓存和长连接会延迟变化。
  其他订阅的客户端刷新仍需单独处理。

依据为 2026-12-27 核对的 v2rayN 7.25.6 TaskManager.UpdateTaskRunSubscription、
AppManager.SubItems 和 MainWindowViewModel.UpdateTaskHandler。升级后重新核对。

上游提交 [109c7fd](https://github.com/2dust/v2rayN/commit/109c7fd5b3fadda282feb7cf803bad636c4412eb)
已在 8.0.6 预发布版将上述更新回调改为检查默认节点 ID 的变化。此逻辑不能保证
策略组的新子节点已进入运行中的内核。以后升级正式版时，在隔离环境分别检查相同订阅、
变化的候选名单和其他订阅刷新后的 PID、实际内核成员列表及长连接连续性。
