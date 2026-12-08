<p align="center">
  <img src="https://raw.githubusercontent.com/PlnkBare/IPAStore/main/assets/icon.png" width="120" alt="IPA Store ">
</p>

<h1 align="center">IPA Store</h1>

<p align="center">
  <a href="https://github.com/PlnkBare/IPAStore"><img src="https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2FPlnkBare%2FIPAStore%2Fmain%2Fapps.json&query=%24.apps.length&label=apps&color=4c8bf5&logo=appstore&logoColor=white" alt="应用数量"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/PlnkBare/IPAStore?color=d97706&logo=opensourceinitiative&logoColor=white" alt="许可证"></a>
  <a href="https://github.com/PlnkBare/IPAStore/actions/workflows/update.yml"><img src="https://img.shields.io/github/actions/workflow/status/PlnkBare/IPAStore/update.yml?branch=main&label=CI&logo=github&logoColor=white" alt="自动更新"></a>
 </p>
<p>精选软件源：汇聚 GitHub 上的开源 iOS 应用。全部应用由脚本从各项目官方仓库的 Releases 自动生成，每个应用保留最新 3 个版本，可用于 <a href="https://github.com/LiveContainer/LiveContainer">LiveContainer</a>、<a href="https://github.com/altstoreio/AltStore">AltStore</a>、<a href="https://github.com/SideStore/SideStore">SideStore</a>、<a href="https://github.com/claration/Feather">Feather</a> 或其他兼容应用。</p>

<p align="center">
<a href="https://altdirect.app/?url=https://raw.githubusercontent.com/PlnkBare/IPAStore/main/apps.json" target="_blank">
<img src="https://raw.githubusercontent.com/PlnkBare/IPAStore/main/assets/add-alt-source.png" width="200" alt="添加软件源"></a>
</p>

（点击上方图片添加本源。也可以手动复制源地址：`https://raw.githubusercontent.com/PlnkBare/IPAStore/main/apps.json`）

无法访问 `github.com`？不用改——本源所有应用的下载地址已内置 [gh-proxy](https://gh-proxy.com) 加速。

## 请求添加应用

没找到想要的应用？[提交 issue](https://github.com/PlnkBare/IPAStore/issues)，附上应用名称及其 GitHub 仓库链接（或 IPA / Release URL），以便验证并添加。

## 截图

| ![SideStore](https://raw.githubusercontent.com/PlnkBare/IPAStore/main/assets/sidestore.jpg) | ![SideStore News](https://raw.githubusercontent.com/PlnkBare/IPAStore/main/assets/sidestore_news.jpg) | ![LiveContainer](https://raw.githubusercontent.com/PlnkBare/IPAStore/main/assets/livecontainer.jpg) |
| :---: | :---: | :---: |
| SideStore | SideStore News | LiveContainer |

## 项目结构

```
IPAStore/

├── apps.json # 最终产物，客户端拉的就是这个

├── sources.toml # 应用清单 + 源本身的信息，平时只改这个

├── tools/ # 构建脚本，三步流水线

│   ├── fetch.py   # 第 1 步：调 GitHub 接口拉版本数据 → cache/

│   ├── extract.py # 第 2 步：读最新版 IPA，核准包名、抽图标 → icons/

│   └── build.py # 第 3 步：组装成 apps.json，下载地址在这步套加速

├── cache/ # 每个应用一份的中间数据

├── icons/ # 抽出的应用图标，按包名命名

├── assets/ # 源图标和素材

│   ├── icon.png / icon.svg # 源图标

│   ├── add-alt-source.png / add-alt-source.svg # “添加软件源”按钮图

│   └── *.jpg # README 截图（SideStore、SideStore News、LiveContainer）

└── .github/workflows/

    └── update.yml # 每 6 小时自动跑一次

```
## 自动更新

GitHub Actions 每 6 小时依次跑三步脚本，有变化才把新的 `apps.json`、缓存和图标提交回仓库；也可以在仓库的 Actions 页手动点 Run workflow 立即跑一次。接口额度用系统自带的 token，不用自己配。
