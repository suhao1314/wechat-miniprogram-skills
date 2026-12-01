# 微信小程序工作流

日常直接说「用小程序工作流，帮我……」，也可以指定 `$launch-wechat-miniprogram`。做新项目就从需求开始，接手项目就接着当前进度，排错或看图直接查对应问题。页面验收、云开发和通知都在同一条工作流内按需取用。每次开发留下做法和验证证据，下次从项目记录接着走。[工作流入口](SKILL.md) · [已积累的经验](references/field-lessons.md)

面向完全新手的微信小程序 Agent Skill：从想法开始，经过需求确认、原生 UI 方案、高保真原型、账号与 AppID、备案、开发测试、可选腾讯云后台、体验版、审核门禁、发布和版本更新。交付时给出安全验收单和故障处理指引；上线后从一个渠道寻找首批用户，按项目目标验证使用效果或收入。[运营与收入验证](references/operations-and-revenue.md)

这个 Skill 只覆盖微信小程序，不默认使用腾讯云后台，也不会替用户注册账号、填写实名资料、扫码、提交审核或输入密码等敏感信息。

## 解决什么问题

新手通常不是不会写几行代码，而是不知道应该先确认什么、哪些信息不能假设、什么时候需要 AppID、备案和后台，以及 HTML 原型和真实小程序之间有什么差异。这个 Skill 把流程固定成四个阶段，并设置明确的确认门禁：

```mermaid
flowchart LR
    A[展示全量 UI 并确认] --> R[交付压缩后的全部图标与图片] --> P[交付开发方案并确认] --> B[环境准备\n账号 -> AppID -> 工具 -> 备案 -> 后台判断]
    B --> C[开发\nWXML/WXSS -> 数据 -> 登录权限 -> 模拟器与真机测试]
    C --> D[发布\n上传 -> 体验版 -> 提审 -> 发布 -> 更新]
```

需求和首版范围确定后，你会依次看到完整页面设计图、可用于开发的压缩素材、书面开发方案。确认方案后才开始环境准备和业务开发。

## 核心特点

