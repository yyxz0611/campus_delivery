# 域名 + HTTPS 部署指南（恢复浏览器定位）

> 适用版本：3.9 起　　目标：让骑手的「浏览器定位」可用，并让每个轨迹点都带可审计的定位来源。
> 服务器：已跑通部署的 ECS（公网 IP <ECS公网IP>，systemd + /root/venv + uvicorn 8000 端口）。

## 一、为什么要做这件事

浏览器的 `navigator.geolocation` **只在安全上下文可用**：

- `https://你的域名` → 可用
- `http://公网IP:8000` → **被浏览器禁用**（当前状态）

这不是代码问题，是浏览器规则。所以现在只能手动选点。走通域名 + HTTPS 后，
前端 `getLocation()` 的既有逻辑无需改动即可生效（`frontend/app.js` 的 `gpsUseBrowser`）。

定位来源会被记录到订单轨迹节点（`delivery_nodes.location_source`），
轨迹页会显示徽标：**浏览器定位 / 手动选点 / IP 定位 / 车端定位**——「这个坐标是谁报上来的」本身是取证的一部分。

## 二、需要准备什么

1. 一个域名（阿里云 / 腾讯云均可，约几十元/年）
2. 域名解析 A 记录 → 指向 `<ECS公网IP>`
3. 服务器安全组放行 **80 / 443**（TCP 入方向）

## 三、服务器上执行（root 权限，每条单独粘贴执行）

```bash
# 1) 装 Nginx 与 certbot
apt update && apt install -y nginx certbot python3-certbot-nginx
```

```bash
# 2) 放 Nginx 配置（先把仓库里的 deploy/nginx-campus.conf 复制过去并改好域名）
cp /root/campus_delivery/deploy/nginx-campus.conf /etc/nginx/conf.d/campus.conf
```

把文件里的 `YOUR_DOMAIN` 全部替换成你的域名，然后：

```bash
# 3) 校验配置并重载
nginx -t && systemctl reload nginx
```

```bash
# 4) 签发并自动配置证书
certbot --nginx -d YOUR_DOMAIN -d www.YOUR_DOMAIN --agree-tos -m YOUR_EMAIL
```

```bash
# 5) 让 uvicorn 只监听本机（由 Nginx 对外），改 systemd 里的这一行
systemctl cat campus-delivery | grep ExecStart
```

把 `--host 0.0.0.0` 改成 `--host 127.0.0.1`，然后：

```bash
# 6) 重启服务
systemctl restart campus-delivery && systemctl status campus-delivery --no-pager
```

## 四、怎么验证成功

1. 浏览器访问 `https://你的域名`（注意是 https，且地址栏没有「不安全」提示）
2. 登录骑手账号 → 订单管理 → 推进环节 → 上报位置弹窗 → 点「用浏览器定位」
   - 成功：坐标自动填入，并提示来源为「浏览器定位」
   - 失败：会提示「自动定位失败（HTTP 环境限制）」→ 看下面的排查
3. 推进订单后到「配送轨迹」页：节点右侧应显示来源徽标（如「浏览器定位」）

## 五、排查

| 现象 | 原因与处理 |
|---|---|
| certbot 报错 `Timeout during connect` | 域名未解析到本机，或 80 端口被安全组/防火墙拦截 |
| 访问 https 提示证书无效 | 证书未签发成功，重新执行第 4 步；证书 90 天有效，`certbot renew --dry-run` 可自检 |
| 定位仍失败 | ① 确认访问地址是 `https://` 而非 `http://`；② 浏览器定位权限被拒绝（地址栏左侧图标可重新允许）；③ 手机定位需开启系统定位开关 |
| 页面能开但地图空白 | 高德 JS API Key 的**域名白名单**未包含新域名（高德控制台 → Web 端(JS API) → Key 管理 → 白名单） |
| 照片上传失败 413 | Nginx `client_max_body_size` 太小（本仓库配置已设为 20m，改完需 `systemctl reload nginx`） |

## 六、定位分级（3.9 的分层定位口径）

| 环节 | 精度要求 | 手段 |
|---|---|---|
| 校外 → 校门 | 公里级 | 粗定位即可，IP 定位可兜底 |
| 校门 → 楼下站点 | 几十米 | 浏览器/车端连续上报 |
| 楼下站点 → 寝室 | 房间级 | **楼栋 + 楼层 + 寝室**（不再用 GPS，见 3.9B 楼道空间数据） |

最后一段是本项目的重点：楼道里 GPS 本来就失效，把末端定位换成空间三级定位才真正可用。