接手项目时，AI 先读开发者工具留下的报错。你在模拟器里填表，AI 想看订单详情，它会用独立测试副本另开或复用一个模拟器，在那里切页、点击和截图。只需看你当前这页时，可以直接从后台取图。审页面、查包体能同时做时，AI 会分工并汇总结果。需要你单独选方案时，会给一段能直接粘贴到新对话的交接话。[后台截图与独立模拟器](references/visual-regression.md) · [并行分工](references/project-workflow.md#并行分工与交接)

已有项目也可以直接说“用小程序 skill 做一次发版前体检，把确定有问题的地方帮我优化”。AI 将核对主包和各分包、上传压缩、图片尺寸与实际编码，再沿一条前后端业务查到数据层；结果写清哪些会挡住上传、哪些值得优化，以及哪些还要微信重新编译才能确认。[工程体检与包体门禁](references/package-and-project-review.md)

已有小程序时可以直接说“看一下首页和‘我的’，把没必要占位置的提示去掉，让常用页再进来更快”。AI 会先指出具体控件的取舍，再从项目源码查入口和数据请求，修正已确认的重复等待，并区分本地证据与真机速度。需要向顾客或员工发微信时，按每个业务事件匹配收件人、模板及落地页。[页面评审](references/ui-decision-review.md) · [关键页性能优化](references/page-performance.md) · [通用业务通知](references/wechat-notifications.md)

- 需求先行：产品名称不等于完整需求，先询问业务规则、参与方式、数据保留和首版目标。
- 大白话引导：用“换手机还能看到吗”“别人要一起看吗”判断是否需要在线后台。
- 小程序原生设计：三套手机框方案统一显示微信胶囊、顶部避让、底部安全区和真实底部导航。
- 可落地门禁：核心视觉必须能映射到 WXML/WXSS、原生组件、WeUI、TDesign MiniProgram、Vant Weapp 或本地图片。
- `tabBar` 约束：原生底部栏的图标使用项目内本地 PNG；自定义底栏需要明确额外开发和测试成本。
- 已有项目盘点：修改前读取页面、分包、导航、根目录、云函数、插件、组件库、主题和后台方式，区分可见功能、基础设施、管理能力、高风险能力和未知项。
- 样式继承：局部更新默认沿用现有颜色、字号、间距、圆角、图片比例、组件和页面结构；整体改版才重新走三套方案。
- 确定性产物校验：只读脚本检查配置、缺页、分包、本地组件、`tabBar` PNG、云函数和明显打包遗漏，并给出修复阶段。
- 分级验证：L1 静态到 L7 正式环境逐级记录，不能用编译或模拟器结果冒充真机、体验版或线上结果。
- 危险操作门禁：支付、退款、真实订单、注销、删除、清空和真实通知默认安全跳过，只有具体目标和环境获得单项授权后才执行。
- 开发闭环：记录基础库与打包范围，明确页面状态生命周期和分享冷启动，云端写入重复校验，代码审查按阻塞/建议/可选/通过分级。
- 审核专项：检查审核员可达路径、测试账号、隐私接口一致性、诱导分享/关注、完整产品、退出账号、用户内容和第三方服务。
- 旧项目迁移：能识别 `wx.getUserInfo`、旧 `wx.getUserProfile`、前端 openid 和固定 MD5 支付签名，但只作为迁移反例，不作为新项目模板。
- 动态规则核验：个人主体、交易、金融、医疗、教育、虚拟服务和平台支付限制执行前重新查看当前官方页面，不写死历史结论。
- 状态持久化：把规划、进度、决策、版本变更、测试和发布检查保存到项目的 `docs/miniapp/`。
- 腾讯云可选：只有用户确实需要跨设备数据、多人共享、上传、身份或后台程序时才引导腾讯云，并先确认费用和额外步骤。
- 人在回路：实名、短信、扫码、权限确认、审核提交和正式发布由用户在官方平台完成。

## 设计门禁

首版范围确认后，Skill 从六个内部构思中挑选三种适合当前任务的信息布局方向，按[布局方向参考](references/mobile-design-directions.md)制作轻量方案。三种方案使用同一套微信小程序组件、页面、数据、文案和功能范围，只比较信息布局；不再固定成原生、品牌、差异化三种模板。局部功能调整和缺陷修复沿用现有样式，不套三方案流程。

用户选定后，先按原尺寸看图修正拥挤、信息层级、换行和触控布局，再打开修正版复核；原型确认并开发出可运行页面后，在获准使用的微信开发者工具中逐页走查真实小程序页面的主要任务与状态。没有实际查看/运行的步骤标为未验证。HTML 用于确认设计方向，不能替代微信实页验收。

### 推荐：让 Agent 自动安装

不需要手动复制文件。打开支持 Agent Skills 的 Codex、Claude Code 或其他 coding agent，把下面这段提示词直接发给它：

```text
请帮我安装这个 Agent Skill：
https://github.com/suhao1314/wechat-miniprogram-skills

请按以下要求执行：
1. 优先使用你当前环境提供的 Skill 安装工具（例如 skill-installer）。
2. 安装仓库内的 skills/launch-wechat-miniprogram 目录，它包含本版入口和配套指南。
3. 安装到当前用户的 Skills 目录，不要放进我的业务项目目录。
4. 安装后的入口应为 `<Skills目录>/launch-wechat-miniprogram/SKILL.md`，不要额外嵌套同名目录。
5. 如果已经存在同名 Skill，先检查版本和来源；不要直接覆盖，先告诉我并等待确认。
6. 安装后检查 `SKILL.md` 和 `agents/openai.yaml`，并在环境支持 Python 时运行仓库自带的校验脚本。
7. 最后告诉我实际安装路径、校验结果，以及如何启用这个 Skill。
```

安装后可以直接描述眼前的事，例如“这是微信报名页，大家填到一半就走了，帮我看看”。支持自动选择技能的工具会结合对话和项目判断；需要指定入口时可输入：

```text
$launch-wechat-miniprogram
```

手动安装时，把仓库内的 `skills/launch-wechat-miniprogram` 整个目录放到当前工具的技能目录。自动选择方式取决于宿主。`agents/openai.yaml` 是 Codex 的可选界面元数据。

## 使用示例

```text
我想做一个打牌记账器小程序。
```

首轮不会假设四个人、固定玩法、本地存储或“不需要登录”，而是先询问玩法、记账单位、是否多人查看、是否需要换手机保留以及首版最重要结果。确认后才会继续到 UI 方案和原型。

## 项目文件

使用过程中，Skill 会在用户确认需求并同意建立项目记录后初始化：

```text
docs/miniapp/
├── project-plan.md       # 产品、首版范围、设计、环境和发布规划
├── progress.md           # 当前阶段和逐项进度
├── decisions.md          # 重要选择及原因
├── version-change.md     # 已上线版本的变更单
├── test-report.md        # 模拟器、真机、弱网和权限测试
└── release-checklist.md  # 体验版、审核和发布检查
```

项目文件只记录 AppID、腾讯云环境编号、非秘密域名和版本号等非敏感标识。不要把密码、验证码、AppSecret、API Key、支付密钥、身份证号码或证件图片写进项目。

## 包含内容

```text
launch-wechat-miniprogram/
├── SKILL.md
├── agents/openai.yaml
├── references/
│   ├── design-stage.md
│   ├── miniprogram-ui-adapter.md
│   ├── environment-stage.md
│   ├── development-stage.md
│   ├── release-stage.md
│   ├── version-update.md
│   ├── state-persistence.md
│   ├── acceptance-tests.md
│   ├── official-links.md
│   └── ...
├── assets/project-docs/
├── scripts/
│   ├── init_project_state.py
│   ├── validate_miniprogram_artifacts.py
│   ├── validate_project_state.py
│   └── validate_skill.py
└── tests/
    └── test_validate_miniprogram_artifacts.py
```

社区 Skill、组件库和案例只作为参考，不直接复制第三方文本、库源码或远程 CDN。历史登录、支付和主体限制示例只用于发现旧代码与风险；平台规则、服务类目、价格、备案和审核要求执行前应重新打开官方页面核验。

## 本地验证

在 Skill 目录运行：

```powershell
python scripts/validate_skill.py .
python scripts/validate_skill.py . --check-links
python -m unittest discover -s tests -v
```

验证一个已有项目的状态文件：

```powershell
python scripts/validate_project_state.py <project-root>
```

只读检查一个小程序项目的确定性产物：

```powershell
python scripts/validate_miniprogram_artifacts.py <project-root>
```

该命令通过只代表 L1 静态证据，不能替代开发者工具编译、模拟器、安卓/iPhone 真机、体验版或正式环境验证。

## 重要官方入口

- [微信公众平台](https://mp.weixin.qq.com/)
- [微信小程序设计指南](https://developers.weixin.qq.com/miniprogram/design/)
- [微信开发者工具下载](https://developers.weixin.qq.com/miniprogram/dev/devtools/download.html)
- [微信公众平台（登录小程序账号查看备案入口及材料）](https://mp.weixin.qq.com/)
- [小程序平台常见拒绝情形](https://developers.weixin.qq.com/miniprogram/product/reject.html)
- [用户隐私保护指引](https://developers.weixin.qq.com/miniprogram/dev/framework/user-privacy/)
- [腾讯云开发 CloudBase](https://docs.cloudbase.net/)
- [TDesign MiniProgram](https://tdesign.tencent.com/miniprogram/overview)

## 许可证

本目录保留 niuhuoshan 的[上游 MIT 声明](LICENSE)。本版新增的原创内容适用 PolyForm Noncommercial 1.0.0，第三方组件和素材各按其授权使用。[本版许可说明](LICENSE-NOTICE.md)
